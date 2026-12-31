// Service worker de la Bandeja: recibe el Web Push y enseña la notificación aunque la PWA esté cerrada y el móvil
// bloqueado. El aviso llega cifrado del núcleo: {title, body, n, mudo?, suelto?, sesion|tarea|vista|mazo}.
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
