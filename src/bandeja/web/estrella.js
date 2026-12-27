"use strict";
// La única petición de la estrella: tras unas cuantas cartas contestadas (lo cuenta el servidor, `pedir_estrella.py`), una
// tarjeta pequeña al principio del Feed, en su sitio: no flota, así que no tapa el campo de escribir ni una carta. Fuera del
// Feed espera; al salir de él se quita. Se da por pedida solo cuando se ha visto. La app no llama a GitHub.
(function () {
  const { api, h } = window.SBN;
  const REPO = "https://github.com/sergimassabates1/scrollbuilder";
  let toca = false, preguntado = false, tarjeta = null, vista = null, pendiente = 0;

  const seVe = (el) => !!el && el.isConnected && el.getClientRects().length > 0;
  const feedALaVista = () => [...document.querySelectorAll(".cj-feed")].find(seVe);

  function quitar() {
    if (!tarjeta) return;
    const dentro = tarjeta.contains(document.activeElement);
    const feed = tarjeta.parentElement;
    if (vista) vista.disconnect();
    tarjeta.remove();
    tarjeta = vista = null;
    // El foco no se pierde: va a lo primero que se puede tocar del Feed.
    if (dentro && seVe(feed)) {
      const sitio = feed.querySelector(".cj-post button, .cj-post a[href]") || feed.closest(".cj-vista")?.querySelector("button:not([hidden])");
      if (sitio) sitio.focus({ preventScroll: true });
    }
  }
  const cerrar = () => { toca = false; quitar(); };

  function ensenar(feed) {
    tarjeta = h("div", { class: "sb-pide", role: "status" });
    feed.prepend(tarjeta);
    const t = tarjeta;
    // El contenido entra después: así el lector de pantalla lo anuncia.
    setTimeout(() => {
      if (t !== tarjeta) return;
      t.append(
        h("p", {}, "¿Te está sirviendo Scroll Builder? Una estrella en GitHub ayuda a que otros lo encuentren."),
        h("div", { class: "sb-pide-b" },
          h("a", { class: "btn sm pri", href: REPO, target: "_blank", rel: "noopener noreferrer", onclick: () => setTimeout(cerrar, 0) }, "Dar una estrella"),
          h("button", { class: "btn sm", type: "button", onclick: cerrar }, "No, gracias")));
      vista = new IntersectionObserver((e) => {
        if (!e.some((x) => x.intersectionRatio >= 0.6)) return;
        vista.disconnect();
        toca = false; // ya se ha visto: esta es la única vez
        api("/api/pedir-estrella/mostrada", { metodo: "POST", cuerpo: {} }).catch(() => null);
      }, { threshold: 0.6 });
      vista.observe(t);
    }, 50);
  }

  async function mirar() {
    pendiente = 0;
    if (tarjeta) { if (!seVe(tarjeta)) quitar(); return; }
    const feed = feedALaVista();
    if (!feed) return;
    if (!preguntado) {
      preguntado = true; // la web recién abierta: puede que quedara pendiente
      try { toca = (await api("/api/pedir-estrella")).toca || toca; } catch (_) { preguntado = false; return; }
    }
    if (toca && !tarjeta && seVe(feed)) ensenar(feed);
  }
  const luego = () => { if (!pendiente && (toca || tarjeta || !preguntado)) pendiente = setTimeout(mirar, 150); };

  new MutationObserver(luego).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["hidden", "class"] });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || ev.defaultPrevented || !seVe(tarjeta)) return;
    if ([...document.querySelectorAll('[aria-modal="true"], .cj-hoja, .cj-menu-l')].some(seVe)) return; // ese Escape es de otro
    cerrar();
  });
  window.addEventListener("sb:respondida", async () => {
    try {
      const r = await api("/api/pedir-estrella", { metodo: "POST", cuerpo: {} });
      toca = !!(r && r.toca);
      luego();
    } catch (_) { /* pedir una estrella nunca estorba */ }
  });
  luego();
})();
