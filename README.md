# Pawlo

Pawlo is a full-stack pet adoption platform focused on discovery, direct owner communication, and adoption workflows.

- Repository: https://github.com/aryansrao/pawlo
- Live app: https://pawlo.leapcell.app/

## What Pawlo does

Pawlo combines listing discovery, profile pages, direct messaging, and adoption request handling in one app:

- Account system with email verification OTPs
- Password login and passwordless OTP login
- Pet listing creation and management
- Search, filtering, pagination, and nearest-distance sorting
- Save/unsave listings
- Adoption request and approval/rejection flow
- Real-time chat via WebSockets
- Push notifications (adoption + messages)
- Image/video uploads through Cloudinary
- Public profile and post pages with server-rendered SEO metadata
- PWA support (manifest + service worker)
- Dynamic Open Graph image generation for listings and profiles

## Tech stack

### Backend

- FastAPI
- SQLAlchemy
- SQLite (default) or PostgreSQL via `DATABASE_URL`
- JWT auth (`python-jose`)
- Email delivery via Resend API
- Uploads via Cloudinary
- Optional rate limiting via `slowapi`

### Frontend

- Server-served HTML pages (`index.html`, `login.html`, `register.html`, `profile.html`, `post.html`)
- Shared vanilla JavaScript utilities in `frontend/shared.js`
- PWA service worker in `frontend/sw.js`

## Project structure

```text
pawlo_v14/
├── backend/
│   ├── main.py              # App entrypoint, route mounting, SEO/PWA/sitemap/rss routes
│   ├── models.py            # SQLAlchemy models
│   ├── schemas.py           # Pydantic schemas
│   ├── auth.py              # Password hashing + JWT auth helpers
│   ├── database.py          # DB engine/session setup
│   ├── config.py            # Environment settings
│   ├── routers/
│   │   ├── users.py         # Auth/profile/password/OTP/email flows
│   │   ├── pets.py          # Listings/feed/save/adopt flows
│   │   ├── messages.py      # Conversations/messages/WebSocket
│   │   ├── uploads.py       # Media uploads
│   │   └── push.py          # Push subscription endpoints
│   ├── push_utils.py        # Web Push sending logic
│   ├── og_image.py          # OG image rendering logic
│   └── requirements.txt
└── frontend/
    ├── index.html
    ├── login.html
    ├── register.html
    ├── profile.html
    ├── post.html
    ├── shared.js
    ├── sw.js
    └── static/
```

## Local development

## 1) Prerequisites

- Python 3.10+
- pip
- Cloudinary account (optional but required for uploads)
- Resend account (optional but required for real email delivery)

## 2) Clone and install

```bash
git clone https://github.com/aryansrao/pawlo.git
cd pawlo/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 3) Create environment file

Create `backend/.env`:

```env
# Required
SECRET_KEY=replace_with_a_long_random_secret_at_least_32_chars

# App identity / URLs
SITE_NAME=Pawlo
SITE_URL=http://localhost:8000
SITE_TAGLINE=Pet Adoption Made Simple
SITE_DESCRIPTION=Find your perfect pet companion.
SITE_TWITTER=@pawloapp
SITE_LOCALE=en_US
DEFAULT_OG_IMAGE=

# Database
DATABASE_URL=sqlite:///./pawlo.db

# Email (optional but recommended)
RESEND_API_KEY=
EMAIL_FROM=Pawlo <onboarding@resend.dev>

# Uploads (required for upload endpoints)
CLOUDINARY_CLOUD_NAME=
CLOUDINARY_API_KEY=
CLOUDINARY_API_SECRET=

# Push notifications (optional)
VAPID_PRIVATE_KEY=
VAPID_PUBLIC_KEY=
VAPID_EMAIL=mailto:admin@example.com

ENVIRONMENT=development
```

Generate a secure `SECRET_KEY`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## 4) Run the app

From `backend/`:

```bash
uvicorn main:app --reload --port 8000
```

Then open:

- `http://localhost:8000/`
- `http://localhost:8000/login`
- `http://localhost:8000/register`

## Environment variable notes

- `SECRET_KEY` is mandatory and must be at least 32 characters.
- `SITE_URL` should match your actual domain in production for canonical/SEO URLs and sitemap links.
- If `RESEND_API_KEY` is missing, emails are printed/logged for development instead of being sent.
- If Cloudinary env vars are missing, upload endpoints return 503.
- If VAPID keys are missing, push subscription setup is unavailable.

