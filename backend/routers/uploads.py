from fastapi import APIRouter, Depends, UploadFile, File, HTTPException
import cloudinary
import cloudinary.uploader
from auth import get_current_user
import models, schemas, os

router = APIRouter(prefix="/uploads", tags=["Uploads"])

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME", ""),
    api_key=os.getenv("CLOUDINARY_API_KEY", ""),
    api_secret=os.getenv("CLOUDINARY_API_SECRET", ""),
    secure=True,
)

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MAX_SIZE_MB = 5

# Allowed types for chat media (images + videos)
CHAT_MEDIA_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
CHAT_MEDIA_VIDEO_TYPES = {"video/mp4", "video/quicktime", "video/webm"}
CHAT_MAX_IMAGE_MB = 10
CHAT_MAX_VIDEO_MB = 50

# Magic-byte signatures for real file-type detection ────────────────────────
# Client-supplied Content-Type headers CANNOT be trusted — we check actual bytes.
_MAGIC: list[tuple[bytes, str]] = [
    (b"\xff\xd8\xff",      "image/jpeg"),
    (b"\x89PNG\r\n",       "image/png"),
    (b"GIF87a",               "image/gif"),
    (b"GIF89a",               "image/gif"),
    (b"RIFF",                 "image/webp"),  # webp: bytes 8-12 must also be WEBP
]

_VIDEO_MAGIC: list[tuple[bytes, str]] = [
    (b"\x1aE\xdf\xa3",     "video/webm"),   # WebM
    (b"\x00\x00\x00\x1cftyp", None),         # MP4/MOV — check brand
    (b"\x00\x00\x00\x20ftyp", None),
    (b"\x00\x00\x00\x18ftyp", None),
    (b"\x00\x00\x00\x08ftyp", None),
]

def _detect_video_mime(data: bytes):
    """Return video MIME or None."""
    if data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in (b"mp41", b"mp42", b"isom", b"M4V ", b"M4A ", b"f4v "):
            return "video/mp4"
        if brand in (b"qt  ", b"moov"):
            return "video/quicktime"
        if brand in (b"dash", b"avc1"):
            return "video/mp4"
        return "video/mp4"  # assume mp4 for any ftyp box
    if data[:4] == b"\x1aE\xdf\xa3":
        return "video/webm"
    return None

def _detect_mime(data: bytes) -> str | None:
    """Return the real MIME type from file magic bytes, or None if unrecognised."""
    for magic, mime in _MAGIC:
        if data[:len(magic)] == magic:
            # Extra check for WebP: bytes 8-12 must be b"WEBP"
            if mime == "image/webp" and data[8:12] != b"WEBP":
                continue
            return mime
    return None


@router.post("/image", response_model=schemas.UploadOut)
async def upload_image(
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
):
    contents = await file.read()
    if len(contents) > MAX_SIZE_MB * 1024 * 1024:
        raise HTTPException(400, f"File too large. Max {MAX_SIZE_MB}MB")

    # Validate real MIME type from magic bytes — never trust the client header
    real_type = _detect_mime(contents)
    if real_type not in ALLOWED_TYPES:
        raise HTTPException(400, f"File content is not a supported image type. Allowed: {', '.join(sorted(ALLOWED_TYPES))}")

    # Use local fallback if Cloudinary not configured
    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "")
    if not cloud_name:
        raise HTTPException(503, "Image upload not configured. Set CLOUDINARY_* env vars.")

    try:
        result = cloudinary.uploader.upload(
            contents,
            folder="pawlo/pets",
            transformation=[
                {"width": 800, "height": 600, "crop": "fill"},
                {"quality": "auto:good"},
                {"format": "webp"},
            ],
        )
        return {"url": result["secure_url"], "public_id": result["public_id"]}
    except Exception as e:
        raise HTTPException(500, f"Upload failed: {str(e)}")


@router.post("/avatar", response_model=schemas.UploadOut)
async def upload_avatar(
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
):
    contents = await file.read()
    if len(contents) > 2 * 1024 * 1024:
        raise HTTPException(400, "Max 2MB for avatars")

    # Validate real MIME type from magic bytes
    real_type = _detect_mime(contents)
    if real_type not in ALLOWED_TYPES:
        raise HTTPException(400, "File content is not a supported image type.")

    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "")
    if not cloud_name:
        raise HTTPException(503, "Image upload not configured")

    try:
        result = cloudinary.uploader.upload(
            contents,
            folder="pawlo/avatars",
            public_id=f"user_{current_user.id}",
            overwrite=True,
            transformation=[
                {"width": 200, "height": 200, "crop": "fill", "gravity": "face"},
                {"quality": "auto:good"},
                {"format": "webp"},
            ],
        )
        return {"url": result["secure_url"], "public_id": result["public_id"]}
    except Exception as e:
        raise HTTPException(500, f"Upload failed: {str(e)}")


@router.post("/chat-media", response_model=schemas.UploadOut)
async def upload_chat_media(
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
):
    """Upload an image or video for chat messages. Returns url + media_type."""
    contents = await file.read()

    # Detect real type from magic bytes
    real_type = _detect_mime(contents)
    if real_type:
        # It's an image
        max_bytes = CHAT_MAX_IMAGE_MB * 1024 * 1024
        if len(contents) > max_bytes:
            raise HTTPException(400, f"Image too large. Max {CHAT_MAX_IMAGE_MB}MB")
        if real_type not in CHAT_MEDIA_IMAGE_TYPES:
            raise HTTPException(400, "Unsupported image format")
        media_kind = "image"
    else:
        # Try video
        real_type = _detect_video_mime(contents)
        if not real_type:
            raise HTTPException(400, "Unsupported file type. Allowed: JPEG, PNG, WebP, GIF, MP4, MOV, WebM")
        max_bytes = CHAT_MAX_VIDEO_MB * 1024 * 1024
        if len(contents) > max_bytes:
            raise HTTPException(400, f"Video too large. Max {CHAT_MAX_VIDEO_MB}MB")
        media_kind = "video"

    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "")
    if not cloud_name:
        raise HTTPException(503, "Media upload not configured. Set CLOUDINARY_* env vars.")

    try:
        if media_kind == "image":
            result = cloudinary.uploader.upload(
                contents,
                folder="pawlo/chat",
                transformation=[
                    {"width": 1200, "height": 1200, "crop": "limit"},
                    {"quality": "auto:good"},
                    {"format": "webp"},
                ],
            )
        else:
            result = cloudinary.uploader.upload(
                contents,
                resource_type="video",
                folder="pawlo/chat",
                transformation=[
                    {"quality": "auto:good"},
                    {"width": 1280, "height": 720, "crop": "limit"},
                ],
            )
        return {"url": result["secure_url"], "public_id": result["public_id"], "media_type": media_kind}
    except Exception as e:
        raise HTTPException(500, f"Upload failed: {str(e)}")
