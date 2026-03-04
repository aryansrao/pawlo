from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, Response, HTMLResponse
from contextlib import asynccontextmanager
from database import engine, Base, SessionLocal
from routers import users, pets, messages, uploads, push
from config import settings
from og_image import generate_pet_og, generate_profile_og
import models, os, html, re, json
from datetime import datetime, timezone
from email.utils import format_datetime

# ── Rate limiting ──────────────────────────────────────────────────────────────
try:
    from slowapi import Limiter, _rate_limit_exceeded_handler
    from slowapi.util import get_remote_address
    from slowapi.errors import RateLimitExceeded
    _limiter = Limiter(key_func=get_remote_address)
    _slowapi_available = True
except ImportError:
    _limiter = None
    _slowapi_available = False

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")


# ── Template helpers ───────────────────────────────────────────────────────────
def _read_template(name: str) -> str:
    path = os.path.join(FRONTEND_DIR, name)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return ""


def _inject_meta(template: str, meta_html: str) -> str:
    return template.replace("<!--SEO_META-->", meta_html, 1)


# ── SEO head builder ──────────────────────────────────────────────────────────
def _build_seo_head(*, title, description, url, image=None, og_type="website",
                    article_tags=None, json_ld=None, noindex=False,
                    modified=None):
    site    = settings.SITE_NAME
    img     = image or settings.default_og_image
    sep     = " | "
    full_t  = title if site in title else f"{title}{sep}{site}"
    d_safe  = html.escape(description[:300])
    t_safe  = html.escape(full_t[:70])
    u_safe  = html.escape(url)
    i_safe  = html.escape(img)
    robots  = "noindex, nofollow" if noindex else "index, follow, max-snippet:-1, max-image-preview:large, max-video-preview:-1"

    ld_block  = f'<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False, separators=(",",":"))}</script>' if json_ld else ""
    kw_block  = f'<meta name="keywords" content="{html.escape(", ".join(t for t in (article_tags or [])[:15] if t))}"/>' if article_tags else ""
    mod_block = f'<meta property="article:modified_time" content="{html.escape(modified)}"/>' if modified else ""
    verify_block = (
        f'<meta name="google-site-verification" content="{html.escape(settings.GOOGLE_SITE_VERIFICATION)}"/>'
        if settings.GOOGLE_SITE_VERIFICATION else ""
    )
    yandex_verify_block = (
        f'<meta name="yandex-verification" content="{html.escape(settings.YANDEX_SITE_VERIFICATION)}"/>'
        if settings.YANDEX_SITE_VERIFICATION else ""
    )
    bing_verify_block = (
        f'<meta name="msvalidate.01" content="{html.escape(settings.BING_SITE_VERIFICATION)}"/>'
        if settings.BING_SITE_VERIFICATION else ""
    )
    ga_block = ""
    if settings.GA_MEASUREMENT_ID:
        ga_id = html.escape(settings.GA_MEASUREMENT_ID)
        ga_block = (
            f'<script async src="https://www.googletagmanager.com/gtag/js?id={ga_id}"></script>'
            f'<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}'
            f"gtag('js', new Date());gtag('config', '{ga_id}');</script>"
        )

    return f"""<title>{t_safe}</title>
<meta name="description" content="{d_safe}"/>
{kw_block}
<link rel="canonical" href="{u_safe}"/>
<meta name="robots" content="{robots}"/>
<meta name="author" content="{html.escape(site)}"/>
{verify_block}
{yandex_verify_block}
{bing_verify_block}
<meta property="og:site_name" content="{html.escape(site)}"/>
<meta property="og:type" content="{og_type}"/>
<meta property="og:title" content="{html.escape(full_t[:95])}"/>
<meta property="og:description" content="{d_safe}"/>
<meta property="og:url" content="{u_safe}"/>
<meta property="og:image" content="{i_safe}"/>
<meta property="og:image:width" content="1200"/>
<meta property="og:image:height" content="630"/>
<meta property="og:image:type" content="image/png"/>
<meta property="og:locale" content="{html.escape(settings.SITE_LOCALE)}"/>
{mod_block}
<meta name="twitter:card" content="summary_large_image"/>
<meta name="twitter:site" content="{html.escape(settings.SITE_TWITTER)}"/>
<meta name="twitter:creator" content="{html.escape(settings.SITE_TWITTER)}"/>
<meta name="twitter:title" content="{html.escape(full_t[:70])}"/>
<meta name="twitter:description" content="{d_safe}"/>
<meta name="twitter:image" content="{i_safe}"/>
<meta name="twitter:image:alt" content="{html.escape(title[:100])}"/>
{ga_block}
{ld_block}"""


