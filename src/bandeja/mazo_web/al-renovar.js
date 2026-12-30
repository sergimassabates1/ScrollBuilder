// «Enviar cuando se renueve» en el Feed: el envío que espera la hora (no pide nada, no suma en el
// número de la barra) y cómo acabó. Lo carga `cartas.js`; sus datos son `al_renovar` de `/api/bandeja`.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const visto = (ctx, id, seguir) => ctx.apiSeguro(`/api/al-renovar/${encodeURIComponent(id)}/visto`, { cuerpo: {}, etiqueta: "Respuesta", seguir });
    const anular = (ctx, c) => ({ texto: /*tr*/"Envío anulado", commit: (s) => ctx.apiSeguro(`/api/sesiones/${encodeURIComponent(c.dato.id)}/al-renovar`, { metodo: "DELETE", etiqueta: "Respuesta", seguir: s }) });
    const cerrar = (ctx, c) => ({ texto: /*tr*/"Visto", commit: (s) => visto(ctx, c.dato.id, s) });

    function titulo(it) {
      if (it.estado === "esperando") return /*tr*/`Tu encargo saldrá solo ${window.SBLIM.cuando(it.hasta)}`;
      if (it.estado === "enviando") return /*tr*/"Enviando…";
      if (it.estado === "contestado") return /*tr*/"Enviado y contestado";
      return /*tr*/"No se ha podido enviar";
    }
    function texto(it) {
      const pedido = it.encargo ? `«${it.encargo}»` : "";
      if (it.estado === "contestado") return `${pedido ? `${pedido}. ` : ""}${/*tr*/"Salió al renovarse el límite."}`;
      if (it.estado === "fallo" && it.hasta) return `${pedido} ${/*tr*/`Tu límite se renueva ${window.SBLIM.cuando(it.hasta)}.`}`.trim();
      return pedido;
    }
    const respuestas = (it) => {
      if (it.estado === "esperando") return [{ id: "anular", label: /*tr*/"Anular envío" }];
      if (it.estado === "enviando") return [];
      return [{ id: "abrir", label: it.estado === "contestado" ? /*tr*/"Ver respuesta" : /*tr*/"Abrir conversación", primaria: true }, { id: "visto", label: /*tr*/"Visto" }];
    };

    api.tipo({
      id: "al-renovar", nombre: "Límite de uso", sello: "#64748b", detalle: "Lo que dejaste para cuando se renueve tu límite", respuestas: ["Visto"],
      fuentes: [{ clave: "al_renovar", fuente: "al-renovar" }],
      carta: (it) => ({ titulo: titulo(it), texto: texto(it), detalle: [], medios: [], pasos: [], cifras: [], sesion: it.id, tarea: null }),
      respuestasDe: (c) => respuestas(c.dato),
      ui: {
        sinComentar: true, sinInverso: true,
        dom: (ctx, J, c, st, v, rs) => rs.map((r) => {
          const b = ctx.h("button", { class: `cj-r${r.primaria ? " pri" : ""}`, type: "button", "data-resp": r.id }, r.label);
          b.addEventListener("click", () => {
            // Abrir la conversación es ver cómo acabó: la carta se va con ello.
            if (r.id === "abrir") { visto(ctx, c.dato.id).catch(() => null); ctx.E.c.abrirSesion(c.dato.id); return; }
            ctx.responder(J, c, r, b);
          });
          return b;
        }),
        accion: (ctx, J, c, r) => (r.id === "anular" ? anular(ctx, c) : cerrar(ctx, c)),
        descartar: (ctx, J, c) => (c.dato.estado === "esperando" ? anular(ctx, c) : cerrar(ctx, c)),
      },
    });
  });
})();
