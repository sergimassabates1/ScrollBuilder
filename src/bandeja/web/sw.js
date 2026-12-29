// Service worker de la Bandeja: recibe el Web Push y enseña la notificación aunque la PWA
// esté cerrada y el móvil bloqueado. El aviso llega cifrado del núcleo: {title, body, tag, sesion|tarea|vista|mazo}.
// Una extensión puede dar a todos el mismo tag (un aviso nuevo sustituye al anterior, «3 cosas nuevas
// por decidir») y `mazo` (la clave de la tarjeta de su Bandeja alternativa, o "" si son varias): al tocarlo
// se abre esa Bandeja. `vista` abre una vista de extensión por su id.
// `claves` son las tarjetas que cubre un aviso; un push `{cierra: [claves]}` (tag `sb-cierre`) dice que esas
// tarjetas ya no esperan (retiradas por el editor, contestadas, vencidas) y el service worker cierra sus avisos.
"use strict";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (ev) => ev.waitUntil(self.clients.claim()));

// Las claves de tarjeta que cubre una notificación: las de su `claves` o, si es de una sola, su `mazo`.
function clavesDe(d) {
  const lista = Array.isArray(d.claves) ? d.claves.filter((c) => typeof c === "string" && c) : [];
  if (lista.length) return lista;
  return typeof d.mazo === "string" && d.mazo ? [d.mazo] : [];
}

// Cierra los avisos de las tarjetas que ya no esperan: el que cubre solo tarjetas cerradas se va; uno agrupado con
// alguna que sigue esperando se queda. iOS exige enseñar una notificación por cada push (si no, retira la
// suscripción): se enseña una muda y se cierra al momento, así el cierre no deja nada en la pantalla.
async function cerrarAvisos(cierra) {
  const idas = new Set(cierra.filter((c) => typeof c === "string"));
  const visibles = await self.registration.getNotifications();
  for (const n of visibles) {
    const claves = clavesDe(n.data || {});
    if (claves.length && claves.every((c) => idas.has(c))) n.close();
  }
  await self.registration.showNotification("Scroll Builder", { tag: "sb-cierre", silent: true, icon: "/static/icon-192.png" });
  const mudas = await self.registration.getNotifications({ tag: "sb-cierre" });
  for (const n of mudas) n.close();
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
  if (Array.isArray(d.cierra)) { ev.waitUntil(cerrarAvisos(d.cierra)); return; }
  // iOS exige enseñar siempre una notificación por cada push (si no, retira la suscripción).
  ev.waitUntil(self.registration.showNotification(String(d.title || "Scroll Builder"), {
    body: String(d.body || ""),
    tag: String(d.tag || "bandeja"),
    renotify: true, // con el mismo tag, que el aviso nuevo vuelva a sonar aunque sustituya al anterior
    icon: "/static/icon-192.png",
    data: { sesion: d.sesion || null, tarea: d.tarea || null, mazo: typeof d.mazo === "string" ? d.mazo : null, vista: d.vista || null, claves: Array.isArray(d.claves) ? d.claves.filter((c) => typeof c === "string") : [] },
  }));
});

self.addEventListener("notificationclick", (ev) => {
  ev.notification.close();
  const d = ev.notification.data || {};
  const destino = d.mazo !== null && d.mazo !== undefined ? `?abrir=mazo:${encodeURIComponent(d.mazo)}` : d.sesion ? `?abrir=sesion:${encodeURIComponent(d.sesion)}` : d.tarea ? `?abrir=tarea:${encodeURIComponent(d.tarea)}` : d.vista ? `?abrir=vista:${encodeURIComponent(d.vista)}` : "";
  if (typeof d.mazo === "string") ev.waitUntil(Promise.all([cerrarFeed(), ponerNumero(0)]).catch(() => undefined));
  ev.waitUntil((async () => {
    const abiertas = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of abiertas) {
      if ("focus" in c) {
        await c.focus();
        c.postMessage({ tipo: "abrir", sesion: d.sesion || null, tarea: d.tarea || null, mazo: d.mazo === undefined ? null : d.mazo, vista: d.vista || null });
        return;
      }
    }
    await self.clients.openWindow(`/${destino}`);
  })());
});
