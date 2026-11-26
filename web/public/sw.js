/* Cache only the app shell. API responses, personal trip data and OSM tiles
 * must never enter this shared cache; trip snapshots live in user-scoped data. */
const SHELL_CACHE = "viettravel-shell-v1";

async function storeShell(response) {
  const cache = await caches.open(SHELL_CACHE);
  const html = await response.clone().text();
  const assets = [...html.matchAll(/(?:src|href)=["'](\/assets\/[^"']+)["']/g)]
    .map((match) => match[1]);
  await cache.addAll(assets);
  await cache.put("/index.html", response);
}

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const response = await fetch("/index.html", { cache: "no-cache" });
    if (!response.ok) throw new Error("App shell unavailable");
    await storeShell(response);
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith("viettravel-shell-") && key !== SHELL_CACHE)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;

  if (request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response.ok) event.waitUntil(storeShell(response.clone()).catch(() => {}));
        return response;
      } catch {
        return await caches.match("/index.html") || Response.error();
      }
    })());
  } else if (url.pathname.startsWith("/assets/")) {
    event.respondWith(caches.match(request).then((cached) => cached || fetch(request)));
  }
});
