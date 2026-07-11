# Pawlo

A full-stack pet adoption platform built around three things shelters and adopters actually need: discovery (find the right pet), direct communication (talk to the owner, not a form void), and a proper adoption workflow from enquiry to handover.

Most adoption sites are listings with a phone number. Pawlo treats adoption as a process — an application has a state, both sides can see it, and nothing disappears into an unanswered email.

## How it's put together

```mermaid
flowchart LR
    B["Browser<br/>PWA frontend"] -- "REST + JWT" --> API["Python API<br/>SQLAlchemy"]
    API --> DB[("SQLite in dev<br/>PostgreSQL in production")]
    B -. "installable,<br/>offline shell" .-> B
    subgraph "Core flows"
        D["Discovery & search"]
        M["Owner ↔ adopter messaging"]
        W["Adoption workflow<br/>enquiry → approval → handover"]
    end
    API --- D & M & W
```

The backend is FastAPI with SQLAlchemy and Alembic migrations, issuing JWTs for authentication; it runs on SQLite in development and PostgreSQL in production, with real-time updates over WebSockets. The frontend is a framework-free progressive web app — installable on a phone, which matters for the audience actually browsing pets at midnight. Listing pages are server-rendered with proper meta tags, because adoption listings live or die by whether they surface in search engines.

## Features

- Browse and search adoptable pets with filters that matter (species, age, location)
- Direct messaging between adopters and current owners
- Adoption applications with a visible status workflow
- JWT-based accounts for owners and adopters
- PWA: installable, mobile-first
- SEO-conscious listing pages

## Running it

```bash
git clone https://github.com/aryansrao/pawlo
cd pawlo/backend
pip install -r requirements.txt
uvicorn main:app --reload      # FastAPI backend; serves the frontend
```

Configure the database URL and JWT secret via environment variables; the app defaults to SQLite locally so it runs with zero external services. Database migrations are managed with Alembic; media uploads go through Cloudinary.

## Honest limitations

- Payments/donations are out of scope — Pawlo handles the adoption process, not transactions
- Messaging is in-app only; there are no push notifications yet
- Moderation of listings is manual

## Stack

Python · SQLAlchemy · JWT · SQLite / PostgreSQL · PWA · SEO

---

Built by [Aryan S Rao](https://github.com/aryansrao). GPL-3.0. Issues and pull requests are welcome.
