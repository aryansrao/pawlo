// ── Shared utilities for all Pawlo pages ─────────────────────────────────────

const API = window.location.hostname === 'localhost' ? 'http://localhost:8000/api' : '/api';

// ── Date helpers ──────────────────────────────────────────────────────────────
function parseDate(iso) {
  if (!iso) return new Date(0);
  if (!iso.endsWith('Z') && !iso.match(/[+-]\d{2}:\d{2}$/)) return new Date(iso + 'Z');
  return new Date(iso);
}
function timeSince(iso) {
  const s = Math.floor((Date.now() - parseDate(iso).getTime()) / 1000);
  if (s < 5) return 'just now';
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 604800) return `${Math.floor(s / 86400)}d ago`;
  return parseDate(iso).toLocaleDateString([], {month:'short', day:'numeric'});
}
function fmtTime(iso) {
  return parseDate(iso).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
}

// ── API helper ────────────────────────────────────────────────────────────────
async function api(method, path, body, isForm = false) {
  const token = localStorage.getItem('pawlo_token');
  const headers = {};
  if (token) headers['Authorization'] = `Bearer ${token}`;
  if (!isForm && body) headers['Content-Type'] = 'application/json';
  const res = await fetch(`${API}${path}`, {
    method, headers,
    body: isForm ? body : (body ? JSON.stringify(body) : undefined),
  });
  if (res.status === 401) {
    const err401 = await res.json().catch(() => ({}));
    localStorage.removeItem('pawlo_token');
    // On login/register pages we're authenticating — throw so the form can show the error
    if (!window.location.pathname.startsWith('/login') && !window.location.pathname.startsWith('/register')) {
      window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname);
      return null;
    }
    throw new Error(err401.detail || 'Invalid credentials. Please try again.');
  }
  if (!res.ok) { const err = await res.json().catch(() => ({})); throw new Error(err.detail || 'Request failed'); }
  return res.status === 204 ? null : res.json().catch(() => null);
}

