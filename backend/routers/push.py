from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from database import get_db
from auth import get_current_user
from config import settings
import models

router = APIRouter(prefix="/push", tags=["Push Notifications"])


class PushSubscribeBody(BaseModel):
    endpoint: str
    p256dh: str
    auth: str


@router.get("/vapid-public-key")
def vapid_public_key():
    """Return the VAPID public key so the frontend can subscribe."""
    if not settings.VAPID_PUBLIC_KEY:
        raise HTTPException(503, "Push notifications not configured")
    return {"public_key": settings.VAPID_PUBLIC_KEY}


@router.post("/subscribe", status_code=201)
def subscribe(
    body: PushSubscribeBody,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Save or update a push subscription for the current user."""
    # Upsert by endpoint — same browser/device updates its keys
    existing = db.query(models.PushSubscription).filter(
        models.PushSubscription.endpoint == body.endpoint
    ).first()

    if existing:
        existing.p256dh = body.p256dh
        existing.auth   = body.auth
        existing.user_id = current_user.id
    else:
        sub = models.PushSubscription(
            user_id  = current_user.id,
            endpoint = body.endpoint,
            p256dh   = body.p256dh,
            auth     = body.auth,
        )
        db.add(sub)

    db.commit()
    return {"detail": "Subscribed"}


@router.post("/unsubscribe", status_code=200)
def unsubscribe(
    body: PushSubscribeBody,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Remove a push subscription (called when user revokes permission)."""
    db.query(models.PushSubscription).filter(
        models.PushSubscription.endpoint == body.endpoint,
        models.PushSubscription.user_id  == current_user.id,
    ).delete()
    db.commit()
    return {"detail": "Unsubscribed"}
