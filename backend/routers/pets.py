from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_, desc, asc
from typing import Optional, List
import math, json, re
from database import get_db
import models, schemas
from auth import get_current_user, get_current_user_optional
from push_utils import send_push_to_user

router = APIRouter(prefix="/pets", tags=["Pets"])


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    R = 6371
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _pet_out(pet: models.Pet, current_user, user_lat=None, user_lng=None):
    is_saved = False
    if current_user:
        is_saved = any(s.id == current_user.id for s in pet.saved_by)
    distance_km = None
    if user_lat is not None and user_lng is not None and pet.latitude and pet.longitude:
        distance_km = round(haversine_km(user_lat, user_lng, pet.latitude, pet.longitude), 1)
    return schemas.PetOut(
        id=pet.id,
        name=pet.name,
        type=pet.type,
        breed=pet.breed,
        age=pet.age,
        city=pet.city,
        latitude=pet.latitude,
        longitude=pet.longitude,
        distance_km=distance_km,
        description=pet.description,
        tags=[t.strip() for t in pet.tags.split(",")] if pet.tags else [],
        image_url=pet.image_url,
        is_adopted=pet.is_adopted,
        owner=pet.owner,
        is_saved=is_saved,
        created_at=pet.created_at,
    )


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


# ── Public: get pet by slug (/{username}/{name-id}) ───────────────────────────
@router.get("/slug/{username}/{slug}", response_model=schemas.PetOut)
def get_pet_by_slug(
    username: str,
    slug: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_optional),
):
    # slug format: "some-pet-name-{id}"  – ID is after last dash
    parts = slug.rsplit("-", 1)
    if len(parts) != 2:
        raise HTTPException(404, "Pet not found")
    try:
        pet_id = int(parts[1])
    except ValueError:
        raise HTTPException(404, "Pet not found")

    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet or pet.owner.username != username:
        raise HTTPException(404, "Pet not found")
    return _pet_out(pet, current_user)


# ── Public: get all pets for a user ──────────────────────────────────────────
@router.get("/user/{username}", response_model=List[schemas.PetOut])
def get_pets_by_user(
    username: str,
    include_adopted: bool = Query(False),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_optional),
):
    user = db.query(models.User).filter(models.User.username == username).first()
    if not user:
        raise HTTPException(404, "User not found")
    q = db.query(models.Pet).filter(models.Pet.owner_id == user.id)
    if not include_adopted:
        q = q.filter(models.Pet.is_adopted == False)
    pets = q.order_by(desc(models.Pet.created_at)).all()
    return [_pet_out(p, current_user) for p in pets]


# ── Feed ──────────────────────────────────────────────────────────────────────
@router.get("", response_model=schemas.PaginatedPets)
def list_pets(
    q: Optional[str] = Query(None),
    type: Optional[str] = Query(None),
    sort: str = Query("newest", enum=["newest", "oldest", "az", "za", "nearest"]),
    page: int = Query(1, ge=1),
    per_page: int = Query(12, ge=1, le=50),
    lat: Optional[float] = Query(None),
    lng: Optional[float] = Query(None),
    radius_km: Optional[float] = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_optional),
):
    query = db.query(models.Pet).filter(models.Pet.is_adopted == False)
    if type and type != "all":
        query = query.filter(models.Pet.type == type)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                models.Pet.name.ilike(like),
                models.Pet.breed.ilike(like),
                models.Pet.city.ilike(like),
            )
        )
    if sort == "nearest" or radius_km:
        all_pets = query.all()
        results = []
        for p in all_pets:
            dist = None
            if lat and lng and p.latitude and p.longitude:
                dist = haversine_km(lat, lng, p.latitude, p.longitude)
            if radius_km and (dist is None or dist > radius_km):
                continue
            results.append((p, dist))
        if sort == "nearest":
            results.sort(key=lambda x: (x[1] is None, x[1] or 0))
        else:
            results.sort(key=lambda x: x[0].created_at, reverse=True)
        total = len(results)
        paged = results[(page-1)*per_page: page*per_page]
        items = [_pet_out(p, current_user, lat, lng) for p, _ in paged]
    else:
        sort_map = {
            "newest": desc(models.Pet.created_at),
            "oldest": asc(models.Pet.created_at),
            "az": asc(models.Pet.name),
            "za": desc(models.Pet.name),
        }
        query = query.order_by(sort_map[sort])
        total = query.count()
        pets = query.offset((page-1)*per_page).limit(per_page).all()
        items = [_pet_out(p, current_user, lat, lng) for p in pets]
    return {"total": total, "page": page, "per_page": per_page, "items": items}


