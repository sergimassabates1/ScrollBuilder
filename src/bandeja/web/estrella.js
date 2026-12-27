"use strict";
// La única petición de la estrella: tras unas cuantas respuestas (lo cuenta el servidor, `pedir_estrella.py`), una tarjeta
// pequeña abajo, sin velo ni bloqueo, que se descarta con un toque y no vuelve. Nada a cambio; la app no llama a GitHub.
(function () {
  const { api, h } = window.SBN;
  const REPO = "https://github.com/sergimassabates1/scrollbuilder";
  let tarjeta = null;

  const quitar = () => { if (tarjeta) tarjeta.remove(); tarjeta = null; };

  function pedir() {
    quitar();
    tarjeta = h("aside", { class: "sb-pide", "aria-label": "Una estrella en GitHub" },
      h("p", {}, "¿Te está sirviendo Scroll Builder? Una estrella en GitHub ayuda a que otros lo encuentren."),
      h("div", { class: "sb-pide-b" },
        h("a", { class: "btn sm pri", href: REPO, target: "_blank", rel: "noopener noreferrer", onclick: quitar }, "Dar una estrella"),
        h("button", { class: "btn sm", type: "button", onclick: quitar }, "No, gracias")));
    document.body.append(tarjeta);
  }

  window.addEventListener("sb:respondida", async () => {
    try {
      const r = await api("/api/pedir-estrella", { metodo: "POST", cuerpo: {} });
      if (r && r.pedir) pedir();
    } catch (_) { /* pedir una estrella nunca estorba */ }
  });
})();
