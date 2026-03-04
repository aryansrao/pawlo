/* ============================================================
   Pawlo Service Worker — PWA + Push Notifications
   Scope: /  (served from /sw.js by the backend)
   ============================================================ */

const CACHE_NAME   = 'pawlo-v1';
const OFFLINE_URL  = '/';

// ── Install: cache the shell ──────────────────────────────────────────────────
self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache =>
      cache.addAll([OFFLINE_URL])
    )
  );
  self.skipWaiting();
});

// ── Activate: clean old caches ────────────────────────────────────────────────
self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

// ── Fetch: network-first, fall back to cache ──────────────────────────────────
self.addEventListener('fetch', event => {
  // Only handle GET, skip API calls
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.pathname.startsWith('/api/')) return;

  event.respondWith(
    fetch(event.request)
      .then(response => {
        // Cache successful HTML/JS/CSS responses
        if (response.ok && ['document','script','style'].includes(event.request.destination)) {
          const clone = response.clone();
          caches.open(CACHE_NAME).then(c => c.put(event.request, clone));
        }
        return response;
      })
      .catch(() => caches.match(event.request).then(r => r || caches.match(OFFLINE_URL)))
  );
});

// ── Push: show a notification ─────────────────────────────────────────────────
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch {}

  const title   = data.title || 'Pawlo';
  const body    = data.body  || 'You have a new notification';
  const url     = data.url   || '/';
  const type    = data.type  || 'general';

  // Pick an icon based on notification type
  const iconMap = {
    adoption_request:  '/static/icon-192.png',
    adoption_response: '/static/icon-192.png',
    message:           '/static/icon-192.png',
  };

  const options = {
    body,
    icon:  iconMap[type] || '/static/icon-192.png',
    badge: '/static/icon-192.png',
    tag:   type === 'message' ? `msg-${data.conversation_id || 0}` : `adoption-${data.pet_id || 0}`,
    renotify: true,
    vibrate: [200, 100, 200],
    data: { url, type, ...data },
    actions: type === 'adoption_request' ? [
      { action: 'view', title: '👀 View Request' },
    ] : type === 'message' ? [
      { action: 'reply', title: '💬 Open Chat' },
    ] : [
      { action: 'view', title: 'View' },
    ],
  };

  event.waitUntil(
    self.registration.showNotification(title, options)
  );
});

// ── Notification click: open/focus the app ────────────────────────────────────
self.addEventListener('notificationclick', event => {
  event.notification.close();

  const url = event.notification.data?.url || '/';

  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then(windowClients => {
      // If app is already open, focus it and post a message
      for (const client of windowClients) {
        if (new URL(client.url).origin === self.location.origin) {
          client.focus();
          client.postMessage({
            type: 'NOTIFICATION_CLICK',
            data: event.notification.data,
          });
          return;
        }
      }
      // Otherwise open a new window
      return clients.openWindow(url);
    })
  );
});

// ── Push subscription change ──────────────────────────────────────────────────
self.addEventListener('pushsubscriptionchange', event => {
  // Re-subscribe and send new subscription to server
  event.waitUntil(
    self.registration.pushManager.subscribe({ userVisibleOnly: true })
      .then(sub => {
        // Post to all clients so they can update the server
        return clients.matchAll({ type: 'window' }).then(clients => {
          clients.forEach(c => c.postMessage({
            type: 'PUSH_SUBSCRIPTION_CHANGED',
            subscription: sub.toJSON(),
          }));
        });
      })
  );
});
