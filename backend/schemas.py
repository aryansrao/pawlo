from pydantic import BaseModel, EmailStr, field_validator, Field
from typing import Optional, List, Any, Annotated
from datetime import datetime
from models import PetType


class UserRegister(BaseModel):
    email: EmailStr
    username: str
    password: str
    otp_code: str
    full_name: Optional[str] = None
    city: Optional[str] = None

    @field_validator("username")
    @classmethod
    def username_alphanumeric(cls, v):
        assert v.isalnum() or "_" in v, "Username must be alphanumeric"
        assert 3 <= len(v) <= 30, "Username must be 3-30 chars"
        return v

    @field_validator("password")
    @classmethod
    def password_strength(cls, v):
        assert len(v) >= 8, "Password must be at least 8 characters"
        return v


class UserLogin(BaseModel):
    identifier: str   # email address OR username
    password: str


class OTPSend(BaseModel):
    email: EmailStr

class OTPVerify(BaseModel):
    email: EmailStr
    code: str

class ForgotPasswordSend(BaseModel):
    identifier: str   # email or username

class ResetPassword(BaseModel):
    email: str
    code: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v):
        assert len(v) >= 8, "Password must be at least 8 characters"
        return v

class LoginOTPSend(BaseModel):
    identifier: str   # email or username

class LoginOTPVerify(BaseModel):
    email: str        # resolved email (returned by send step)
    code: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TokenData(BaseModel):
    user_id: Optional[int] = None


class UserPublic(BaseModel):
    """Safe public profile — no email. Use on all public-facing endpoints."""
    id: int
    username: str
    full_name: Optional[str]
    city: Optional[str]
    avatar_url: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class UserOut(BaseModel):
    id: int
    email: str
    username: str
    full_name: Optional[str]
    city: Optional[str]
    avatar_url: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    city: Optional[str] = None
    avatar_url: Optional[str] = None
    username: Optional[str] = None

    @field_validator("username")
    @classmethod
    def username_valid(cls, v):
        if v is None:
            return v
        import re
        assert re.match(r'^[a-zA-Z0-9_]+$', v), "Username must be letters, numbers, or underscores"
        assert 3 <= len(v) <= 30, "Username must be 3-30 characters"
        return v.lower()


class PasswordUpdate(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v):
        assert len(v) >= 8, "Password must be at least 8 characters"
        return v


class PetCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    type: PetType
    breed: Annotated[Optional[str], Field(max_length=150)] = None
    age: Annotated[Optional[str], Field(max_length=50)] = None
    city: Annotated[Optional[str], Field(max_length=100)] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    description: Annotated[Optional[str], Field(max_length=3000)] = None
    tags: Annotated[Optional[List[str]], Field(max_length=10)] = []
    image_url: Annotated[Optional[str], Field(max_length=500)] = None


class PetUpdate(BaseModel):
    name: Optional[str] = None
    breed: Optional[str] = None
    age: Optional[str] = None
    city: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    image_url: Optional[str] = None
    is_adopted: Optional[bool] = None


class PetOut(BaseModel):
    id: int
    name: str
    type: PetType
    breed: Optional[str]
    age: Optional[str]
    city: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]
    distance_km: Optional[float] = None
    description: Optional[str]
    tags: List[str]
    image_url: Optional[str]
    is_adopted: bool
    owner: UserOut
    is_saved: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class MessageCreate(BaseModel):
    content: Annotated[str, Field(min_length=1, max_length=20000)]
    receiver_id: int
    message_type: Optional[str] = "text"


class MessageOut(BaseModel):
    id: int
    content: str
    sender_id: int
    message_type: str = "text"
    meta: Optional[str] = None
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class ConversationOut(BaseModel):
    id: int
    other_user: UserOut
    last_message: Optional[str]
    last_message_at: Optional[datetime]
    unread_count: int

    model_config = {"from_attributes": True}


class AdoptionRequestCreate(BaseModel):
    pet_id: int
    message: Optional[str] = None


class AdoptionRequestOut(BaseModel):
    id: int
    pet_id: int
    requester: UserOut
    status: str
    message: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class PaginatedPets(BaseModel):
    total: int
    page: int
    per_page: int
    items: List[PetOut]


class UploadOut(BaseModel):
    url: str
    public_id: str
    media_type: Optional[str] = None
