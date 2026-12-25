{% load static %}/* Yummy Bakes service worker. Bump VERSION to clear every visitor's saved copy. */
const VERSION = 'v3-{{ site.phone_digits }}';
const SHELL = 'yb-shell-' + VERSION;
const PAGES = 'yb-pages-' + VERSION;
const PHOTOS = 'yb-photos-' + VERSION;
const MAX_PHOTOS = 60;
const OFFLINE_URL = '{% url "offline" %}';
const SHELL_FILES = [
  OFFLINE_URL,
  '{% static "css/style.css" %}',
  '{% static "js/pwa.js" %}',
  '{% static "images/logo-full.webp" %}'
];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(SHELL).then(c => c.addAll(SHELL_FILES)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  const keep = [SHELL, PAGES, PHOTOS];
  event.waitUntil(
    caches.keys()
      .then(names => Promise.all(names.filter(n => n.startsWith('yb-') && !keep.includes(n)).map(n => caches.delete(n))))
      .then(() => self.clients.claim())
  );
});

// Only public browsing pages are saved. Orders, forms, login and admin never are.
const isPublicPage = path => /^\/(menu\/.*|gallery\/|about\/|faq\/)?$/.test(path);

async function save(cacheName, request, response, limit) {
  const cache = await caches.open(cacheName);
  await cache.put(request, response);
  if (limit) {
    const keys = await cache.keys();
    await Promise.all(keys.slice(0, Math.max(0, keys.length - limit)).map(k => cache.delete(k)));
  }
}

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;

  // Pages: always try the internet first, so photos and details stay current.
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).then(response => {
        if (response.ok && !response.redirected && isPublicPage(url.pathname)) {
          event.waitUntil(save(PAGES, url.pathname, response.clone()));
        }
        return response;
      }).catch(async () =>
        (isPublicPage(url.pathname) && await caches.match(url.pathname, {ignoreVary: true})) || caches.match(OFFLINE_URL)
      )
    );
    return;
  }

  // Styles, scripts and images: use the saved copy at once, refresh it in the background.
  const isStatic = url.pathname.startsWith('/static/') && !url.pathname.startsWith('/static/admin/');
  const isPhoto = url.pathname.startsWith('/media/gallery/') || url.pathname.startsWith('/media/offers/');
  if (isStatic || isPhoto) {
    event.respondWith((async () => {
      const cached = await caches.match(request, {ignoreVary: true});
      const fresh = fetch(request).then(response => {
        if (response.status === 200) {
          event.waitUntil(save(isPhoto ? PHOTOS : SHELL, request, response.clone(), isPhoto ? MAX_PHOTOS : 0));
        }
        return response;
      });
      if (cached) {
        event.waitUntil(fresh.catch(() => {}));
        return cached;
      }
      return fresh;
    })());
  }
});
