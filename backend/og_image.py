"""
Dynamic OG image generation for Pawlo — v4.
Produces 1200×630 px PNG cards matching the app's clean white aesthetic.
Tokens: bg=#f5f5f7, white=#fff, border=#ebebeb,
        text=#111, text2=#888, text3=#bbb, accent=#ff6b35
"""

from PIL import Image, ImageDraw, ImageFont, ImageFilter
import io, os, asyncio, colorsys, hashlib, urllib.request, ssl
from functools import lru_cache
from typing import Optional

_BASE     = os.path.dirname(__file__)
_FONT_DIR = os.path.join(_BASE, "assets", "fonts")

_FONT_BOLD_PATHS = [
    os.path.join(_FONT_DIR, "Inter-Bold.ttf"),
    "/usr/share/fonts/truetype/crosextra/Carlito-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
_FONT_REG_PATHS = [
    os.path.join(_FONT_DIR, "Inter-Regular.ttf"),
    "/usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

OG_W, OG_H = 1200, 630

BG           = (245, 245, 247)
WHITE        = (255, 255, 255)
BORDER       = (235, 235, 235)
TEXT         = ( 17,  17,  17)
TEXT2        = (136, 136, 136)
TEXT3        = (187, 187, 187)
ACCENT       = (255, 107,  53)
ACCENT_LIGHT = (255, 237, 227)


# ── Fonts ──────────────────────────────────────────────────────────────────────

def _find_font(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    raise FileNotFoundError("No usable font found")


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_find_font(_FONT_BOLD_PATHS if bold else _FONT_REG_PATHS), size)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _truncate(text: str, font, max_w: int) -> str:
    if font.getlength(text) <= max_w:
        return text
    while text and font.getlength(text + "…") > max_w:
        text = text[:-1]
    return text + "…"


def _hash_color(seed: str) -> tuple:
    h = int(hashlib.md5(seed.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    r, g, b = colorsys.hls_to_rgb(h, 0.46, 0.58)
    return (int(r * 255), int(g * 255), int(b * 255))


def _light(color: tuple, factor=0.84) -> tuple:
    return tuple(min(255, int(c + (255 - c) * factor)) for c in color)


def _make_circle_mask(size: int) -> Image.Image:
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).ellipse([0, 0, size, size], fill=255)
    return m


def _fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    sw, sh = img.size
    s = max(w / sw, h / sh)
    nw, nh = int(sw * s), int(sh * s)
    img = img.resize((nw, nh), Image.LANCZOS)
    return img.crop([(nw - w) // 2, (nh - h) // 2,
                     (nw - w) // 2 + w, (nh - h) // 2 + h])


def _pill(draw, x, y, text, bg, fg, font, px=18, py=9):
    """Draw a proper pill badge — uses radius = height//2 so it's always perfectly round ends."""
    tw = int(font.getlength(text))
    w  = tw + px * 2
    h  = font.size + py * 2
    r  = h // 2          # <-- true pill: radius = half height
    draw.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=bg)
    draw.text((x + px, y + py), text, font=font, fill=fg)
    return w, h


def _pin_icon(draw, x, y, size, color):
    """Draw a simple map-pin icon using basic shapes (no emoji / font glyph needed)."""
    # Circle head
    r = size // 2
    draw.ellipse([x, y, x + size, y + size], fill=color)
    # Inner white dot
    ir = max(2, r // 3)
    cx = x + r
    cy = y + r
    draw.ellipse([cx - ir, cy - ir, cx + ir, cy + ir], fill=WHITE)
    # Teardrop point below
    tip_y = y + size + int(size * 0.55)
    import math
    points = []
    for i in range(7):
        angle = math.pi * i / 6  # 0 … π
        px2 = cx + int(r * 0.55 * math.sin(angle))
        py2 = y + size - int((size * 0.3) * math.cos(angle))
        points.append((px2, py2))
    points.append((cx, tip_y))
    if len(points) >= 3:
        draw.polygon(points, fill=color)


def _logo(canvas, x, y, size):
    """
    Render Pawlo's actual logo icon (SVG viewBox 0 0 24 24) at `size` px.
    Path encodes: top circle (head/nose), left & right ear circles, rounded body.
    Scale factor: size/24
    """
    s   = size / 24.0
    d   = ImageDraw.Draw(canvas, "RGBA")
    col = ACCENT + (255,)

    def e(cx, cy, r):
        """Draw filled ellipse at SVG coords."""
        px = x + cx * s
        py = y + cy * s
        pr = r * s
        d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=col)

    # Top circle — center (12, 5), r=3
    e(12, 5, 3)
    # Left circle — center (6.5, 10.5), r=2.5
    e(6.5, 10.5, 2.5)
    # Right circle — center (17.5, 10.5), r=2.5
    e(17.5, 10.5, 2.5)
    # Body: rounded rectangle (12, 13) to (12, 20), width=12 → spans x=6..18, y=13..20
    bx0 = x + 6   * s
    by0 = y + 13  * s
    bx1 = x + 18  * s
    by1 = y + 20.5 * s
    br  = (by1 - by0) * 0.38
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=br, fill=col)


async def _fetch_image(url: str, timeout=5.0) -> Optional[Image.Image]:
    if not url:
        return None
    try:
        loop = asyncio.get_event_loop()
        def _do():
            ctx = ssl.create_default_context()
            req = urllib.request.Request(url, headers={"User-Agent": "Pawlo-OGBot/1.0"})
            with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
                return r.read()
        data = await loop.run_in_executor(None, _do)
        return Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None


def _shadow(w, h, radius, blur=22, alpha=20) -> Image.Image:
    sh = Image.new("RGBA", (w + blur * 2, h + blur * 2), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        [blur, blur + 6, blur + w, blur + h + 6],
        radius=radius, fill=(0, 0, 0, alpha)
    )
    return sh.filter(ImageFilter.GaussianBlur(blur // 2))


# ── Pet OG ─────────────────────────────────────────────────────────────────────

async def generate_pet_og(
    *, pet_name, pet_type, breed, age, city,
    image_url, owner_name, site_name, is_adopted=False,
) -> bytes:
    """
    ┌─────────────────────┬──────────────────────────────┐
    │  Pet photo          │  White panel (#fff)           │
    │  (full bleed left)  │  [logo] PAWLO                 │
    │  + right-edge fade  │  [AVAILABLE pill]             │
    │  to bg              │  Pet Name  (72 bold, #111)    │
    │                     │  [DOG pill]                   │
    │                     │  Breed · Age  (#888, 26)      │
    │                     │  [pin] City  (#888, 22)       │
    │                     │  ────────────────────         │
    │                     │  Listed by Owner  (#bbb, 20)  │
    └─────────────────────┴──────────────────────────────┘
    Orange 5px strip at bottom.
    """
    PHOTO_W = 600
    PAD_R   = 52   # left padding of right text panel
    right_x = PHOTO_W + PAD_R
    max_tw  = OG_W - right_x - 44

    canvas = Image.new("RGB", (OG_W, OG_H), BG)
    draw   = ImageDraw.Draw(canvas, "RGBA")

    # ── Photo ──────────────────────────────────────────────────────────────────
    pet_img = await _fetch_image(image_url)
    if pet_img:
        photo = _fit_cover(pet_img, PHOTO_W, OG_H)
        canvas.paste(photo, (0, 0))
        # Fade right edge → white panel
        fw = 110
        fade = Image.new("RGBA", (fw, OG_H), (0, 0, 0, 0))
        fd   = ImageDraw.Draw(fade)
        for xi in range(fw):
            t = xi / fw
            a = int(255 * (t ** 0.55))
            fd.line([(xi, 0), (xi, OG_H)], fill=(*WHITE, a))
        canvas.paste(Image.new("RGB", (fw, OG_H), WHITE),
                     (PHOTO_W - fw, 0), fade)
    else:
        # Placeholder: soft tinted block with giant initial
        col   = _hash_color(pet_type)
        light = _light(col, 0.86)
        ph    = Image.new("RGB", (PHOTO_W, OG_H), light)
        phd   = ImageDraw.Draw(ph)
        fn_big = _font(200, bold=True)
        init   = pet_name[0].upper() if pet_name else "?"
        iw     = int(fn_big.getlength(init))
        phd.text(
            ((PHOTO_W - iw) // 2, (OG_H - fn_big.size) // 2 - 10),
            init, font=fn_big, fill=(*col, 55)
        )
        canvas.paste(ph, (0, 0))
        # Fade right edge
        fw   = 90
        fade = Image.new("RGBA", (fw, OG_H), (0, 0, 0, 0))
        fd   = ImageDraw.Draw(fade)
        for xi in range(fw):
            a = int(255 * ((xi / fw) ** 0.6))
            fd.line([(xi, 0), (xi, OG_H)], fill=(*WHITE, a))
        canvas.paste(Image.new("RGB", (fw, OG_H), WHITE),
                     (PHOTO_W - fw, 0), fade)

    # White right panel
    canvas.paste(Image.new("RGB", (OG_W - PHOTO_W, OG_H), WHITE), (PHOTO_W, 0))
    draw = ImageDraw.Draw(canvas)

    # ── Text ───────────────────────────────────────────────────────────────────
    y = 50

    # Logo icon + site name
    logo_sz = 28
    _logo(canvas, right_x, y, logo_sz)
    fn_site = _font(15, bold=True)
    draw.text((right_x + logo_sz + 10, y + (logo_sz - fn_site.size) // 2 + 1),
              site_name.upper(), font=fn_site, fill=TEXT3)
    y += logo_sz + 26

    # Adoption status pill
    fn_pill = _font(14, bold=True)
    if is_adopted:
        _pill(draw, right_x, y, "ADOPTED",
              (220, 252, 231), (22, 163, 74), fn_pill, px=16, py=8)
    else:
        _pill(draw, right_x, y, "AVAILABLE FOR ADOPTION",
              ACCENT_LIGHT, ACCENT, fn_pill, px=16, py=8)
    y += fn_pill.size + 8 + 8 + 14   # pill height + gap

    # Pet name
    fn_name = _font(72, bold=True)
    name    = _truncate(pet_name, fn_name, max_tw)
    if fn_name.getlength(name) > max_tw:
        fn_name = _font(56, bold=True)
    draw.text((right_x, y), name, font=fn_name, fill=TEXT)
    y += fn_name.size + 14

    # Pet type pill
    fn_type  = _font(13, bold=True)
    tcol     = _hash_color(pet_type)
    _pill(draw, right_x, y, pet_type.upper(), _light(tcol, 0.85), tcol, fn_type, px=14, py=7)
    y += fn_type.size + 7 + 7 + 20

    # Breed · Age
    details = " · ".join(p for p in [breed, age] if p)
    if details:
        fn_det = _font(26, bold=False)
        draw.text((right_x, y), details, font=fn_det, fill=TEXT2)
        y += fn_det.size + 14

    # City with drawn pin icon
    if city:
        pin_sz = 16
        fn_city = _font(22, bold=False)
        _pin_icon(draw, right_x, y + (fn_city.size - pin_sz) // 2 + 1, pin_sz, TEXT3)
        draw.text((right_x + pin_sz + 8, y), city, font=fn_city, fill=TEXT2)
        y += fn_city.size + 24

    # Divider
    draw.line([(right_x, y), (OG_W - 40, y)], fill=BORDER, width=1)
    y += 20

    # Owner
    fn_own = _font(20, bold=False)
    draw.text((right_x, y), f"Listed by {owner_name}", font=fn_own, fill=TEXT3)

    # Accent bottom strip
    draw.rectangle([(0, OG_H - 5), (OG_W, OG_H)], fill=ACCENT)

    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ── Profile OG ─────────────────────────────────────────────────────────────────

async def generate_profile_og(
    *, username, display_name, city, avatar_url,
    active_count, rehomed_count, site_name, joined_year=None,
) -> bytes:
    """
    ┌──────────────────────────────────────────────────┐  ← BG (#f5f5f7)
    │  ┌────────────────────────────────────────────┐  │  ← white card + shadow
    │  │  [logo] PAWLO                              │  │
    │  │  ┌──────────┐  Display Name  (68 bold)    │  │
    │  │  │  avatar  │  City · Member since YYYY   │  │
    │  │  │  circle  │  ──────────────────────────  │  │
    │  │  │ (220px)  │   5     ·    12             │  │
    │  │  │          │  Active   Rehomed           │  │
    │  │  └──────────┘                             │  │
    │  │                              Pawlo ●●●    │  │
    │  └────────────────────────────────────────┘  │  │
    └──────────────────────────────────────────────┘
    Orange 5px strip at very bottom.
    """
    PAD   = 40           # card inset from canvas edges
    INNER = 52           # inner padding of card content
    CARD_R = 24

    canvas = Image.new("RGB", (OG_W, OG_H), BG)

    # Shadow
    sh = _shadow(OG_W - PAD * 2, OG_H - PAD * 2, CARD_R, blur=28, alpha=18)
    canvas.paste(sh, (PAD - 28, PAD - 10), sh)

    # White card
    draw_bg = ImageDraw.Draw(canvas)
    draw_bg.rounded_rectangle([PAD, PAD, OG_W - PAD, OG_H - PAD],
                               radius=CARD_R, fill=WHITE)

    draw = ImageDraw.Draw(canvas)

    # ── Logo + site name ───────────────────────────────────────────────────────
    lx = PAD + INNER
    ly = PAD + INNER - 4
    logo_sz = 26
    _logo(canvas, lx, ly, logo_sz)
    fn_site = _font(15, bold=True)
    draw = ImageDraw.Draw(canvas)
    draw.text((lx + logo_sz + 10, ly + (logo_sz - fn_site.size) // 2 + 1),
              site_name.upper(), font=fn_site, fill=TEXT3)

    # ── Avatar ─────────────────────────────────────────────────────────────────
    AV  = 200           # avatar diameter
    ax  = PAD + INNER
    ay  = PAD + INNER + logo_sz + 28   # below logo row

    avatar_img = await _fetch_image(avatar_url)
    if avatar_img:
        av = _fit_cover(avatar_img, AV, AV)
    else:
        base_col = _hash_color(username)
        av = Image.new("RGB", (AV, AV), base_col)
        acd = ImageDraw.Draw(av)
        fn_init = _font(90, bold=True)
        init    = (display_name[0] if display_name else "?").upper()
        iw      = int(fn_init.getlength(init))
        acd.text(((AV - iw) // 2, (AV - fn_init.size) // 2 - 4),
                 init, font=fn_init, fill=WHITE)

    # Orange ring → white ring → avatar
    for ring_extra, ring_col in [(10, ACCENT), (5, WHITE)]:
        rs  = AV + ring_extra * 2
        rim = Image.new("RGB", (rs, rs), ring_col)
        canvas.paste(rim, (ax - ring_extra, ay - ring_extra),
                     _make_circle_mask(rs))
    canvas.paste(av, (ax, ay), _make_circle_mask(AV))

    # @username pill under avatar
    draw = ImageDraw.Draw(canvas)
    fn_u  = _font(17, bold=True)
    ut    = f"@{username}"
    uw, uh = int(fn_u.getlength(ut)) + 28, fn_u.size + 14
    ux = ax + (AV - uw) // 2
    uy = ay + AV + 14
    draw.rounded_rectangle([ux, uy, ux + uw, uy + uh],
                            radius=uh // 2, fill=BG)
    draw.text((ux + 14, uy + 7), ut, font=fn_u, fill=TEXT2)

    # ── Right text block ───────────────────────────────────────────────────────
    rx   = ax + AV + 52
    ry   = ay                         # align with top of avatar
    maxw = OG_W - PAD - INNER - rx

    # Display name — big
    fn_nm = _font(68, bold=True)
    nm    = _truncate(display_name, fn_nm, maxw)
    if fn_nm.getlength(nm) > maxw:
        fn_nm = _font(52, bold=True)
    draw.text((rx, ry), nm, font=fn_nm, fill=TEXT)
    ry += fn_nm.size + 12

    # City · member since
    parts = []
    if city:
        parts.append(city)
    if joined_year:
        parts.append(f"Member since {joined_year}")
    if parts:
        fn_sub = _font(24, bold=False)
        draw.text((rx, ry), "  ·  ".join(parts), font=fn_sub, fill=TEXT2)
        ry += fn_sub.size + 30
    else:
        ry += 28

    # Divider
    draw.line([(rx, ry), (OG_W - PAD - INNER, ry)], fill=BORDER, width=1)
    ry += 28

    # Stats — larger, bolder
    fn_sn = _font(52, bold=True)
    fn_sl = _font(17, bold=False)

    stats   = [(str(active_count), "Active listings"),
               (str(rehomed_count), "Pets rehomed")]
    gap     = 72
    sx      = rx
    for num, label in stats:
        nw = int(fn_sn.getlength(num))
        lw = int(fn_sl.getlength(label))
        cw = max(nw, lw)
        draw.text((sx, ry), num, font=fn_sn, fill=ACCENT)
        draw.text((sx, ry + fn_sn.size + 6), label, font=fn_sl, fill=TEXT2)
        sx += cw + gap

    # Site brand bottom-right of card
    fn_br  = _font(18, bold=True)
    brtext = site_name
    brw    = int(fn_br.getlength(brtext))
    draw.text((OG_W - PAD - INNER - brw, OG_H - PAD - INNER - 2),
              brtext, font=fn_br, fill=ACCENT)

    # Orange bottom strip
    draw.rectangle([(0, OG_H - 5), (OG_W, OG_H)], fill=ACCENT)

    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=True)
    return buf.getvalue()