// ── XSS escape ───────────────────────────────────────────────────────────────
function esc(s) {
  return (s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

// ── Pet URL helpers ───────────────────────────────────────────────────────────
function slugify(str) {
  return (str||'unnamed').toLowerCase()
    .normalize('NFD').replace(/[\u0300-\u036f]/g,'')
    .replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'') || 'pet';
}
function petUrl(pet) {
  return `/${pet.owner.username}/${slugify(pet.name)}-${pet.id}`;
}
function profileUrl(username) {
  return `/${username}`;
}

// ── Pet type config (no emoji) ────────────────────────────────────────────────
const PET_TYPES = {
  cat:    { label:'Cat',    color:'#ff9a9e', bg:'linear-gradient(135deg,#ff9a9e,#fecfef)' },
  dog:    { label:'Dog',    color:'#6eb5ff', bg:'linear-gradient(135deg,#a1c4fd,#c2e9fb)' },
  bird:   { label:'Bird',   color:'#52c4a0', bg:'linear-gradient(135deg,#84fab0,#8fd3f4)' },
  rabbit: { label:'Rabbit', color:'#90c97a', bg:'linear-gradient(135deg,#d4fc79,#96e6a1)' },
  other:  { label:'Other',  color:'#f0a070', bg:'linear-gradient(135deg,#f6d365,#fda085)' },
};

// ── SVG pet placeholder ───────────────────────────────────────────────────────
function petPlaceholderSVG(type) {
  const t = PET_TYPES[type] || PET_TYPES.other;
  const shapes = {
    cat: `<ellipse cx="30" cy="22" rx="12" ry="10" rx="12" ry="10"/>
          <polygon points="20,15 16,4 26,14" /><polygon points="40,15 44,4 34,14"/>
          <circle cx="25" cy="22" r="2.2" fill="white" opacity=".9"/>
          <circle cx="35" cy="22" r="2.2" fill="white" opacity=".9"/>
          <circle cx="25.6" cy="22.4" r="1.2" fill="#333"/>
          <circle cx="35.6" cy="22.4" r="1.2" fill="#333"/>
          <polygon points="30,27 28,30 32,30" fill="rgba(255,200,210,.9)"/>
          <line x1="12" y1="26" x2="26" y2="27" stroke="white" stroke-width="1" opacity=".7"/>
          <line x1="34" y1="27" x2="48" y2="26" stroke="white" stroke-width="1" opacity=".7"/>`,
    dog: `<ellipse cx="30" cy="26" rx="14" ry="11"/>
          <ellipse cx="18" cy="20" rx="7" ry="11" transform="rotate(-15 18 20)"/>
          <ellipse cx="42" cy="20" rx="7" ry="11" transform="rotate(15 42 20)"/>
          <circle cx="25" cy="24" r="2.2" fill="white" opacity=".9"/>
          <circle cx="35" cy="24" r="2.2" fill="white" opacity=".9"/>
          <circle cx="25.6" cy="24.4" r="1.2" fill="#333"/>
          <circle cx="35.6" cy="24.4" r="1.2" fill="#333"/>
          <ellipse cx="30" cy="31" rx="6" ry="4" opacity=".4"/>
          <ellipse cx="30" cy="30" rx="3.5" ry="2" fill="rgba(120,80,80,.7)"/>`,
    bird: `<ellipse cx="30" cy="26" rx="11" ry="13"/>
           <path d="M19 26 Q10 20 8 26 Q10 32 19 28" />
           <circle cx="35" cy="21" r="2" fill="white" opacity=".9"/>
           <circle cx="35.5" cy="21.3" r="1.1" fill="#333"/>
           <path d="M25 30 L22 33 L28 32 Z" fill="rgba(255,210,100,.9)"/>`,
    rabbit: `<ellipse cx="30" cy="28" rx="12" ry="10"/>
             <ellipse cx="23" cy="14" rx="4.5" ry="11"/>
             <ellipse cx="37" cy="14" rx="4.5" ry="11"/>
             <ellipse cx="23" cy="14" rx="2.5" ry="8" fill="rgba(255,180,200,.7)"/>
             <ellipse cx="37" cy="14" rx="2.5" ry="8" fill="rgba(255,180,200,.7)"/>
             <circle cx="26" cy="26" r="2" fill="white" opacity=".9"/>
             <circle cx="34" cy="26" r="2" fill="white" opacity=".9"/>
             <circle cx="26.5" cy="26.4" r="1.1" fill="#333"/>
             <circle cx="34.5" cy="26.4" r="1.1" fill="#333"/>
             <ellipse cx="30" cy="31" rx="2.5" ry="1.5" fill="rgba(255,180,200,.9)"/>`,
    other: `<path d="M30 10 L33 20 L44 20 L35 27 L38 38 L30 31 L22 38 L25 27 L16 20 L27 20 Z"/>`,
  };
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 60" width="60" height="60" fill="rgba(255,255,255,0.7)">${shapes[type]||shapes.other}</svg>`;
}

// ── Default user avatar via DiceBear (unique per username) ────────────────────
function catAvatarUrl(username) {
  // Uses DiceBear "thumbs" style — friendly, colorful, unique per user
  const seed = encodeURIComponent(username || 'default');
  return `https://api.dicebear.com/7.x/thumbs/svg?seed=${seed}&backgroundColor=b6e3f4,c0aede,d1d4f9,ffd5dc,ffdfbf,f0f4ff&shapeColor=0a5b83,1c799f,69d2e7,f1f4dc,f88c49`;
}

// ── Paw print SVG for empty states ────────────────────────────────────────────
function pawEmptySVG() {
  return `<img src="/static/icon.svg" alt="Pawlo logo" style="width:100%;height:100%;object-fit:contain;display:block;"/>`;
}

// ── Toast ─────────────────────────────────────────────────────────────────────
let _tt;
function toast(msg) {
  let el = document.getElementById('toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; document.body.appendChild(el); }
  el.textContent = msg; el.classList.add('on');
  clearTimeout(_tt); _tt = setTimeout(() => el.classList.remove('on'), 2600);
}

// ── Avatar rendering ──────────────────────────────────────────────────────────
function avatarHTML(user, size = 40) {
  if (user && user.avatar_url) {
    return `<img src="${esc(user.avatar_url)}" style="width:${size}px;height:${size}px;object-fit:cover;border-radius:50%;display:block;"/>`;
  }
  const username = user ? (user.username || user.full_name || '?') : '?';
  return `<img src="${catAvatarUrl(username)}" style="width:${size}px;height:${size}px;border-radius:50%;display:block;"/>`;
}

// ── Site Config (cached from /api/config) ────────────────────────────────────
let _siteConfig = null;
async function getSiteConfig() {
  if (_siteConfig) return _siteConfig;
  try {
    _siteConfig = await fetch('/api/config').then(r => r.json());
  } catch(_) {
    _siteConfig = { site_name: 'Pawlo', site_url: window.location.origin, site_tagline: 'Pet Adoption' };
  }
  return _siteConfig;
}

// ── Dynamic SEO meta updater (for SPA navigation) ────────────────────────────
function setMeta(name, content) {
  if (!content) return;
  let el = document.querySelector(`meta[name="${name}"]`) ||
           document.querySelector(`meta[property="${name}"]`);
  if (!el) {
    el = document.createElement('meta');
    const attr = name.startsWith('og:') || name.startsWith('twitter:') ? 'property' : 'name';
    el.setAttribute(attr, name);
    document.head.appendChild(el);
  }
  el.setAttribute('content', content);
}
function setCanonical(url) {
  let el = document.querySelector('link[rel="canonical"]');
  if (!el) { el = document.createElement('link'); el.rel = 'canonical'; document.head.appendChild(el); }
  el.href = url;
}
async function updatePageMeta({ title, description, image, url, type = 'website' }) {
  const cfg = await getSiteConfig();
  const fullTitle = title ? `${title} | ${cfg.site_name}` : cfg.site_name;
  const img = image || cfg.default_og_image;
  const canonical = url || window.location.href;

  document.title = fullTitle;
  setMeta('description', description);
  setMeta('og:title', title || cfg.site_name);
  setMeta('og:description', description || cfg.site_description);
  setMeta('og:image', img);
  setMeta('og:url', canonical);
  setMeta('og:type', type);
  setMeta('twitter:title', title || cfg.site_name);
  setMeta('twitter:description', description || cfg.site_description);
  setMeta('twitter:image', img);
  setCanonical(canonical);
}

// ── Share helpers ─────────────────────────────────────────────────────────────
async function shareUrl(url, title, text) {
  if (navigator.share) {
    try { await navigator.share({ url, title, text }); return; } catch(e) { if (e.name === 'AbortError') return; }
  }
  navigator.clipboard.writeText(url)
    .then(() => toast('Link copied!'))
    .catch(() => toast('Could not copy'));
}
