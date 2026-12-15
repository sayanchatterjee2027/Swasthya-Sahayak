/* Swasthya Sahayak PWA service worker.
 * Only the public app shell is cached. API traffic and patient data are never cached.
 */
'use strict';

const CACHE_NAME = 'swasthya-app-shell-v46';
const APP_SHELL = [
  '/app/',
  '/app/manifest.webmanifest',
  '/app/icons/icon-192.png',
  '/app/icons/icon-512.png',
  '/app/icons/icon-192.svg',
  '/app/icons/icon-512.svg',
  '/app/i18n.js',
  '/app/nearby-labs.js',
  '/app/lab-map.html',
  '/app/record-center.js',
  '/app/portal-notifications.js?v=3',
  '/app/portal-notifications.css',
  '/app/admin-dashboard.js?v=3',
  '/app/admin-dashboard.css',
  '/app/activity-logs.js',
  '/app/activity-logs.css',
  '/app/system-monitoring.js',
  '/app/system-monitoring.css',
  '/app/mobile.css?v=43',
  '/app/appointment-directory.js?v=3',
  '/app/appointment-directory.css'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(async cache => {
        await Promise.all(APP_SHELL.map(async path => {
          try { await cache.add(path); }
          catch (error) { console.warn('PWA shell asset could not be cached:', path, error); }
        }));
      })
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(key => key.startsWith('swasthya-app-shell-') && key !== CACHE_NAME).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) return;
  if (!url.pathname.startsWith('/app/')) return;

  if (request.mode === 'navigate' && (url.pathname === '/app/' || url.pathname === '/app/index.html')) {
    event.respondWith(
      // Revalidate the public HTML on navigation, including pull-to-refresh.
      fetch(request, { cache: 'no-cache' })
        .then(response => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then(cache => cache.put('/app/', copy));
          }
          return response;
        })
        .catch(async () => (await caches.match('/app/')) || Response.error())
    );
    return;
  }

  // Cache public app assets for offline startup; never cache API or patient data.
  event.respondWith((async () => {
    const cached = await caches.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    if (response.ok && response.type === 'basic') {
      const copy = response.clone();
      caches.open(CACHE_NAME).then(cache => cache.put(request, copy));
    }
    return response;
  })());
});


// Background medication alerts are delivered here when Web Push is configured.
self.addEventListener('push', event => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; }
  catch (_) { payload = { body: event.data ? event.data.text() : '' }; }
  const title = payload.title || 'Swasthya Sahayak';
  const options = {
    body: payload.body || 'You have a medication reminder.',
    icon: '/app/icons/icon-192.svg',
    badge: '/app/icons/icon-192.svg',
    tag: payload.tag || 'swasthya-medication',
    renotify: false,
    data: { url: payload.url || '/app/' }
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || '/app/', self.location.origin);
  if (target.origin !== self.location.origin || !target.pathname.startsWith('/app/')) return;
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    for (const client of windows) {
      if (new URL(client.url).origin === self.location.origin) {
        await client.focus();
        if ('navigate' in client) await client.navigate(target.href);
        return;
      }
    }
    await self.clients.openWindow(target.href);
  })());
});
