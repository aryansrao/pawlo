from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional
import os


class Settings(BaseSettings):
    # Site Identity
    SITE_NAME: str = "Pawlo"
    SITE_URL: str = "https://yourdomain.com"
    SITE_TAGLINE: str = "Pet Adoption Made Simple"
    SITE_DESCRIPTION: str = (
        "Find your perfect pet companion. Adopt cats, dogs, rabbits, birds and more "
        "from loving homes near you. Browse listings, chat with owners, and give a pet a forever home."
    )
    SITE_TWITTER: str = "@pawloapp"
    SITE_LOCALE: str = "en_US"
    DEFAULT_OG_IMAGE: str = ""
    GOOGLE_SITE_VERIFICATION: str = "X575claAMZN3Q-coDw9ybMTzkM3I8hkgEvaboLcjmN8"
    YANDEX_SITE_VERIFICATION: str = "8d7819d5aca88c6d"
    BING_SITE_VERIFICATION: str = "D3229D45E46750A11E49758526DA4D7B"
    GA_MEASUREMENT_ID: str = ""

    # Email — Resend (resend.com, free tier: 3000 emails/month)
    RESEND_API_KEY: str = ""     # re_xxxxxxxxxxxx from resend.com/api-keys
    EMAIL_FROM: str = ""         # e.g. "Pawlo <hello@yourdomain.com>"
                                 # use "Pawlo <onboarding@resend.dev>" while testing
    SECRET_KEY: str = ""

    def __init__(self, **data):
        super().__init__(**data)
        if not self.SECRET_KEY or len(self.SECRET_KEY) < 32:
            raise RuntimeError(
                "SECRET_KEY is not set or is too short (must be ≥32 chars). "
                "Add it to your .env file. "
                "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
            )
    DATABASE_URL: str = "sqlite:///./pawlo.db"
    CLOUDINARY_CLOUD_NAME: Optional[str] = None
    CLOUDINARY_API_KEY: Optional[str] = None
    CLOUDINARY_API_SECRET: Optional[str] = None

    ENVIRONMENT: str = "development"

    # PWA / Web Push VAPID keys
    VAPID_PRIVATE_KEY: str = ""
    VAPID_PUBLIC_KEY: str = ""
    VAPID_EMAIL: str = "mailto:admin@example.com"

    model_config = SettingsConfigDict(
        env_file=os.path.join(os.path.dirname(__file__), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def default_og_image(self) -> str:
        if self.DEFAULT_OG_IMAGE:
            return self.DEFAULT_OG_IMAGE
        return f"{self.SITE_URL}/assets/og-default.png"


settings = Settings()
