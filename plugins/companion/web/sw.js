/* Keeps only the page's shell for "Add to home screen", never any data (no offline copies), and
   shows the notifications Jarvis sends while the page is closed. */
const CACHE = "jarvis-shell-25";
const SHELL = ["/", "/app.css", "/in-app.js", "/theme.js", "/phone.js", "/scenes.js", "/wave.js", "/control.js", "/live.js", "/timing.js", "/line-sound.js", "/call.js", "/app.js", "/answer.js", "/icon.svg", "/icon-180.png", "/icon-192.png",
  "/manifest.json", "/fonts/Urbanist-Latin.woff2", "/fonts/Urbanist-LatinExt.woff2", "/fonts/SourceSerif4-Latin.woff2",
  "/fonts/SourceSerif4-LatinExt.woff2", "/fonts/SourceSerif4-Italic-Latin.woff2", "/fonts/SourceSerif4-Italic-LatinExt.woff2"];

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name)))));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname === "/Jarvis.apk") return;
  event.respondWith(fromPc(event.request));
});

/* The PC's own copy, or after a few seconds the kept one: a PC that is asleep never says no, and the page
   can then tell the user what is wrong. */
async function fromPc(request) {
  const late = new Promise((resolve) => setTimeout(resolve, 3000));
  const answer = await Promise.race([fetch(request).catch(() => null), late]);
  return (answer?.ok && answer) || (await caches.match(request, { ignoreSearch: true })) || answer || Response.error();
}

self.addEventListener("push", (event) => {
  let note = {};
  try { note = event.data.json(); } catch { /* shown without words below */ }
  event.waitUntil(self.registration.showNotification(note.title || "Jarvis", {
    body: note.body || "Something is waiting for you.", icon: "/icon-192.png", badge: "/badge.png", data: { tab: note.tab || "home" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const tab = event.notification.data?.tab || "home";
  event.waitUntil((async () => {
    const [page] = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (!page) return self.clients.openWindow(`/?tab=${encodeURIComponent(tab)}`);
    page.postMessage({ tab });
    return page.focus();
  })());
});
