"""
push_utils.py — Web Push (RFC 8030) + VAPID (RFC 8292) + RFC 8291 aes128gcm.

No pywebpush required. Uses only cryptography, httpx, and stdlib.

THE ENCRYPTION BUG THAT WAS KILLING NOTIFICATIONS:
  Old code used info=b"Content-Encoding: auth\x00" for the first HKDF.
  RFC 8291 §3.4 requires info=b"WebPush: info\x00" + ua_pub + as_pub.
  Without this, the browser's decryption always fails silently.
"""
from __future__ import annotations
import base64, json, os, struct, time
from typing import Optional

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import httpx
from sqlalchemy.orm import Session

from config import settings
import models


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def _b64url_decode(s: str) -> bytes:
    s += "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s)


def _make_vapid_jwt(audience: str) -> str:
    if not settings.VAPID_PRIVATE_KEY:
        raise RuntimeError("VAPID_PRIVATE_KEY is not set in .env")
    priv_int    = int.from_bytes(_b64url_decode(settings.VAPID_PRIVATE_KEY), "big")
    private_key = ec.derive_private_key(priv_int, ec.SECP256R1(), default_backend())
    header  = _b64url(json.dumps({"typ":"JWT","alg":"ES256"},separators=(",",":")).encode())
    payload = _b64url(json.dumps({
        "aud": audience,
        "exp": int(time.time()) + 43200,
        "sub": settings.VAPID_EMAIL or "mailto:admin@example.com",
    }, separators=(",",":")).encode())
    der_sig = private_key.sign(f"{header}.{payload}".encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    return f"{header}.{payload}.{_b64url(r.to_bytes(32,'big') + s.to_bytes(32,'big'))}"


def _vapid_auth_header(endpoint: str) -> str:
    from urllib.parse import urlparse
    p = urlparse(endpoint)
    return f"vapid t={_make_vapid_jwt(f'{p.scheme}://{p.netloc}')},k={settings.VAPID_PUBLIC_KEY}"


def _encrypt_payload(p256dh: str, auth_secret: str, plaintext: bytes) -> bytes:
    """
    RFC 8291 §3 aes128gcm content encoding.

    Key derivation (CORRECTED — this is what was broken):
      ikm   = HKDF(IKM=ecdh_secret, salt=auth_bytes,
                   info=b"WebPush: info\\x00" + ua_pub + as_pub, L=32)
      cek   = HKDF(IKM=ikm, salt=salt,
                   info=b"Content-Encoding: aes128gcm\\x00", L=16)
      nonce = HKDF(IKM=ikm, salt=salt,
                   info=b"Content-Encoding: nonce\\x00",    L=12)
    """
    # Server ephemeral key
    server_priv      = ec.generate_private_key(ec.SECP256R1(), default_backend())
    server_pub_bytes = server_priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

    # UA public key
    ua_pub_bytes = _b64url_decode(p256dh)
    ua_pub       = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_bytes)

    ecdh_secret = server_priv.exchange(ec.ECDH(), ua_pub)
    auth_bytes  = _b64url_decode(auth_secret)
    salt        = os.urandom(16)

    # IKM — RFC 8291 §3.4  (THIS WAS THE BUG: wrong info string)
    ikm = HKDF(
        algorithm=hashes.SHA256(), length=32,
        salt=auth_bytes,
        info=b"WebPush: info\x00" + ua_pub_bytes + server_pub_bytes,
        backend=default_backend(),
    ).derive(ecdh_secret)

    # CEK and NONCE — RFC 8188 §2.1
    cek = HKDF(
        algorithm=hashes.SHA256(), length=16,
        salt=salt, info=b"Content-Encoding: aes128gcm\x00",
        backend=default_backend(),
    ).derive(ikm)
    nonce = HKDF(
        algorithm=hashes.SHA256(), length=12,
        salt=salt, info=b"Content-Encoding: nonce\x00",
        backend=default_backend(),
    ).derive(ikm)

    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)

    # aes128gcm header: salt(16) | rs(4 BE) | keyid_len(1) | server_pub(65)
    return salt + struct.pack(">I", len(ciphertext)) + bytes([len(server_pub_bytes)]) + server_pub_bytes + ciphertext


async def _send_one(sub: models.PushSubscription, title: str, body: str, data: dict) -> bool:
    payload = json.dumps({"title": title, "body": body, **data}, ensure_ascii=False).encode()
    try:
        body_bytes = _encrypt_payload(sub.p256dh, sub.auth, payload)
    except Exception as exc:
        print(f"[PUSH] Encrypt error sub={sub.id}: {exc}")
        return True
    headers = {
        "Authorization":    _vapid_auth_header(sub.endpoint),
        "Content-Type":     "application/octet-stream",
        "Content-Encoding": "aes128gcm",
        "TTL":              "86400",
        "Urgency":          "normal",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.post(sub.endpoint, content=body_bytes, headers=headers)
            print(f"[PUSH] sub={sub.id} → HTTP {resp.status_code}")
            if resp.status_code not in (200, 201, 202):
                print(f"[PUSH] body: {resp.text[:300]}")
            return resp.status_code not in (404, 410)
        except Exception as exc:
            print(f"[PUSH] Network error sub={sub.id}: {exc}")
            return True


async def send_push_to_user(
    user_id: int, title: str, body: str, db: Session,
    data: Optional[dict] = None, url: str = "/",
) -> None:
    if not settings.VAPID_PRIVATE_KEY or not settings.VAPID_PUBLIC_KEY:
        return
    subs = db.query(models.PushSubscription).filter(
        models.PushSubscription.user_id == user_id
    ).all()
    if not subs:
        return
    gone = []
    for sub in subs:
        alive = await _send_one(sub, title, body, {"url": url, **(data or {})})
        if not alive:
            gone.append(sub.id)
    if gone:
        db.query(models.PushSubscription).filter(
            models.PushSubscription.id.in_(gone)
        ).delete(synchronize_session=False)
        db.commit()
