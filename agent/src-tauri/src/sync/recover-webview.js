// Recupera instalações que registraram o Service Worker da edição web no WebView2.
;(async () => {
  if (window.top !== window || location.hostname !== "tauri.localhost" || !navigator.serviceWorker) return;
  const worker = navigator.serviceWorker;
  const expected = new URL("/sw.js", location.origin).href;
  const registration = await worker.getRegistration("/");
  if (!registration || registration.scope !== new URL("/", location.origin).href) return;
  const owned = [registration.active, registration.waiting, registration.installing]
    .some(candidate => candidate?.scriptURL === expected);
  if (!owned) return;
  const controlled = worker.controller?.scriptURL === expected;
  if (await registration.unregister()) {
    try {
      if ("caches" in window) await caches.delete("template-app-desktop-web-v102");
    } finally {
      if (controlled) {
        const entry = new URL("/index.html", location.origin);
        entry.hash = location.hash;
        location.replace(entry.href);
      }
    }
  }
})().catch(error => console.warn("Falha ao recuperar os recursos locais da janela.", error));