# ── Sitemap helpers ────────────────────────────────────────────────────────────
def _xml_esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

def _url_entry(loc, priority="0.5", changefreq="monthly", lastmod=None,
               image_loc=None, image_title=None, image_caption=None) -> str:
    mod_block = f"\n    <lastmod>{lastmod}</lastmod>" if lastmod else ""
    img_block = ""
    if image_loc:
        img_block = (
            f"\n    <image:image>"
            f"\n      <image:loc>{_xml_esc(image_loc)}</image:loc>"
        )
        if image_title:
            img_block += f"\n      <image:title>{_xml_esc(image_title)}</image:title>"
        if image_caption:
            img_block += f"\n      <image:caption>{_xml_esc(image_caption)}</image:caption>"
        img_block += "\n    </image:image>"
    return (
        f"  <url>\n"
        f"    <loc>{_xml_esc(loc)}</loc>{mod_block}\n"
        f"    <changefreq>{changefreq}</changefreq>\n"
        f"    <priority>{priority}</priority>{img_block}\n"
        f"  </url>"
    )


# ── Pet slug helper ────────────────────────────────────────────────────────────
def _pet_slug(pet) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (pet.name or "pet").lower()).strip("-")

def _pet_url(pet) -> str:
    return f"{settings.SITE_URL}/{pet.owner.username}/{_pet_slug(pet)}-{pet.id}"

def _og_pet_url(pet_id: int) -> str:
    return f"{settings.SITE_URL}/api/og/pet/{pet_id}"

def _og_profile_url(username: str) -> str:
    return f"{settings.SITE_URL}/api/og/profile/{username}"


# ── App lifespan ───────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        Base.metadata.create_all(bind=engine)
        print("Database ready")
    except Exception as e:
        print(f"DB ERROR: {repr(str(e))}")
        db_url = os.getenv("DATABASE_URL", "NOT SET")
        print(f"DB URL starts with: {db_url[:30]}...")
        raise
    yield

# ── CORS origins ──────────────────────────────────────────────────────────────
# Pull the production origin from settings; always include localhost for dev.
_production_origins: list[str] = []
if settings.SITE_URL and settings.SITE_URL != "https://yourdomain.com":
    _production_origins.append(settings.SITE_URL.rstrip("/"))
    # Also allow www. variant
    if settings.SITE_URL.startswith("https://") and not settings.SITE_URL.startswith("https://www."):
        _production_origins.append("https://www." + settings.SITE_URL[8:].rstrip("/"))

