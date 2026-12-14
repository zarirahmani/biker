// Caches only the static app shell -- /chat, /config, /stt, /tts, and anything else
// dynamic always goes straight to the network, never served stale.
const CACHE_NAME = "biker-shell-v6";
const SHELL_ASSETS = ["/", "/manifest.json", "/icons/icon-192.png", "/icons/icon-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (["/chat", "/config", "/stt", "/tts"].some((p) => url.pathname.startsWith(p))) return;

  event.respondWith(caches.match(event.request).then((cached) => cached || fetch(event.request)));
});
