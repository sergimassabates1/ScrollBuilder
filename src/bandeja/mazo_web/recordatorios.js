// Los recordatorios en el Feed: el tipo de carta que sale cuando toca, con «Hecho», «Más tarde» (con
// cuándo) y «Descartar». Lo carga `cartas.js`; sus datos son `recordatorios` de `/api/bandeja`.
"use strict";

(() => {
  const DIA = 86400e3;
  const ruta = (id, accion) => `/api/recordatorios/${encodeURIComponent(id)}/${accion}`;

  // Cuándo dejarlo: las horas de siempre y, además, días o una fecha.
  function cuandos(Z, ahora) {
    const a = (dias) => { const d = new Date(ahora + dias * DIA); d.setHours(9, 0, 0, 0); return d; };
    const dia = (d) => d.toLocaleDateString("es-ES", { weekday: "short", day: "numeric", month: "short" });
    return [...Z.horasMasTarde(ahora),
      { etiqueta: "En 3 días", detalle: dia(a(3)), hasta: a(3) },
      { etiqueta: "En una semana", detalle: dia(a(7)), hasta: a(7) }];
  }

  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const cerrar = (ctx, c, accion, texto) => ({ texto, commit: (s) => ctx.apiSeguro(ruta(c.dato.id, accion), { cuerpo: { if_version: c.dato.version }, etiqueta: "Respuesta", seguir: s }) });

    function posponer(ctx, J, c, hasta, detalle) {
      ctx.cerrarHoja();
      const x = ctx.E.c;
      ctx.decidir(J, c, `Pospuesta hasta ${detalle}`, (s) => x.posponerTarea(c.dato, hasta, s), "mas-tarde", (p) => {
        const v = p.resultado && p.resultado.version;
        if (v === undefined || v === null) throw new Error("falta la versión de la tarea");
        return ctx.api(`/api/tareas/${encodeURIComponent(c.dato.id)}/posponer`, { metodo: "POST", cuerpo: { if_version: v, hasta: null } });
      });
    }

    // El aviso de la cola lleva a su pantalla; mirarla no contesta la carta.
    const alaVista = (ctx, c) => (c.dato.vista === "tus-cambios"
      ? [ctx.h("button", { class: "cj-link", type: "button", onclick: () => window.BandejaExt.irA(c.dato.vista) }, "Ver tus cambios")] : []);

    function masTarde(ctx, J, c) {
      const { h } = ctx;
      const lista = h("div", { class: "cj-horas" }, ...cuandos(ctx.Z, Date.now()).map((o) =>
        h("button", { class: "cj-r", type: "button", onclick: () => posponer(ctx, J, c, o.hasta, o.id === "manana" ? /*tr*/"mañana" : o.detalle) }, h("b", {}, o.etiqueta), h("small", {}, o.detalle))));
      const fecha = h("input", { class: "cj-ta", type: "datetime-local", "aria-label": "Otra fecha" });
      const poner = h("button", { class: "cj-r", type: "button" }, "Dejar para esa fecha");
      poner.addEventListener("click", () => {
        const d = new Date(fecha.value);
        if (!isFinite(d) || d <= new Date()) { fecha.focus(); return; }
        posponer(ctx, J, c, d, d.toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }));
      });
      const atras = h("button", { class: "cj-r sec", type: "button", onclick: () => ctx.cerrarHoja() }, "Atrás");
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "Dejarla para más tarde" }, h("p", { class: "cj-hoja-t" }, "Recuérdamelo más tarde"), lista, fecha, poner, atras);
      J.vista.el.append(hoja);
      J.hoja = hoja; J.hojaDe = null;
      lista.querySelector("button").focus();
      return true;
    }

    // Con opciones se decide aquí mismo: una fila por opción y «Hecho» suelto. Deslizar no decide: no tiene vuelta.
    function opciones(ctx, J, c, v) {
      const { h } = ctx;
      const p = c.dato.pregunta;
      const filas = p.options.map((o, k) => {
        const rec = o === p.recommended;
        const b = window.SBPIEZAS.opcion({ letra: String.fromCharCode(65 + k), label: o, rec, attrs: { "data-resp": "o" + k } });
        b.addEventListener("click", () => ctx.responder(J, c, { id: "decidir", eleccion: o }, b));
        return b;
      });
      const hecho = h("button", { class: "cj-link cj-hecho", type: "button", "data-resp": "hecho" }, "Hecho");
      hecho.addEventListener("click", () => ctx.responder(J, c, { id: "hecho" }, hecho));
      return [h("p", { class: "cj-pregunta-rec" }, p.text), ...filas, hecho];
    }
    const decidir = (ctx, c, eleccion) => ({ texto: `Decidido: ${eleccion.slice(0, 60)}`, commit: (s) => ctx.apiSeguro(ruta(c.dato.id, "decidir"), { cuerpo: { eleccion, if_version: c.dato.version }, etiqueta: "Respuesta", texto: eleccion, seguir: s }) });

    api.tipo({
      id: "recordatorio", nombre: "Recordatorio", sello: "#d97706", detalle: "Algo que pediste que te recordaran", respuestas: ["Hecho"], acepta: true,
      fuentes: [{ clave: "recordatorios", fuente: "recordatorio" }],
      carta: (it) => ({ titulo: it.title, texto: it.texto || "", detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: it.id }),
      respuestasDe: (c) => (c.dato.pregunta ? [] : [{ id: "hecho", label: "Hecho", primaria: true }]),
      ui: {
        // sin nada que decidir no hay qué comentar; con opciones, el micro es la decisión libre
        sinComentar: (c) => !c.dato.pregunta,
        libre: (ctx, J, c, texto) => { const d = decidir(ctx, c, texto); ctx.decidir(J, c, d.texto, d.commit, "respuesta"); },
        dom: (ctx, J, c, st, v, rs) => (c.dato.pregunta ? opciones(ctx, J, c, v) : [...rs.map((r) => {
          const b = ctx.h("button", { class: "cj-r pri", type: "button", "data-resp": r.id }, r.label);
          b.addEventListener("click", () => ctx.responder(J, c, r, b));
          return b;
        }), ...alaVista(ctx, c)]),
        accion: (ctx, J, c, r, _nota, st) => {
          if (r.id === "decidir") return decidir(ctx, c, r.eleccion);
          return cerrar(ctx, c, "hecho", "Hecho");
        },
        descartar: (ctx, J, c) => cerrar(ctx, c, "descartar", "Descartada"),
        masTarde,
        // en «Pospuestas»: traerlo ya o descartarlo
        traer: (ctx, x) => ctx.E.c.posponerTarea(x, null),
        descartarPospuesta: (ctx, x, post) => post(ruta(x.id, "descartar"), { if_version: x.version }),
      },
    });
  });
})();