_allowed_origins: list[str] = _production_origins + [
    "http://localhost:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

app = FastAPI(
    title="Pawlo API", version="1.0.0", lifespan=lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

if _slowapi_available and _limiter:
    app.state.limiter = _limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.include_router(users.router,    prefix="/api")
app.include_router(pets.router,     prefix="/api")
app.include_router(messages.router, prefix="/api")
app.include_router(uploads.router,  prefix="/api")
app.include_router(push.router,     prefix="/api")

# ── Static files (PWA icons, etc.) ────────────────────────────────────────────
_STATIC_DIR = os.path.join(FRONTEND_DIR, "static")
if os.path.isdir(_STATIC_DIR):
    from fastapi.staticfiles import StaticFiles
    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


# ── Health / config ────────────────────────────────────────────────────────────
@app.get("/api/health", tags=["Health"])
def health():
    return {"status": "ok"}

@app.get("/api/config", tags=["Config"])
def get_config():
    return {
        "site_name":        settings.SITE_NAME,
        "site_url":         settings.SITE_URL,
        "site_tagline":     settings.SITE_TAGLINE,
        "site_description": settings.SITE_DESCRIPTION,
        "site_twitter":     settings.SITE_TWITTER,
        "default_og_image": settings.default_og_image,
    }


# ── Dynamic OG images ─────────────────────────────────────────────────────────
@app.get("/api/og/pet/{pet_id}", include_in_schema=False)
async def og_pet_image(pet_id: int):
    db = SessionLocal()
    try:
        pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
        if not pet:
            return Response(status_code=404)
        pet_type = pet.type.value if hasattr(pet.type, "value") else str(pet.type)
        img_bytes = await generate_pet_og(
            pet_name=pet.name,
            pet_type=pet_type.capitalize(),
            breed=pet.breed,
            age=pet.age,
            city=pet.city,
            image_url=pet.image_url,
            owner_name=pet.owner.full_name or pet.owner.username,
            site_name=settings.SITE_NAME,
            is_adopted=pet.is_adopted,
        )
        return Response(
            content=img_bytes,
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=3600, s-maxage=86400",
                "CDN-Cache-Control": "max-age=86400",
            },
        )
    finally:
        db.close()


@app.get("/api/og/profile/{username}", include_in_schema=False)
async def og_profile_image(username: str):
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.username == username).first()
        if not user:
            return Response(status_code=404)
        active = db.query(models.Pet).filter(
            models.Pet.owner_id == user.id, models.Pet.is_adopted == False
        ).count()
        rehomed = db.query(models.Pet).filter(
            models.Pet.owner_id == user.id, models.Pet.is_adopted == True
        ).count()
        img_bytes = await generate_profile_og(
            username=user.username,
            display_name=user.full_name or user.username,
            city=user.city,
            avatar_url=user.avatar_url,
            active_count=active,
            rehomed_count=rehomed,
            site_name=settings.SITE_NAME,
            joined_year=user.created_at.year if user.created_at else None,
        )
        return Response(
            content=img_bytes,
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=3600, s-maxage=86400",
                "CDN-Cache-Control": "max-age=86400",
            },
        )
    finally:
        db.close()


# ── Favicon ───────────────────────────────────────────────────────────────────
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    fav_path = os.path.join(FRONTEND_DIR, "static", "favicon.png")
    if os.path.exists(fav_path):
        with open(fav_path, "rb") as f:
            return Response(content=f.read(), media_type="image/png")
    return Response(status_code=404)


# ── PWA: manifest.json ────────────────────────────────────────────────────────
@app.get("/manifest.json", include_in_schema=False)
def pwa_manifest():
    manifest = {
        "name": settings.SITE_NAME,
        "short_name": settings.SITE_NAME,
        "description": settings.SITE_DESCRIPTION,
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#ff6b35",
        "orientation": "portrait",
        "icons": [
            {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
        "screenshots": [],
        "categories": ["lifestyle", "social"],
        "lang": "en",
    }
    return JSONResponse(content=manifest, headers={"Content-Type": "application/manifest+json"})


# ── PWA: service worker ────────────────────────────────────────────────────────
@app.get("/sw.js", include_in_schema=False)
def service_worker():
    sw_path = os.path.join(FRONTEND_DIR, "sw.js")
    if os.path.exists(sw_path):
        with open(sw_path, "r") as f:
            body = f.read()
    else:
        body = "// Service worker placeholder"
    return Response(
        content=body,
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache, no-store, must-revalidate",
        }
    )


# ── robots.txt ────────────────────────────────────────────────────────────────
@app.get("/robots.txt", include_in_schema=False)
def robots():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "Disallow: /api/og/\n\n"    # OG endpoints should be crawlable by FB/Twitter
        "Allow: /api/og/\n\n"
        f"Sitemap: {settings.SITE_URL}/sitemap.xml\n"
        f"Sitemap: {settings.SITE_URL}/sitemap-pets.xml\n"
        f"Sitemap: {settings.SITE_URL}/sitemap-profiles.xml\n\n"
        f"# RSS Feed\n"
        f"# {settings.SITE_URL}/rss.xml\n"
    )
    return Response(content=body, media_type="text/plain")