## Database behavior

- Default DB is SQLite: `backend/pawlo.db`.
- PostgreSQL works by setting `DATABASE_URL`.
- If your URL starts with `postgres://`, it is normalized to `postgresql://` in `database.py`.
- Tables are created automatically on app startup via `Base.metadata.create_all(...)`.

## API overview

Base API prefix: `/api`

### Health and config

- `GET /api/health`
- `GET /api/config`

### Users and auth (`/api/users`)

- `GET /check-username`
- `POST /send-otp`
- `POST /register`
- `POST /login`
- `POST /send-login-otp`
- `POST /login-otp`
- `POST /forgot-password`
- `POST /reset-password`
- `GET /me`
- `PATCH /me`
- `PATCH /me/password`
- `GET /{username}`

### Pets (`/api/pets`)

- `GET /` (feed with search/filter/sort/pagination)
- `POST /`
- `GET /slug/{username}/{slug}`
- `GET /user/{username}`
- `GET /me/adopted`
- `GET /me/saved`
- `GET /me/listed`
- `GET /{pet_id}`
- `PATCH /{pet_id}`
- `DELETE /{pet_id}`
- `POST /{pet_id}/save`
- `DELETE /{pet_id}/save`
- `POST /{pet_id}/adopt`
- `GET /{pet_id}/adopt`
- `PATCH /{pet_id}/adopt/{req_id}?status=approved|rejected`

### Messages (`/api/messages`)

- `WebSocket /ws`
  - First frame must be: `{"type":"auth","token":"<jwt>"}`
- `GET /conversations`
- `GET /conversations/{conv_id}`
- `POST /send`

### Uploads (`/api/uploads`)

- `POST /image`
- `POST /avatar`
- `POST /chat-media`

### Push notifications (`/api/push`)

- `GET /vapid-public-key`
- `POST /subscribe`
- `POST /unsubscribe`

## Web routes and SEO/PWA endpoints

### Main pages

- `GET /`
- `GET /login`
- `GET /register`
- `GET /{username}`
- `GET /{username}/{pet_slug}`

### SEO and feeds

- `GET /robots.txt`
- `GET /sitemap.xml`
- `GET /sitemap-pets.xml`
- `GET /sitemap-profiles.xml`
- `GET /rss.xml`

### OG image endpoints

- `GET /api/og/pet/{pet_id}`
- `GET /api/og/profile/{username}`

### PWA/static

- `GET /manifest.json`
- `GET /sw.js`
- `GET /favicon.ico`
- Static frontend assets mounted under `/assets` and `/static`

## Real-time messaging flow

1. Client opens WebSocket at `/api/messages/ws`.
2. Client immediately sends auth frame with JWT.
3. Server accepts and tracks active connections by user.
4. Message events are persisted and broadcast to sender + receiver.
5. If receiver is offline, push notification is sent (if configured).

## Media upload constraints

- Listing image upload max: 5MB
- Avatar upload max: 2MB
- Chat image upload max: 10MB
- Chat video upload max: 50MB
- File type is validated by file signatures (magic bytes), not just request headers.

## Security and operational notes

- JWT auth with Bearer token
- Password hashing via bcrypt/passlib
- OTP records include expiration and failed-attempt protection
- Rate limiting decorators are enabled when `slowapi` is available
- FastAPI docs/openapi endpoints are disabled in current app configuration

## Production checklist

- Set a strong `SECRET_KEY`
- Set correct `SITE_URL` to your deployed domain
- Configure `DATABASE_URL` (PostgreSQL recommended for production)
- Configure Resend for email flows
- Configure Cloudinary for media
- Configure VAPID keys for push notifications
- Run behind HTTPS and a reverse proxy

## Deployment reference

Current live deployment:

- https://pawlo.leapcell.app/

Repository:

- https://github.com/aryansrao/pawlo

## Troubleshooting

- `RuntimeError: SECRET_KEY is missing or too short`
  - Set `SECRET_KEY` in `backend/.env` with length >= 32.
- Upload endpoints return `503`
  - Set all `CLOUDINARY_*` variables.
- Push endpoints return `503`
  - Set `VAPID_PUBLIC_KEY` (and private key for actual push sending).
- Emails are not delivered
  - Set `RESEND_API_KEY` and valid `EMAIL_FROM`.
- CORS issues in development
  - Ensure you use `localhost`/`127.0.0.1` origins already allowed in `main.py`, or add your dev origin.
