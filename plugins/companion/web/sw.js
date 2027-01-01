/* Keeps only the page's shell for "Add to home screen", never any data (no offline copies), and
   shows the notifications Jarvis sends while the page is closed. */
const CACHE = "jarvis-shell-30";
const SHELL = ["/", "/app.css", "/in-app.js", "/theme.js", "/phone.js", "/scenes.js", "/wave.js", "/control.js", "/live.js", "/timing.js", "/line-sound.js", "/call.js", "/ring.js", "/app.js", "/answer.js", "/steps.js", "/icon.svg", "/icon-180.png", "/icon-192.png",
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
  event.waitUntil(note.ring ? ringOut(note) : note.over ? ringOver(note) : self.registration.showNotification(note.title || "Jarvis", {
    body: note.body || "Something is waiting for you.", icon: "/icon-192.png", badge: "/badge.png", data: { tab: note.tab || "home" },
    ...(note.tag ? { tag: note.tag, renotify: true } : {}),
  }));
});

/* Jarvis calls: the notification sounds and buzzes again and again, until it is answered, wiped away or
   over. When the page is on the screen it rings itself (ring.js). */
async function ringOut(note) {
  const until = Date.now() + note.secs * 1000;
  for (let first = true; Date.now() < until; first = false) {
    const pages = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (pages.some((page) => page.visibilityState === "visible")) return;
    if (!first && !(await stillRings(note.ring))) return;
    await self.registration.showNotification(note.title, {
      body: note.body, icon: "/icon-192.png", badge: "/badge.png", tag: "ring", renotify: true, requireInteraction: true,
      vibrate: [700, 400, 700, 400, 700], data: { ring: note.ring },
      actions: [{ action: "decline", title: "Decline" }, { action: "answer", title: "Answer" }],
    });
    await new Promise((done) => setTimeout(done, 5000));
  }
}

/* This call's notification, while nobody wiped it away and nothing took its place. */
const stillRings = async (ring) => (await self.registration.getNotifications({ tag: "ring" })).some((notice) => notice.data?.ring === ring);

/* Another device answered, or the user said no there: the ringing one becomes a quiet line. */
async function ringOver(note) {
  if (!(await stillRings(note.over))) return;
  await self.registration.showNotification(note.title, { body: note.body, icon: "/icon-192.png", badge: "/badge.png", tag: "ring", silent: true });
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const { ring, tab = "home" } = event.notification.data || {};
  if (ring && event.action === "decline") {
    const no = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: ring }) };
    return event.waitUntil(fetch("/api/ring/decline", no).catch(() => {}));
  }
  event.waitUntil((async () => {
    const [page] = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (!page) return self.clients.openWindow(ring ? `/?call=1&ring=${encodeURIComponent(ring)}` : `/?tab=${encodeURIComponent(tab)}`);
    page.postMessage({ tab, ring });
    return page.focus();
  })());
});
