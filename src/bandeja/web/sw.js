// Service worker de la Bandeja. Hace dos cosas: si al abrir la app no se llega al ordenador, enseña una pantalla que lo
// dice (al final), y recibe el Web Push y enseña la notificación aunque la PWA esté cerrada y el móvil bloqueado. El aviso llega cifrado del núcleo: {title, body, n, mudo?, suelto?, sesion|tarea|vista|mazo}.
// En la pantalla hay siempre una sola notificación: la nueva sustituye a la que hubiera («3 consultas en el Feed»).
// `mudo`: solo ha bajado el número (`n`); se cambia en la que hay, sin sonar, y con 0 se quita. `suelto`: no habla del
// Feed (el respaldo falla, un plugin). Al tocarla, `mazo` (la clave de una carta, o "" si son varias) abre el Feed y
// `vista`, una vista de extensión por su id.
"use strict";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (ev) => ev.waitUntil(self.clients.claim()));

const TAG = "sb-feed";

// Se cierran las demás a mano: las de versiones anteriores llevan otro `tag`, y no todos los móviles sustituyen por él.
async function mostrar(d, mudo) {
  for (const n of await self.registration.getNotifications()) n.close();
  await self.registration.showNotification(String(d.title || "Scroll Builder"), {
    body: String(d.body || ""),
    tag: TAG,
    renotify: !mudo, // lo nuevo vuelve a sonar aunque sustituya a la anterior
    silent: mudo,
    icon: "/static/icon-192.png",
    data: { sesion: d.sesion || null, tarea: d.tarea || null, mazo: typeof d.mazo === "string" ? d.mazo : null, vista: d.vista || null, suelto: !!d.suelto },
  });
}

// Solo ha bajado el número. Si la persona ya quitó la notificación (o se ve una suelta), no se le pone otra: iOS exige
// enseñar una por cada push (si no, retira la suscripción), así que sale una muda y se cierra al momento.
async function bajar(d) {
  const suyas = (await self.registration.getNotifications()).filter((n) => !(n.data && n.data.suelto));
  if (suyas.length && d.n > 0) return mostrar(d, true);
  for (const n of suyas) n.close();
  await self.registration.showNotification("Scroll Builder", { tag: "sb-cierre", silent: true, icon: "/static/icon-192.png" });
  for (const n of await self.registration.getNotifications({ tag: "sb-cierre" })) n.close();
}

// Los avisos del Feed (los que llevan `mazo`): al tocar uno se abre el Feed entero, así que sobran todos.
async function cerrarFeed() {
  for (const n of await self.registration.getNotifications()) if (typeof (n.data || {}).mazo === "string") n.close();
}

// El número del icono de la app: cuántas cosas del Feed no ha visto (`n`). Donde no se puede (Android enseña un punto), nada.
function ponerNumero(n) {
  if (!Number.isInteger(n) || !self.navigator || !("setAppBadge" in self.navigator)) return Promise.resolve();
  return (n > 0 ? self.navigator.setAppBadge(n) : self.navigator.clearAppBadge()).catch(() => undefined);
}

self.addEventListener("push", (ev) => {
  let d = {};
  try { d = ev.data ? ev.data.json() : {}; } catch (_) { d = { title: "Scroll Builder", body: ev.data ? ev.data.text() : "" }; }
  ev.waitUntil(ponerNumero(d.n));
  ev.waitUntil(d.mudo ? bajar(d) : mostrar(d, false));
});

self.addEventListener("notificationclick", (ev) => {
  ev.notification.close();
  const d = ev.notification.data || {};
  const destino = d.mazo !== null && d.mazo !== undefined ? `?abrir=mazo:${encodeURIComponent(d.mazo)}` : d.sesion ? `?abrir=sesion:${encodeURIComponent(d.sesion)}` : d.tarea ? `?abrir=tarea:${encodeURIComponent(d.tarea)}` : d.vista ? `?abrir=vista:${encodeURIComponent(d.vista)}` : "";
  if (typeof d.mazo === "string") ev.waitUntil(Promise.all([cerrarFeed(), ponerNumero(0)]).catch(() => undefined));
  ev.waitUntil((async () => {
    const abiertas = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of abiertas) {
      if ("focus" in c && !new URL(c.url).pathname.startsWith("/w/")) { // una web privada no es la app
        await c.focus();
        c.postMessage({ tipo: "abrir", sesion: d.sesion || null, tarea: d.tarea || null, mazo: d.mazo === undefined ? null : d.mazo, vista: d.vista || null });
        return;
      }
    }
    await self.clients.openWindow(`/${destino}`);
  })());
});

