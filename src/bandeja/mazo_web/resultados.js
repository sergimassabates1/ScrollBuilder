// La carta «Resultado» del Feed: lo que pediste y Claude ya entregó, con «Aceptar» y «Rehacer».
// «Comentar» solo guarda el texto y la carta sigue esperando; «Rehacer» abre el cuadro y la manda a rehacer. Lo carga `cartas.js`; sus datos
// son `resultados` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  const ruta = (id) => `/api/resultados/${encodeURIComponent(id)}/cerrar`;

  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const { medioDe, juntar } = api.P;

    const borradores = new Map(); // tarea → lo escrito que aún no llegó: una entrega más nueva no lo tira

    const leer = (c) => (borradores.has(c.dato.id) ? borradores.get(c.dato.id) : c.dato.comentario) || "";
    const apuntar = (c, st, texto) => { st.comentario = texto; borradores.set(c.dato.id, texto); };

    function enviar(ctx, c, accion, texto) {
      const comentario = String(leer(c)).trim();
      const tocado = comentario || borradores.has(c.dato.id); // borrado a propósito también viaja: el guardado no vuelve
      return { texto, commit: (s) => ctx.apiSeguro(ruta(c.dato.id), { cuerpo: { accion, entrega: c.dato.entrega, ...(tocado ? { comentario } : {}) }, etiqueta: "Respuesta", texto: comentario, seguir: s }).then((r) => { borradores.delete(c.dato.id); return r; }) };
    }

    function pintarComentado(c, p) {
      const t = c.dato.comentario || "";
      p.textContent = t ? `Tu comentario: «${t}»` : "";
      p.hidden = !t;
    }

    function abrirRehacer(ctx, J, c, st, v) {
      ctx.abrirCuadro(J, v, {
        titulo: "Rehacer", ayuda: "Qué cambiarías (opcional)", etiqueta: "Qué cambiarías (opcional)", enviar: "Mandar a rehacer",
        leer: () => leer(c), clave: `resultado:${c.dato.id}`, opcional: true,
        guardar: (texto) => apuntar(c, st, texto),
        alEnviar: () => { ctx.cerrarHoja(); ctx.responder(J, c, { id: "rehacer" }, null); return ""; },
      });
    }

    function abrirComentar(ctx, J, c, st, v) {
      ctx.abrirCuadro(J, v, {
        titulo: "Tu comentario", ayuda: "Dilo o escríbelo", etiqueta: "Tu comentario", enviar: "Guardar el comentario",
        leer: () => leer(c), clave: `comentario:${c.dato.id}`, opcional: true,
        guardar: (texto) => apuntar(c, st, texto),
        alEnviar: (texto) => {
          if (!texto && !c.dato.comentario) return "Escribe o dicta tu comentario.";
          ctx.cerrarHoja();
          apuntar(c, st, texto);
          ctx.apiSeguro(ruta(c.dato.id), { cuerpo: { accion: "comentar", entrega: c.dato.entrega, comentario: texto }, etiqueta: "Comentario", texto })
            .then(() => {
              c.dato.comentario = texto;
              if (borradores.get(c.dato.id) === texto) borradores.delete(c.dato.id);
              for (const p of document.querySelectorAll(`.cj-comentado[data-tarea="${CSS.escape(c.dato.id)}"]`)) pintarComentado(c, p);
              ctx.avisoBreve(J, texto ? "Comentario guardado. Acepta o manda rehacer cuando quieras" : "Comentario borrado");
            })
            .catch((e) => ctx.avisoBreve(J, e.message, 6000));
          return "";
        },
      });
    }

    function botones(ctx, J, c, st, v) {
      const { h } = ctx;
      st.comentario = leer(c);
      const si = h("button", { class: "cj-r pri", type: "button", "data-resp": "aceptar" }, "Aceptar");
      si.addEventListener("click", () => ctx.responder(J, c, { id: "aceptar" }, si));
      const no = h("button", { class: "cj-r", type: "button", "data-resp": "rehacer" }, "Rehacer");
      no.addEventListener("click", () => { if (!J.hoja && !J.ocupada) abrirRehacer(ctx, J, c, st, v); });
      const comentado = h("p", { class: "cj-comentado", "data-tarea": c.dato.id });
      pintarComentado(c, comentado);
      return [comentado, h("div", { class: "cj-pulgares" }, si, no)];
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
        etiquetas: { tarde: "No lo vi", descartar: "Abandonar encargo", gestoIzq: "Con el botón", tituloTarde: "No lo has visto: ¿cuándo te la vuelvo a enseñar?" },
        izquierda: "Abandonar un encargo se hace con su botón.",
        vivo: (c) => (c.dato && c.dato.enlace) || "",
        dom: (ctx, J, c, st, v) => botones(ctx, J, c, st, v),
        comentar: (ctx, J, c, st, v) => abrirComentar(ctx, J, c, st, v),
        accion: (ctx, J, c, r) => {
          if (r.id === "aceptar") return enviar(ctx, c, "aceptar", "Aceptado");
          return enviar(ctx, c, "rehacer", c.dato.retoma ? "A rehacer · Claude la retoma" : "A rehacer · queda pendiente: Claude no la retoma sola");
        },
        descartar: (ctx, J, c) => enviar(ctx, c, "abandonar", "Encargo abandonado"),
      },
    });
  });
})();
