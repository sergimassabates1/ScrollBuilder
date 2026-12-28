"use strict";
// La vista «Consumo». El componente es `graficos.js`, que otra extensión puede montar dentro de una vista suya.
(function () {
  const { h } = BandejaExt;
  const nodo = h("div", { class: "cs-vista" }, h("header", { class: "cs-titulo" }, h("h2", {}, "Consumo")));
  let pieza = null;
  // Los gráficos (`window.BandejaConsumo`) se piden la primera vez que se van a pintar; sin red, a la siguiente.
  let pedido = null;
  function graficos() {
    if (!pedido) pedido = new Promise((ok) => {
      const v = document.querySelector('meta[name="bandeja-web"]')?.content || "";
      const el = BandejaExt.h("script", { src: `/consumo/graficos.js?v=${v}` });
      el.addEventListener("load", () => ok(window.BandejaConsumo));
      el.addEventListener("error", () => { el.remove(); pedido = null; ok(null); });
      document.head.append(el);
    });
    return pedido;
  }
  BandejaExt.vista("consumo", {
    montada: () => nodo.isConnected, // un repintado no saca el nodo de la página: el foco se queda donde estaba
    montar(donde) {
      if (donde) donde.replaceWith(nodo);
      if (pieza) { pieza.montar(); return; }
      graficos().then((c) => {
        if (!c) return;
        if (!pieza) { pieza = c; nodo.append(c.nodo); }
        c.montar();
      });
    },
  });
})();