# ── Sitemap index ─────────────────────────────────────────────────────────────
@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_index():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f'  <sitemap>\n'
        f'    <loc>{_xml_esc(settings.SITE_URL)}/sitemap-pets.xml</loc>\n'
        f'    <lastmod>{now}</lastmod>\n'
        f'  </sitemap>\n'
        f'  <sitemap>\n'
        f'    <loc>{_xml_esc(settings.SITE_URL)}/sitemap-profiles.xml</loc>\n'
        f'    <lastmod>{now}</lastmod>\n'
        f'  </sitemap>\n'
        '</sitemapindex>'
    )
    return Response(content=body, media_type="application/xml; charset=utf-8",
                    headers={"X-Robots-Tag": "noindex"})


# ── Pet listings sitemap ──────────────────────────────────────────────────────
@app.get("/sitemap-pets.xml", include_in_schema=False)
def sitemap_pets():
    db = SessionLocal()
    try:
        pet_list = (
            db.query(models.Pet)
            .filter(models.Pet.is_adopted == False)
            .order_by(models.Pet.created_at.desc())
            .all()
        )
        entries = []
        for p in pet_list:
            lastmod = p.created_at.strftime("%Y-%m-%d") if p.created_at else None
            pet_type = p.type.value if hasattr(p.type, "value") else str(p.type)
            caption = f"{p.name} — {pet_type} available for adoption{' in '+p.city if p.city else ''}"
            entries.append(_url_entry(
                loc=_pet_url(p),
                priority="0.9",
                changefreq="weekly",
                lastmod=lastmod,
                image_loc=p.image_url or None,
                image_title=p.name,
                image_caption=caption,
            ))

        body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"\n'
            '        xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"\n'
            '        xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '        xsi:schemaLocation="http://www.sitemaps.org/schemas/sitemap/0.9\n'
            '          http://www.sitemaps.org/schemas/sitemap/0.9/sitemap.xsd">\n'
        )
        body += "\n".join(entries)
        body += "\n</urlset>"
        return Response(content=body, media_type="application/xml; charset=utf-8")
    finally:
        db.close()


# ── Profiles sitemap ──────────────────────────────────────────────────────────
@app.get("/sitemap-profiles.xml", include_in_schema=False)
def sitemap_profiles():
    db = SessionLocal()
    try:
        users_list = db.query(models.User).order_by(models.User.created_at.desc()).all()
        entries = []
        # Homepage first
        entries.append(_url_entry(
            loc=settings.SITE_URL,
            priority="1.0",
            changefreq="daily",
            lastmod=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        ))
        for u in users_list:
            lastmod = u.created_at.strftime("%Y-%m-%d") if u.created_at else None
            entries.append(_url_entry(
                loc=f"{settings.SITE_URL}/{u.username}",
                priority="0.7",
                changefreq="weekly",
                lastmod=lastmod,
                image_loc=u.avatar_url or None,
                image_title=f"{u.full_name or u.username} (@{u.username})",
            ))

        body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"\n'
            '        xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"\n'
            '        xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '        xsi:schemaLocation="http://www.sitemaps.org/schemas/sitemap/0.9\n'
            '          http://www.sitemaps.org/schemas/sitemap/0.9/sitemap.xsd">\n'
        )
        body += "\n".join(entries)
        body += "\n</urlset>"
        return Response(content=body, media_type="application/xml; charset=utf-8")
    finally:
        db.close()