@router.post("", response_model=schemas.PetOut, status_code=201)
def create_pet(
    data: schemas.PetCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    pet = models.Pet(
        **data.model_dump(exclude={"tags"}),
        tags=",".join(data.tags) if data.tags else "",
        owner_id=current_user.id,
    )
    db.add(pet)
    db.commit()
    db.refresh(pet)
    return _pet_out(pet, current_user)


@router.get("/me/adopted", response_model=List[schemas.PetOut])
def my_adopted_pets(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    reqs = db.query(models.AdoptionRequest).filter(
        models.AdoptionRequest.requester_id == current_user.id,
        models.AdoptionRequest.status == "approved",
    ).all()
    pets = [req.pet for req in reqs if req.pet]
    return [_pet_out(p, current_user) for p in pets]


@router.get("/me/saved", response_model=List[schemas.PetOut])
def my_saved_pets(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    return [_pet_out(p, current_user) for p in current_user.saved]


@router.get("/me/listed", response_model=List[schemas.PetOut])
def my_listed_pets(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    pets = db.query(models.Pet).filter(models.Pet.owner_id == current_user.id).all()
    return [_pet_out(p, current_user) for p in pets]


@router.get("/{pet_id}", response_model=schemas.PetOut)
def get_pet(
    pet_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_optional),
):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet:
        raise HTTPException(404, "Pet not found")
    return _pet_out(pet, current_user)


@router.patch("/{pet_id}", response_model=schemas.PetOut)
def update_pet(
    pet_id: int,
    data: schemas.PetUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet or pet.owner_id != current_user.id:
        raise HTTPException(403, "Not your listing")
    updates = data.model_dump(exclude_none=True)
    if "tags" in updates:
        updates["tags"] = ",".join(updates["tags"])
    for k, v in updates.items():
        setattr(pet, k, v)
    db.commit()
    db.refresh(pet)
    return _pet_out(pet, current_user)


@router.delete("/{pet_id}", status_code=204)
def delete_pet(
    pet_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet or pet.owner_id != current_user.id:
        raise HTTPException(403, "Not your listing")
    db.delete(pet)
    db.commit()


@router.post("/{pet_id}/save", status_code=200)
def save_pet(pet_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet:
        raise HTTPException(404)
    if pet not in current_user.saved:
        current_user.saved.append(pet)
        db.commit()
    return {"saved": True}


@router.delete("/{pet_id}/save", status_code=200)
def unsave_pet(pet_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet:
        raise HTTPException(404)
    if pet in current_user.saved:
        current_user.saved.remove(pet)
        db.commit()
    return {"saved": False}


@router.post("/{pet_id}/adopt", response_model=schemas.AdoptionRequestOut, status_code=201)
async def request_adoption(
    pet_id: int,
    data: schemas.AdoptionRequestCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet:
        raise HTTPException(404)
    if pet.is_adopted:
        raise HTTPException(400, "Already adopted")
    if pet.owner_id == current_user.id:
        raise HTTPException(400, "You own this pet")
    existing = db.query(models.AdoptionRequest).filter(
        models.AdoptionRequest.pet_id == pet_id,
        models.AdoptionRequest.requester_id == current_user.id,
    ).first()
    if existing:
        raise HTTPException(400, "Already requested")

    conv = _get_or_create_conversation(db, current_user.id, pet.owner_id)
    req = models.AdoptionRequest(
        pet_id=pet_id, requester_id=current_user.id,
        message=data.message, conversation_id=conv.id,
    )
    db.add(req)
    db.flush()

    meta_payload = json.dumps({
        "pet_id": pet.id, "pet_name": pet.name,
        "pet_image": pet.image_url,
        "pet_type": pet.type.value if hasattr(pet.type, "value") else pet.type,
        "request_id": req.id,
    })
    msg = models.Message(
        conversation_id=conv.id, sender_id=current_user.id,
        content=data.message or f"Hi! I'd love to adopt {pet.name}",
        message_type="adoption_request", meta=meta_payload,
    )
    db.add(msg)
    db.commit()
    db.refresh(req)

    # Push notification to pet owner
    requester_name = current_user.full_name or current_user.username
    await send_push_to_user(
        user_id=pet.owner_id,
        title="🐾 New Adoption Request!",
        body=f"{requester_name} wants to adopt {pet.name}",
        db=db,
        data={"type": "adoption_request", "pet_id": pet.id, "request_id": req.id},
        url=f"/",
    )
    return req


@router.get("/{pet_id}/adopt", response_model=List[schemas.AdoptionRequestOut])
def list_adoption_requests(
    pet_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet or pet.owner_id != current_user.id:
        raise HTTPException(403)
    return pet.adoption_requests


@router.patch("/{pet_id}/adopt/{req_id}")
async def respond_to_adoption(
    pet_id: int, req_id: int,
    status: str = Query(..., enum=["approved", "rejected"]),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
    if not pet or pet.owner_id != current_user.id:
        raise HTTPException(403)
    req = db.query(models.AdoptionRequest).filter(models.AdoptionRequest.id == req_id).first()
    if not req:
        raise HTTPException(404)
    if req.status != "pending":
        raise HTTPException(400, "Already actioned")

    req.status = status
    if status == "approved":
        pet.is_adopted = True
        db.query(models.AdoptionRequest).filter(
            models.AdoptionRequest.pet_id == pet_id,
            models.AdoptionRequest.id != req_id,
            models.AdoptionRequest.status == "pending",
        ).update({"status": "rejected"})

    if req.conversation_id:
        meta_payload = json.dumps({
            "pet_id": pet.id, "pet_name": pet.name,
            "pet_image": pet.image_url,
            "pet_type": pet.type.value if hasattr(pet.type, "value") else pet.type,
            "request_id": req.id, "status": status,
        })
        content = (
            f"Great news! Your adoption request for {pet.name} has been approved!"
            if status == "approved"
            else f"Unfortunately, your adoption request for {pet.name} was not approved this time."
        )
        response_msg = models.Message(
            conversation_id=req.conversation_id, sender_id=current_user.id,
            content=content, message_type="adoption_response", meta=meta_payload,
        )
        db.add(response_msg)
    db.commit()

    # Notify the requester about the decision
    status_emoji = "🎉" if status == "approved" else "😔"
    status_word  = "approved" if status == "approved" else "not approved"
    await send_push_to_user(
        user_id=req.requester_id,
        title=f"{status_emoji} Adoption Request {status.capitalize()}",
        body=f"Your request to adopt {pet.name} was {status_word}.",
        db=db,
        data={"type": "adoption_response", "pet_id": pet.id, "status": status},
        url="/",
    )
    return {"status": status}
