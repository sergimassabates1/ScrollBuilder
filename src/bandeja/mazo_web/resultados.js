// La carta «Resultado» del Feed: lo que pediste y Claude ya entregó, con «Aceptar» y «Rehacer».
// «Rehacer» abre el cuadro del comentario; enviarlo la manda a rehacer. Lo carga `cartas.js`; sus datos
// son `resultados` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  const ruta = (id) => `/api/resultados/${encodeURIComponent(id)}/cerrar`;

  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const { medioDe, juntar } = api.P;

    const borradores = new Map(); // tarea → lo escrito que aún no llegó: una entrega más nueva no lo tira

    const leer = (c, st) => (borradores.has(c.dato.id) ? borradores.get(c.dato.id) : st.comentario) || "";

    function enviar(ctx, c, accion, st, texto) {
      const comentario = accion === "aceptar" ? "" : String(leer(c, st)).trim();
      return { texto, commit: (s) => ctx.apiSeguro(ruta(c.dato.id), { cuerpo: { accion, entrega: c.dato.entrega, ...(comentario ? { comentario } : {}) }, etiqueta: "Respuesta", texto: comentario, seguir: s }).then((r) => { borradores.delete(c.dato.id); return r; }) };
    }

    // «Rehacer» y el bocadillo abren el mismo cuadro: lo escrito es opcional y enviarlo la manda a rehacer.
    function abrirCampo(ctx, J, c, st, v) {
      ctx.abrirCuadro(J, v, {
        titulo: "Rehacer", ayuda: "Qué cambiarías (opcional)", etiqueta: "Qué cambiarías (opcional)", enviar: "Mandar a rehacer",
        leer: () => leer(c, st), clave: `resultado:${c.dato.id}`, opcional: true,
        guardar: (texto) => { st.comentario = texto; borradores.set(c.dato.id, texto); },
        alEnviar: () => { ctx.cerrarHoja(); ctx.responder(J, c, { id: "rehacer" }, null); return ""; },
      });
    }

    function botones(ctx, J, c, st, v) {
      const { h } = ctx;
      st.comentario = leer(c, st);
      const si = h("button", { class: "cj-r pri", type: "button", "data-resp": "aceptar" }, "Aceptar");
      si.addEventListener("click", () => ctx.responder(J, c, { id: "aceptar" }, si));
      const no = h("button", { class: "cj-r", type: "button", "data-resp": "rehacer" }, "Rehacer");
      no.addEventListener("click", () => { if (!J.hoja && !J.ocupada) abrirCampo(ctx, J, c, st, v); });
      return [h("div", { class: "cj-pulgares" }, si, no)];
    }

    api.tipo({
      id: "resultado", nombre: "Resultado", sello: "#c2417a", detalle: "Lo que pediste, ya hecho: lo aceptas o lo mandas rehacer", respuestas: ["Aceptar", "Rehacer"],
      fuentes: [{ clave: "resultados", fuente: "resultado" }],
      carta: (it) => ({
        // a la vista, lo que pediste con tus palabras; qué se hizo y las cifras, tras «Ver más»
        titulo: it.title, texto: it.pedido ? `Pediste: «${it.pedido}»` : it.resumen || "", medios: (it.visuales || []).map(medioDe).filter(Boolean), pasos: [], cifras: [],
        detalle: juntar(it.pedido ? it.resumen : "", ...(it.hecho || []), it.ronda > 1 ? `Entrega: ${it.ronda}.ª` : "", ...(it.cifras || []).filter((m) => m.nombre && m.despues != null).map((m) => `${m.nombre}: ${m.despues}${m.unidad ? ` ${m.unidad}` : ""}`)),
        sesion: null, tarea: it.id,
      }),
      respuestasDe: () => [{ id: "aceptar", label: "Aceptar", primaria: true }, { id: "rehacer", label: "Rehacer" }],
      ui: {
        sinInverso: true,
        nombreVivo: "Probar",
        detalleTrasBoton: true,
        etiquetas: { tarde: "No lo vi", descartar: "Abandonar encargo", gestoIzq: "Con el botón", tituloTarde: "No lo has visto: ¿cuándo te la vuelvo a enseñar?" },
        izquierda: "Abandonar un encargo se hace con su botón.",
        vivo: (c) => (c.dato && c.dato.enlace) || "",
        dom: (ctx, J, c, st, v) => botones(ctx, J, c, st, v),
        comentar: (ctx, J, c, st, v) => abrirCampo(ctx, J, c, st, v),
        accion: (ctx, J, c, r, _nota, st) => {
          if (r.id === "aceptar") return enviar(ctx, c, "aceptar", st, "Aceptado");
          return enviar(ctx, c, "rehacer", st, c.dato.retoma ? "A rehacer · Claude la retoma" : "A rehacer · queda pendiente: Claude no la retoma sola");
        },
        descartar: (ctx, J, c, st) => enviar(ctx, c, "abandonar", st, "Encargo abandonado"),
      },
    });
  });
})();