# ── RSS 2.0 feed ──────────────────────────────────────────────────────────────
@app.get("/rss.xml", include_in_schema=False)
def rss_feed(request: Request):
    db = SessionLocal()
    try:
        pet_list = (
            db.query(models.Pet)
            .filter(models.Pet.is_adopted == False)
            .order_by(models.Pet.created_at.desc())
            .limit(50)
            .all()
        )

        def _rfc822(dt) -> str:
            if not dt:
                return format_datetime(datetime.now(timezone.utc))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return format_datetime(dt)

        def _item(p) -> str:
            pet_type = p.type.value if hasattr(p.type, "value") else str(p.type)
            url       = _pet_url(p)
            og_img    = _og_pet_url(p.id)
            parts     = [x for x in [p.breed, p.age, p.city] if x]
            desc_txt  = (
                f"{p.name} is a {pet_type}"
                + (f" ({', '.join(parts)})" if parts else "")
                + f", available for adoption."
                + (f" {p.description[:200]}" if p.description else "")
            )
            cats = [pet_type.capitalize(), "Pet Adoption"]
            if p.city:
                cats.append(p.city)
            cat_tags = "".join(f"    <category>{_xml_esc(c)}</category>\n" for c in cats)
            enclosure = (
                f'    <enclosure url="{_xml_esc(p.image_url)}" type="image/jpeg" length="0"/>\n'
                if p.image_url else ""
            )
            return (
                "  <item>\n"
                f"    <title>{_xml_esc(f'Adopt {p.name} — {pet_type}')}</title>\n"
                f"    <link>{_xml_esc(url)}</link>\n"
                f"    <guid isPermaLink=\"true\">{_xml_esc(url)}</guid>\n"
                f"    <description><![CDATA[{desc_txt}]]></description>\n"
                f"    <pubDate>{_rfc822(p.created_at)}</pubDate>\n"
                f"    <dc:creator>{_xml_esc(p.owner.full_name or p.owner.username)}</dc:creator>\n"
                f"{cat_tags}"
                f"{enclosure}"
                f"    <media:content url=\"{_xml_esc(og_img)}\" medium=\"image\" width=\"1200\" height=\"630\"/>\n"
                f"    <media:thumbnail url=\"{_xml_esc(og_img)}\"/>\n"
                "  </item>"
            )

        now_rfc = _rfc822(datetime.now(timezone.utc))
        items_xml = "\n".join(_item(p) for p in pet_list)

        body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<rss version="2.0"\n'
            '  xmlns:media="http://search.yahoo.com/mrss/"\n'
            '  xmlns:atom="http://www.w3.org/2005/Atom"\n'
            '  xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
            '  xmlns:content="http://purl.org/rss/1.0/modules/content/">\n'
            '  <channel>\n'
            f'    <title>{_xml_esc(settings.SITE_NAME)} — Latest Pet Adoptions</title>\n'
            f'    <link>{_xml_esc(settings.SITE_URL)}</link>\n'
            f'    <description>{_xml_esc(settings.SITE_DESCRIPTION)}</description>\n'
            f'    <language>en-us</language>\n'
            f'    <lastBuildDate>{now_rfc}</lastBuildDate>\n'
            f'    <atom:link href="{_xml_esc(str(request.url))}" rel="self" type="application/rss+xml"/>\n'
            f'    <image>\n'
            f'      <url>{_xml_esc(settings.default_og_image)}</url>\n'
            f'      <title>{_xml_esc(settings.SITE_NAME)} — Latest Pet Adoptions</title>\n'
            f'      <link>{_xml_esc(settings.SITE_URL)}</link>\n'
            f'    </image>\n'
            f'    <ttl>60</ttl>\n'
            f'    <copyright>© {datetime.now().year} {_xml_esc(settings.SITE_NAME)}</copyright>\n'
            f'{items_xml}\n'
            '  </channel>\n'
            '</rss>'
        )
        return Response(
            content=body,
            media_type="application/rss+xml; charset=utf-8",
            headers={"Cache-Control": "public, max-age=900"},
        )
    finally:
        db.close()


# ── Static assets ──────────────────────────────────────────────────────────────
if os.path.isdir(FRONTEND_DIR):
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")


# ── Page routes with SSR meta injection ───────────────────────────────────────

@app.get("/login", include_in_schema=False)
def serve_login():
    template = _read_template("login.html")
    return HTMLResponse(template)


@app.get("/register", include_in_schema=False)
def serve_register():
    template = _read_template("register.html")
    return HTMLResponse(template)