// --- Con el ordenador apagado o dormido -----------------------------------------------------------------------------
// Solo se atiende abrir o recargar la app; las webs privadas (/w/) y todo lo demás van a la red sin tocar. La pantalla
// va entera en este fichero y no hay caché: en el móvil no se guarda nada de chats, proyectos ni tareas.

// No contesta: fallo de red, o lo que dice Cloudflare cuando el túnel está caído.
const CAIDO = [502, 504, 521, 522, 523, 524, 530];
const ESPERA_MS = 20000; // un equipo dormido no rechaza la conexión: se queda sin contestar

self.addEventListener("fetch", (ev) => {
  const p = ev.request;
  if (p.mode !== "navigate" || p.method !== "GET" || p.destination !== "document" || new URL(p.url).pathname.startsWith("/w/")) return;
  ev.respondWith(new Promise((listo) => {
    const plazo = setTimeout(() => listo(noContesta()), ESPERA_MS);
    fetch(p).then((r) => (CAIDO.includes(r.status) ? noContesta() : r), () => noContesta()).then((r) => { clearTimeout(plazo); listo(r); });
  }));
});

// Pregunta sola cada 5 s (pasado un minuto, cada 15) y al volver a la app; en cuanto contesta, recarga.
function reintentar(caido, espera) {
  let veces = 0, reloj = 0;
  const probar = async () => {
    clearTimeout(reloj);
    if (document.visibilityState === "visible") {
      try {
        const r = await fetch(location.href, { method: "HEAD", cache: "no-store", redirect: "manual", signal: AbortSignal.timeout(espera) });
        if (!caido.includes(r.status)) return location.reload();
      } catch (_) { /* sigue sin contestar */ }
    }
    clearTimeout(reloj);
    reloj = setTimeout(probar, ++veces < 12 ? 5000 : 15000);
  };
  reloj = setTimeout(probar, 5000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") probar(); });
}

function noContesta() {
  const sinRed = self.navigator && self.navigator.onLine === false;
  const titulo = sinRed ? "Este móvil no tiene conexión" : "Tu ordenador no contesta";
  const texto = sinRed ? "Revisa el wifi o los datos. Se abre solo en cuanto vuelva." : "Enciéndelo o despiértalo. Se abre solo en cuanto conteste.";
  const probando = "Reintentando…";
  const boton = "Reintentar ahora";
  // Solo `app.` sabe cambiar de equipo: desde su pantalla se llega a la lista.
  const otros = "Tus equipos";
  const equipos = self.location && self.location.hostname === "app.scrollbuilder.dev" ? `<a href="/_sb/equipos">${otros}</a>` : "";
  const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light dark"><title>Scroll Builder</title>
<style>
:root{--bg:#f7f7f9;--text:#1c1d21;--muted:#6c7079;--accent:#5e6ad2;--on:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#0f1012;--text:#e7e8eb;--muted:#8d929b;--accent:#7c86ea;--on:#0f1012}}
body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;background:var(--bg);color:var(--text);font:16px/1.5 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{box-sizing:border-box;width:100%;max-width:360px;padding:24px;text-align:center}
svg{color:var(--muted)}h1{font-size:20px;margin:16px 0 8px}p{margin:0;color:var(--muted)}
.vivo{margin:24px 0 16px;font-size:14px}.vivo::before{content:"";display:inline-block;width:8px;height:8px;margin-right:8px;border-radius:50%;background:var(--accent);animation:late 1.6s ease-in-out infinite}
@keyframes late{50%{opacity:.25}}@media (prefers-reduced-motion:reduce){.vivo::before{animation:none}}
button{width:100%;min-height:48px;border:0;border-radius:8px;background:var(--accent);color:var(--on);font-family:inherit;font-size:16px;font-weight:600;cursor:pointer}
a{display:inline-block;margin-top:16px;padding:8px;color:var(--accent);font-size:14px}
</style>
<main>
<svg width="72" height="72" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 19h20M10 8.5h4l-4 4h4"/></svg>
<h1>${titulo}</h1>
<p>${texto}</p>
<p class="vivo" role="status">${probando}</p>
<button type="button" onclick="location.reload()">${boton}</button>
${equipos}
</main>
<script>(${reintentar})(${JSON.stringify(CAIDO)}, ${ESPERA_MS})</script>`;
  return new Response(html, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}
