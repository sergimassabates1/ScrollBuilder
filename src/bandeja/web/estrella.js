"use strict";
// La única petición de la estrella: tras unas cuantas cartas contestadas (lo cuenta el servidor, `pedir_estrella.py`), una
// tarjeta pequeña al principio del Feed, en su sitio: no flota, así que no tapa el campo de escribir ni una carta.
// Nunca aparece mientras se está mirando el Feed (movería las cartas bajo el dedo): se apunta fuera de él y sale en la
// siguiente entrada. Solo la enseña quien la apunta en el servidor; si no se puede apuntar, no se enseña.
(function () {
  const { api, h } = window.SBN;
  const REPO = "https://github.com/sergimassabates1/scrollbuilder";
  const ESPERA = 5000, ESPERA_MAX = 300000; // tras un fallo, cada intento espera el doble
  let toca = false, mia = false, preguntado = false, visto = false, enElFeed = false, ocupada = false;
  let tarjeta = null, espera = 0, hasta = 0;

  const seVe = (el) => !!el && el.isConnected && el.getClientRects().length > 0;
  const feedALaVista = () => [...document.querySelectorAll(".cj-feed")].find(seVe);

  function quitar() {
    if (!tarjeta) return;
    const dentro = tarjeta.contains(document.activeElement);
    const feed = tarjeta.parentElement;
    tarjeta.remove();
    tarjeta = null;
    // El foco no se pierde: va a lo primero que se puede tocar del Feed.
    if (dentro && seVe(feed)) {
      // Que se vea: en un post compacto lo primero del DOM es «Detalle», que se oculta si no hay nada que abrir.
      const sitio = [...feed.querySelectorAll(".cj-post button, .cj-post a[href]")].find(seVe) || feed.closest(".cj-vista")?.querySelector("button:not([hidden])");
      if (sitio) sitio.focus({ preventScroll: true });
    }
  }

  function ensenar(feed) {
    mia = false;
    const texto = h("p", {}, "¿Te está sirviendo Scroll Builder? Una estrella en GitHub ayuda a que otros lo encuentren.");
    tarjeta = h("div", { class: "sb-pide", role: "status" }, texto,
      h("div", { class: "sb-pide-b" },
        h("a", { class: "btn sm pri", href: REPO, target: "_blank", rel: "noopener noreferrer", onclick: () => setTimeout(quitar, 0) }, "Dar una estrella"),
        h("button", { class: "btn sm", type: "button", onclick: quitar }, "No, gracias")));
    feed.prepend(tarjeta); // entera y antes de que se pinte la vista: nada se mueve después
    setTimeout(() => { texto.textContent += ""; }, 50); // un cambio ya en la página: el lector de pantalla lo anuncia
  }

  // Una petición al servidor; si falla, no se repite hasta pasada la espera.
  async function pedir(ruta, opciones) {
    ocupada = true;
    try {
      const r = await api(ruta, opciones);
      espera = 0;
      return r;
    } catch (_) {
      espera = Math.min(espera ? espera * 2 : ESPERA, ESPERA_MAX);
      hasta = Date.now() + espera;
      return null;
    } finally {
      ocupada = false;
    }
  }

  async function mirar() {
    const feed = feedALaVista();
    const entra = !!feed && !enElFeed;
    enElFeed = !!feed;
    if (tarjeta && !seVe(tarjeta)) quitar(); // al cambiar de vista
    if (feed) visto = true;
    if (mia && entra) { ensenar(feed); return; }
    if (ocupada || Date.now() < hasta) return;
    if (!preguntado) {
      if (!feed) return; // sin haber visto el Feed (p. ej. sin sesión) no se pregunta
      const r = await pedir("/api/pedir-estrella");
      if (r) { preguntado = true; toca = toca || !!r.toca; mirar(); }
    } else if (toca && visto && !feed) {
      const r = await pedir("/api/pedir-estrella/mostrada", { metodo: "POST", cuerpo: {} });
      if (r) { toca = false; mia = !!r.pedir; }
    }
  }
  const activa = () => toca || mia || tarjeta || !preguntado;

  // El observador corre antes de pintar: por eso la tarjeta entra a la vez que la vista.
  new MutationObserver(() => { if (activa()) mirar(); }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["hidden", "class", "style"] });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || ev.defaultPrevented || !seVe(tarjeta)) return;
    if ([...document.querySelectorAll('[aria-modal="true"], .cj-hoja, .cj-menu-l')].some(seVe)) return; // ese Escape es de otro
    quitar();
  });
  window.addEventListener("sb:respondida", async () => {
    try {
      const r = await api("/api/pedir-estrella", { metodo: "POST", cuerpo: {} });
      toca = !!(r && r.toca);
      if (activa()) mirar();
    } catch (_) { /* pedir una estrella nunca estorba */ }
  });
  mirar();
})();