@app.get("/", include_in_schema=False)
def serve_home():
    template = _read_template("index.html")
    meta = _build_seo_head(
        title=f"{settings.SITE_NAME} — {settings.SITE_TAGLINE}",
        description=settings.SITE_DESCRIPTION,
        url=settings.SITE_URL,
        image=settings.default_og_image,
        article_tags=["pet adoption", "adopt a pet", "cats for adoption",
                      "dogs for adoption", settings.SITE_NAME.lower()],
        json_ld={
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": settings.SITE_NAME,
            "url": settings.SITE_URL,
            "description": settings.SITE_DESCRIPTION,
            "potentialAction": {
                "@type": "SearchAction",
                "target": {
                    "@type": "EntryPoint",
                    "urlTemplate": f"{settings.SITE_URL}/?q={{search_term_string}}",
                },
                "query-input": "required name=search_term_string",
            },
            "publisher": {
                "@type": "Organization",
                "name": settings.SITE_NAME,
                "url": settings.SITE_URL,
                "logo": {
                    "@type": "ImageObject",
                    "url": settings.default_og_image,
                    "width": 1200,
                    "height": 630,
                },
            },
            "sameAs": [settings.SITE_URL],
        },
    )
    return HTMLResponse(_inject_meta(template, meta))


@app.get("/{username}/{pet_slug}", include_in_schema=False)
def serve_post(username: str, pet_slug: str):
    template = _read_template("post.html")
    m = re.search(r"-(\d+)$", pet_slug)
    if not m:
        return HTMLResponse(_inject_meta(template, _build_seo_head(
            title=f"Pet Listing | {settings.SITE_NAME}",
            description=settings.SITE_DESCRIPTION,
            url=f"{settings.SITE_URL}/{username}/{pet_slug}",
        )))
    pet_id = int(m.group(1))
    db = SessionLocal()
    try:
        pet = db.query(models.Pet).filter(models.Pet.id == pet_id).first()
        if not pet:
            return HTMLResponse(_inject_meta(template, _build_seo_head(
                title=f"Pet Not Found | {settings.SITE_NAME}",
                description="This pet listing may have been removed or adopted.",
                url=f"{settings.SITE_URL}/{username}/{pet_slug}",
                noindex=True,
            )))
        owner     = pet.owner
        pet_type  = pet.type.value if hasattr(pet.type, "value") else str(pet.type)
        pet_type_cap = pet_type.capitalize()
        parts     = [x for x in [pet.breed, pet.age, pet.city] if x]
        detail    = " · ".join(parts)
        desc = f"{pet.name} is a {pet_type_cap}"
        if detail:
            desc += f" — {detail}"
        desc += f". Available for adoption"
        if pet.city:
            desc += f" in {pet.city}"
        desc += f". Listed by {owner.full_name or owner.username} on {settings.SITE_NAME}."
        if pet.description:
            desc += f" {pet.description[:120]}"
        tags = list(pet.tags or []) + [
            pet_type_cap, "pet adoption", f"adopt a {pet_type}",
            settings.SITE_NAME.lower(),
            *(["adopt in " + pet.city] if pet.city else []),
        ]
        page_url  = _pet_url(pet)
        og_img    = _og_pet_url(pet.id)       # ← dynamic branded OG image
        modified  = pet.created_at.isoformat() + "Z" if pet.created_at else None

        meta = _build_seo_head(
            title=f"Adopt {pet.name} — {pet_type_cap} in {pet.city or 'your area'}",
            description=desc,
            url=page_url,
            image=og_img,
            og_type="website",
            article_tags=tags,
            modified=modified,
            json_ld={
                "@context": "https://schema.org",
                "@type": "WebPage",
                "name": f"Adopt {pet.name}",
                "description": desc,
                "url": page_url,
                "image": {
                    "@type": "ImageObject",
                    "url": og_img,
                    "width": 1200,
                    "height": 630,
                },
                "datePublished": modified,
                "breadcrumb": {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": settings.SITE_NAME,  "item": settings.SITE_URL},
                        {"@type": "ListItem", "position": 2, "name": owner.username,       "item": f"{settings.SITE_URL}/{owner.username}"},
                        {"@type": "ListItem", "position": 3, "name": pet.name,             "item": page_url},
                    ],
                },
                "mainEntity": {
                    "@type": "Product",
                    "name": pet.name,
                    "description": pet.description or desc,
                    "image": og_img,
                    "category": f"Pet Adoption / {pet_type_cap}",
                    "keywords": ", ".join(tags[:8]),
                    "offers": {
                        "@type": "Offer",
                        "price": "0",
                        "priceCurrency": "USD",
                        "availability": (
                            "https://schema.org/SoldOut"
                            if pet.is_adopted
                            else "https://schema.org/InStock"
                        ),
                        "seller": {
                            "@type": "Person",
                            "name": owner.full_name or owner.username,
                            "url": f"{settings.SITE_URL}/{owner.username}",
                        },
                    },
                },
            },
        )
        return HTMLResponse(_inject_meta(template, meta))
    finally:
        db.close()


