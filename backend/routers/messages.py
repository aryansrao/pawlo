from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_, desc
from typing import List, Dict
from database import get_db, SessionLocal
import models, schemas
from auth import get_current_user, decode_token
import json, asyncio
from push_utils import send_push_to_user

router = APIRouter(prefix="/messages", tags=["Messages"])


class ConnectionManager:
    def __init__(self):
        self.active: Dict[int, List[WebSocket]] = {}

    async def connect(self, user_id: int, ws: WebSocket):
        await ws.accept()
        self.active.setdefault(user_id, []).append(ws)

    async def connect_already_accepted(self, user_id: int, ws: WebSocket):
        """Register a WebSocket that has already been accepted."""
        self.active.setdefault(user_id, []).append(ws)

    def disconnect(self, user_id: int, ws: WebSocket):
        if user_id in self.active:
            try:
                self.active[user_id].remove(ws)
            except ValueError:
                pass

    async def send_to_user(self, user_id: int, payload: dict):
        for ws in list(self.active.get(user_id, [])):
            try:
                await ws.send_text(json.dumps(payload))
            except Exception:
                pass


manager = ConnectionManager()


@router.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    """
    WebSocket endpoint. Token is passed as the FIRST message (not in URL query params)
    to prevent it being logged in server access logs.

    Client must send within 5 seconds:
      {"type": "auth", "token": "<jwt>"}

    After successful auth, normal message exchange begins.
    """
    await websocket.accept()

    # ── Step 1: receive auth frame ─────────────────────────────────────────────
    try:
        raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
        auth_frame = json.loads(raw_auth)
    except (asyncio.TimeoutError, json.JSONDecodeError):
        await websocket.close(code=4001)
        return

    if auth_frame.get("type") != "auth":
        await websocket.close(code=4001)
        return

    user_id = decode_token(auth_frame.get("token", ""))
    if not user_id:
        await websocket.close(code=4001)
        return

    # ── Step 2: normal message loop ────────────────────────────────────────────
    await manager.connect_already_accepted(user_id, websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            data = json.loads(raw)

            if data.get("type") == "message":
                db = SessionLocal()
                try:
                    conv = _get_or_create_conversation(db, user_id, data["receiver_id"])
                    msg_type = data.get("message_type", "text")
                    if msg_type not in ("text", "image", "video"):
                        msg_type = "text"
                    msg = models.Message(
                        conversation_id=conv.id,
                        sender_id=user_id,
                        content=data["content"],
                        message_type=msg_type,
                    )
                    db.add(msg)
                    db.commit()
                    db.refresh(msg)

                    payload = {
                        "type": "message",
                        "conversation_id": conv.id,
                        "id": msg.id,
                        "sender_id": user_id,
                        "content": msg.content,
                        "message_type": msg_type,
                        "meta": None,
                        "created_at": msg.created_at.isoformat() + "Z",
                    }
                    await manager.send_to_user(user_id, payload)
                    await manager.send_to_user(data["receiver_id"], payload)

                    # Push notification to receiver (if not currently connected)
                    receiver_id = data["receiver_id"]
                    receiver_connected = bool(manager.active.get(receiver_id))
                    if not receiver_connected:
                        sender = db.query(models.User).filter(models.User.id == user_id).first()
                        sender_name = sender.full_name or sender.username if sender else "Someone"
                        if msg_type == "image":
                            content_preview = "📷 Photo"
                        elif msg_type == "video":
                            content_preview = "🎥 Video"
                        else:
                            content_preview = msg.content[:80] + ("…" if len(msg.content) > 80 else "")
                        await send_push_to_user(
                            user_id=receiver_id,
                            title=f"💬 {sender_name}",
                            body=content_preview,
                            db=db,
                            data={"type": "message", "conversation_id": conv.id},
                            url="/",
                        )
                finally:
                    db.close()

    except WebSocketDisconnect:
        manager.disconnect(user_id, websocket)


def _get_or_create_conversation(db: Session, user_a: int, user_b: int) -> models.Conversation:
    conv = (
        db.query(models.Conversation)
        .filter(
            or_(
                (models.Conversation.user1_id == user_a) & (models.Conversation.user2_id == user_b),
                (models.Conversation.user1_id == user_b) & (models.Conversation.user2_id == user_a),
            )
        )
        .first()
    )
    if not conv:
        conv = models.Conversation(user1_id=user_a, user2_id=user_b)
        db.add(conv)
        db.commit()
        db.refresh(conv)
    return conv


@router.get("/conversations", response_model=List[schemas.ConversationOut])
def list_conversations(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    convs = (
        db.query(models.Conversation)
        .filter(
            or_(
                models.Conversation.user1_id == current_user.id,
                models.Conversation.user2_id == current_user.id,
            )
        )
        .all()
    )
    results = []
    for c in convs:
        other = c.user2 if c.user1_id == current_user.id else c.user1
        msgs = c.messages
        last = msgs[-1] if msgs else None
        unread = sum(1 for m in msgs if not m.is_read and m.sender_id != current_user.id)
        # Show friendly preview for special message types
        last_preview = None
        if last:
            if last.message_type == "adoption_request":
                try:
                    meta = json.loads(last.meta or "{}")
                    last_preview = f"Adoption request for {meta.get('pet_name', 'a pet')}"
                except Exception:
                    last_preview = "Adoption request"
            elif last.message_type == "adoption_response":
                try:
                    meta = json.loads(last.meta or "{}")
                    s = meta.get("status", "")
                    last_preview = f"Request {s}"
                except Exception:
                    last_preview = last.content
            elif last.message_type == "image":
                last_preview = "📷 Photo"
            elif last.message_type == "video":
                last_preview = "🎥 Video"
            else:
                last_preview = last.content

        results.append(
            schemas.ConversationOut(
                id=c.id,
                other_user=other,
                last_message=last_preview,
                last_message_at=last.created_at if last else None,
                unread_count=unread,
            )
        )
    results.sort(key=lambda x: x.last_message_at or x.id, reverse=True)
    return results


@router.post("/send", response_model=schemas.MessageOut, status_code=201)
async def send_message(
    data: schemas.MessageCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    receiver = db.query(models.User).filter(models.User.id == data.receiver_id).first()
    if not receiver:
        raise HTTPException(404, "Receiver not found")

    conv = _get_or_create_conversation(db, current_user.id, data.receiver_id)
    msg_type = data.message_type or "text"
    if msg_type not in ("text", "image", "video"):
        msg_type = "text"
    msg = models.Message(
        conversation_id=conv.id,
        sender_id=current_user.id,
        content=data.content,
        message_type=msg_type,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)

    # Push notification if receiver is not connected via WebSocket
    if not manager.active.get(data.receiver_id):
        sender_name = current_user.full_name or current_user.username
        if msg_type == "image":
            content_preview = "📷 Photo"
        elif msg_type == "video":
            content_preview = "🎥 Video"
        else:
            content_preview = data.content[:80] + ("…" if len(data.content) > 80 else "")
        await send_push_to_user(
            user_id=data.receiver_id,
            title=f"💬 {sender_name}",
            body=content_preview,
            db=db,
            data={"type": "message", "conversation_id": conv.id},
            url="/",
        )
    return msg


@router.get("/conversations/{conv_id}", response_model=List[schemas.MessageOut])
def get_messages(
    conv_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    conv = db.query(models.Conversation).filter(models.Conversation.id == conv_id).first()
    if not conv:
        raise HTTPException(404, "Not found")
    if current_user.id not in (conv.user1_id, conv.user2_id):
        raise HTTPException(403, "Forbidden")

    for m in conv.messages:
        if m.sender_id != current_user.id and not m.is_read:
            m.is_read = True
    db.commit()

    return conv.messages
