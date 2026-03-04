from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, Text,
    ForeignKey, Table, Enum as SAEnum, Float
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from database import Base


class OTPRecord(Base):
    __tablename__ = "otp_records"
    id              = Column(Integer, primary_key=True, index=True)
    email           = Column(String(255), index=True, nullable=False)
    code            = Column(String(6), nullable=False)
    purpose         = Column(String(20), nullable=False, default="register")  # register | login | reset
    expires_at      = Column(DateTime(timezone=True), nullable=False)
    used            = Column(Boolean, default=False)
    failed_attempts = Column(Integer, default=0)   # brute-force guard
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class PetType(str, enum.Enum):
    cat = "cat"
    dog = "dog"
    bird = "bird"
    rabbit = "rabbit"
    other = "other"


saved_pets = Table(
    "saved_pets",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("pet_id", Integer, ForeignKey("pets.id"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    username = Column(String(100), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(150), nullable=True)
    city = Column(String(100), nullable=True)
    avatar_url = Column(String(500), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    pets = relationship("Pet", back_populates="owner", foreign_keys="Pet.owner_id")
    saved = relationship("Pet", secondary=saved_pets, back_populates="saved_by")
    sent_messages = relationship("Message", back_populates="sender", foreign_keys="Message.sender_id")
    adoption_requests = relationship("AdoptionRequest", back_populates="requester")


class Pet(Base):
    __tablename__ = "pets"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    type = Column(SAEnum(PetType), nullable=False)
    breed = Column(String(150), nullable=True)
    age = Column(String(50), nullable=True)
    city = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    tags = Column(String(500), nullable=True)
    image_url = Column(String(500), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    is_adopted = Column(Boolean, default=False)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    owner = relationship("User", back_populates="pets", foreign_keys=[owner_id])
    saved_by = relationship("User", secondary=saved_pets, back_populates="saved")
    adoption_requests = relationship("AdoptionRequest", back_populates="pet")


class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(Integer, primary_key=True, index=True)
    user1_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    user2_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user1 = relationship("User", foreign_keys=[user1_id])
    user2 = relationship("User", foreign_keys=[user2_id])
    messages = relationship("Message", back_populates="conversation", order_by="Message.created_at")


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False)
    sender_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content = Column(Text, nullable=False)
    message_type = Column(String(50), default="text", nullable=False)
    meta = Column(Text, nullable=True)  # JSON: {pet_id, pet_name, pet_image, pet_type, request_id}
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    conversation = relationship("Conversation", back_populates="messages")
    sender = relationship("User", back_populates="sent_messages", foreign_keys=[sender_id])


class AdoptionRequest(Base):
    __tablename__ = "adoption_requests"
    id = Column(Integer, primary_key=True, index=True)
    pet_id = Column(Integer, ForeignKey("pets.id"), nullable=False)
    requester_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    status = Column(String(50), default="pending")
    message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    pet = relationship("Pet", back_populates="adoption_requests")
    requester = relationship("User", back_populates="adoption_requests")


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    id         = Column(Integer, primary_key=True, index=True)
    user_id    = Column(Integer, ForeignKey("users.id"), nullable=False)
    endpoint   = Column(Text, nullable=False)
    p256dh     = Column(Text, nullable=False)   # client public key
    auth       = Column(Text, nullable=False)   # auth secret
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")