@app.get("/{username}", include_in_schema=False)
def serve_profile(username: str):
    if "." in username:
        return JSONResponse({"detail": "Not found"}, status_code=404)
    template = _read_template("profile.html")
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.username == username).first()
        if not user:
            return HTMLResponse(_inject_meta(template, _build_seo_head(
                title=f"User Not Found | {settings.SITE_NAME}",
                description="This user profile does not exist.",
                url=f"{settings.SITE_URL}/{username}",
                noindex=True,
            )))
        active_pets = (
            db.query(models.Pet)
            .filter(models.Pet.owner_id == user.id, models.Pet.is_adopted == False)
            .all()
        )
        rehomed_count = (
            db.query(models.Pet)
            .filter(models.Pet.owner_id == user.id, models.Pet.is_adopted == True)
            .count()
        )
        display_name = user.full_name or user.username
        city_str     = f" from {user.city}" if user.city else ""
        n            = len(active_pets)
        desc = (
            f"{display_name} (@{user.username}){city_str} has {n} pet{'s' if n != 1 else ''} "
            f"available for adoption on {settings.SITE_NAME}."
        )
        if active_pets:
            names = ", ".join(p.name for p in active_pets[:4])
            desc += f" Listings include: {names}."
        if rehomed_count:
            desc += f" Has helped rehome {rehomed_count} pet{'s' if rehomed_count != 1 else ''}."

        og_img = _og_profile_url(user.username)  # ← dynamic branded profile OG
        profile_url = f"{settings.SITE_URL}/{username}"
        modified = user.created_at.isoformat() + "Z" if user.created_at else None

        listing_ld = [
            {
                "@type": "ListItem",
                "position": i + 1,
                "url": _pet_url(p),
                "name": p.name,
            }
            for i, p in enumerate(active_pets[:10])
        ]
        tags = [
            "pet adoption", settings.SITE_NAME.lower(),
            *(["pets in " + user.city] if user.city else []),
            *(list(set(
                (p.type.value if hasattr(p.type, "value") else str(p.type))
                for p in active_pets
            ))[:5]),
        ]

        meta = _build_seo_head(
            title=f"{display_name} (@{username}) — {settings.SITE_NAME}",
            description=desc,
            url=profile_url,
            image=og_img,
            og_type="profile",
            article_tags=tags,
            modified=modified,
            json_ld={
                "@context": "https://schema.org",
                "@type": "ProfilePage",
                "name": f"{display_name} on {settings.SITE_NAME}",
                "url": profile_url,
                "description": desc,
                "dateModified": modified,
                "image": {
                    "@type": "ImageObject",
                    "url": og_img,
                    "width": 1200,
                    "height": 630,
                },
                "mainEntity": {
                    "@type": "Person",
                    "name": display_name,
                    "identifier": username,
                    "image": user.avatar_url or og_img,
                    "url": profile_url,
                    **({"address": {"@type": "PostalAddress", "addressLocality": user.city}} if user.city else {}),
                    "mainEntityOfPage": {
                        "@type": "ItemList",
                        "name": f"Pets listed by {display_name}",
                        "numberOfItems": n,
                        "itemListElement": listing_ld,
                    },
                },
            },
        )
        return HTMLResponse(_inject_meta(template, meta))
    finally:
        db.close()
