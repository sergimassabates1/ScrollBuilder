// La carta «Resultado» del Feed: lo que pediste y Claude ya entregó, con «👍 Aceptar» y «👎 Rehacer».
// El primer «Rehacer» abre el campo del comentario; el segundo lo manda. Lo carga `cartas.js`; sus datos
// son `resultados` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  const ruta = (id) => `/api/resultados/${encodeURIComponent(id)}/cerrar`;

  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const { medioDe, juntar } = api.P;

    const borradores = new Map(); // tarea → lo escrito que aún no llegó: una entrega más nueva no lo tira

    function enviar(ctx, c, accion, st, texto) {
      const comentario = accion === "aceptar" ? "" : String(st.comentario || "").trim();
      if (comentario) borradores.set(c.dato.id, comentario);
      return { texto, commit: (s) => ctx.apiSeguro(ruta(c.dato.id), { cuerpo: { accion, entrega: c.dato.entrega, ...(comentario ? { comentario } : {}) }, etiqueta: "Respuesta", texto: comentario, seguir: s }).then((r) => { borradores.delete(c.dato.id); return r; }) };
    }

    function abrirCampo(J, c, st, v) {
      st.rehacer = true;
      v.repintarResp();
      const caja = v.el.querySelector(".cj-rehacer");
      if (caja) { caja.focus(); caja.scrollIntoView({ block: "nearest" }); }
    }

    function botones(ctx, J, c, st, v) {
      const { h } = ctx;
      if (st.comentario === undefined && borradores.has(c.dato.id)) { st.comentario = borradores.get(c.dato.id); st.rehacer = true; }
      const si = h("button", { class: "cj-r pri", type: "button", "data-resp": "aceptar" }, "👍 ", "Aceptar");
      si.addEventListener("click", () => ctx.responder(J, c, { id: "aceptar" }, si));
      const no = h("button", { class: "cj-r", type: "button", "data-resp": "rehacer" }, "👎 ", st.rehacer ? "Mandar a rehacer" : "Rehacer");
      no.addEventListener("click", () => { if (st.rehacer) ctx.responder(J, c, { id: "rehacer" }, no); else abrirCampo(J, c, st, v); });
      const out = [h("div", { class: "cj-pulgares" }, si, no)];
      if (st.rehacer) {
        const ta = h("textarea", { class: "cj-ta cj-rehacer", rows: "2", maxlength: "280", placeholder: "Qué cambiarías (opcional)", "aria-label": "Qué cambiarías (opcional)" });
        ta.value = st.comentario || "";
        ta.addEventListener("input", () => { st.comentario = ta.value; });
        out.push(ta);
      }
      return out;
    }

    api.tipo({
      id: "resultado", nombre: "Resultado", sello: "#c2417a", detalle: "Lo que pediste, ya hecho: lo aceptas o lo mandas rehacer", respuestas: ["Aceptar", "Rehacer"], portada: true,
      fuentes: [{ clave: "resultados", fuente: "resultado" }],
      carta: (it) => ({
        titulo: it.title, texto: it.resumen || "", detalle: juntar(...(it.hecho || [])), medios: (it.visuales || []).map(medioDe).filter(Boolean), pasos: [],
        cifras: [...(it.ronda > 1 ? [{ k: "Entrega", v: `${it.ronda}.ª` }] : []), ...(it.cifras || []).filter((m) => m.nombre && m.despues != null).map((m) => ({ k: String(m.nombre).slice(0, 18), v: `${m.despues}${m.unidad ? ` ${m.unidad}` : ""}` }))].slice(0, 3),
        sesion: null, tarea: it.id,
      }),
      respuestasDe: () => [{ id: "aceptar", label: "Aceptar", primaria: true }, { id: "rehacer", label: "Rehacer" }],
      ui: {
        sinInverso: true,
        etiquetas: { tarde: "No lo vi", descartar: "Abandonar encargo", gestoIzq: "Con el botón", tituloTarde: "No lo has visto: ¿cuándo te la vuelvo a enseñar?" },
        izquierda: "Abandonar un encargo se hace con su botón.",
        vivo: (c) => (c.dato && c.dato.enlace) || "",
        dom: (ctx, J, c, st, v) => botones(ctx, J, c, st, v),
        comentar: (_ctx, J, c, st, v) => abrirCampo(J, c, st, v),
        accion: (ctx, J, c, r, _nota, st) => {
          if (r.id === "aceptar") return enviar(ctx, c, "aceptar", st, "Aceptado");
          return enviar(ctx, c, "rehacer", st, c.dato.retoma ? "A rehacer · Claude la retoma" : "A rehacer · queda pendiente: Claude no la retoma sola");
        },
        descartar: (ctx, J, c, st) => enviar(ctx, c, "abandonar", st, "Encargo abandonado"),
      },
    });
  });
})();
