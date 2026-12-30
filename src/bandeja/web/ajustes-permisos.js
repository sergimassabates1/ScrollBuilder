"use strict";
// Ajustes › «Permisos que diste con "Sí, siempre"»: las reglas que el usuario
// concedió a todas las conversaciones desde una tarjeta de permiso, con quién las pidió y cuándo, y un botón
// para quitar cada una. Quitarla no toca lo ya concedido a una conversación en curso («Sí, esta vez»): vale
// hasta que ésta acabe. Cuelga debajo del bloque de modelos. textContent siempre.
(function () {
  const { api, h, poner, hace } = window.SBN;
  const S = { lista: null, error: "", quitando: new Set(), aviso: null };
  const nodo = h("section", { class: "pm", id: "aj-permisos", "aria-label": "Permisos concedidos para siempre" });

  const pintarFila = (x) => {
    const ocupado = S.quitando.has(x.regla);
    return h("li", { class: "pm-fila" },
      h("div", { class: "pm-txt" },
        h("code", { class: "pm-regla" }, x.regla),
        h("small", {}, [x.at ? `Concedido ${hace(x.at)}` : "", x.titulo ? `en «${x.titulo}»` : ""].filter(Boolean).join(" · "))),
      h("button", { class: "btn sm", type: "button", disabled: ocupado, "aria-label": `Quitar el permiso ${x.regla}`, onclick: () => quitar(x.regla) }, ocupado ? "Quitando…" : "Quitar"));
  };

  function pintar() {
    const cabeza = [h("h2", {}, "Permisos concedidos para siempre"),
      h("p", { class: "pm-sub" }, "Lo que respondiste «Sí, siempre» a una petición de permiso de una conversación. Vale en todas hasta que lo quites aquí; quitarlo no afecta a lo que ya se concedió «esta vez» a una conversación en curso.")];
    if (!S.lista) {
      poner(nodo, ...cabeza, S.error
        ? h("div", { class: "aj-error" }, h("p", {}, S.error), h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; cargar(); } }, "Reintentar"))
        : h("div", { class: "loading local" }, "Cargando…"));
      return;
    }
    poner(nodo, ...cabeza,
      S.aviso ? h("p", { class: `pm-aviso ${S.aviso.tono}`, role: "status" }, S.aviso.texto) : null,
      S.lista.length
        ? h("ul", { class: "pm-lista" }, ...S.lista.map(pintarFila))
        : h("p", { class: "pm-nota" }, "No has concedido ningún permiso para siempre."));
  }

  async function quitar(regla) {
    if (S.quitando.has(regla)) return;
    S.quitando.add(regla); S.aviso = null; pintar();
    try {
      const r = await api("/api/permisos/quitar", { metodo: "POST", cuerpo: { regla } });
      S.lista = r.siempre || [];
      S.aviso = { texto: "Quitado: las conversaciones nuevas ya no lo tienen.", tono: "ok" };
    } catch (e) {
      // 404: otra pestaña ya la quitó; se recarga la lista y no hay nada que lamentar.
      if (e.status === 404) { await cargarUna(); S.aviso = { texto: "Ya estaba quitado.", tono: "ok" }; }
      else S.aviso = { texto: e.message || "No se pudo quitar.", tono: "mal" };
    }
    S.quitando.delete(regla);
    pintar();
  }

  async function cargarUna() {
    try { const r = await api("/api/permisos"); S.lista = r.siempre || []; S.error = ""; }
    catch (e) {
      // Un núcleo sin esta ruta (404): la sección no sale.
      if (e.status === 404) { S.sinRuta = true; nodo.hidden = true; return; }
      if (!S.lista) S.error = e.status === 0 ? "Sin conexión con el PC." : "No se pudieron leer los permisos.";
    }
  }
  async function cargar() { await cargarUna(); pintar(); }

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar, cambiosAj = SBAJ.cambios;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      if (!nodo.isConnected) SBAJ.nodo.append(nodo);
      pintar();
      if (!S.sinRuta) cargar();
    };
    SBAJ.cambios = (lista) => {
      cambiosAj.call(SBAJ, lista);
      // `config/permisos` es donde viven: si otra pestaña lo cambió, se recarga.
      if (lista.some(([c, id]) => c === "config" && id === "permisos") && !S.quitando.size) cargar();
    };
  }
})();
