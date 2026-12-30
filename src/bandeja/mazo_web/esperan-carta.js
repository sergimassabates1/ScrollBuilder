// Lo que espera algo de la persona, en el Feed (`bandeja.esperan`): una carta por tarea que frena a Claude o vence pronto,
// con «Hecho» y «Que lo haga Claude», y una por proyecto con las demás, que se abren de una en una. Lo carga
// `cartas.js`; sus datos son `esperan` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  const VISTAS = 4; // filas de la carta que junta, antes de «Ver las N restantes»
  const HORA = 3600e3;
  const ruta = (id, accion) => `/api/tareas/${encodeURIComponent(id)}/${accion}`;

  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const PZ = window.SBPIEZAS;
    const juntas = (c) => Array.isArray(c.dato.tareas);
    const abrir = (id) => window.BandejaExt.abrirTarea(id);
    const enviar = (ctx, texto, url, opciones) => ({ texto, commit: (s) => ctx.apiSeguro(url, { etiqueta: "Respuesta", seguir: s, ...opciones }) });
    const hecha = (ctx, c) => enviar(ctx, "Hecho", `/api/tareas/${encodeURIComponent(c.dato.id)}`, { metodo: "PATCH", cuerpo: { if_version: c.dato.version, cambios: { status: "done" } } });
    const aClaude = (ctx, c) => enviar(ctx, "Se la queda Claude", ruta(c.dato.id, "quien"), { metodo: "POST", cuerpo: { claude: true, if_version: c.dato.version } });
    // «No ahora» no cancela nada: la carta vuelve mañana (cancelar se hace en la ficha de la tarea).
    const ahoraNo = (ctx, c) => enviar(ctx, "Vuelve mañana", "/api/mazo/posponer", { metodo: "POST", cuerpo: { key: c.key, hasta: new Date(Date.now() + 24 * HORA).toISOString() } });

    function boton(ctx, J, c, r, clase) {
      const b = ctx.h("button", { class: clase, type: "button", "data-resp": r.id }, r.label);
      b.addEventListener("click", () => ctx.responder(J, c, r, b));
      return b;
    }

    function lista(ctx, c) {
      const { h } = ctx;
      const fila = (t, k) => {
        const b = PZ.opcion({ letra: String(k + 1), label: t.title, attrs: { "data-tarea": t.id } });
        b.addEventListener("click", () => abrir(t.id));
        return b;
      };
      const todas = c.dato.tareas;
      const caja = h("div", { class: "esp-lista" }, ...todas.slice(0, VISTAS).map(fila));
      const restan = todas.length - VISTAS;
      if (restan <= 0) return [caja];
      const mas = h("button", { class: "cj-link", type: "button" }, /*tr*/`Ver las ${restan} restantes`);
      mas.addEventListener("click", () => { caja.append(...todas.slice(VISTAS).map((t, k) => fila(t, k + VISTAS))); mas.remove(); });
      return [caja, mas];
    }

    function unaTarea(ctx, J, c, rs) {
      const ver = ctx.h("button", { class: "cj-link", type: "button" }, "Ver la tarea");
      ver.addEventListener("click", () => abrir(c.dato.id));
      return [...rs.map((r) => boton(ctx, J, c, r, r.primaria ? "cj-r pri" : "cj-r")), ver];
    }

    api.tipo({
      id: "espera", nombre: "Te espera", sello: "#0f8a8a", detalle: "Tareas que solo avanzan si haces algo", respuestas: ["Hecho", "Que lo haga Claude"],
      fuentes: [{ clave: "esperan", fuente: "espera" }],
      carta: (it) => (Array.isArray(it.tareas)
        ? { titulo: /*tr*/`${it.tareas.length} cosas más te esperan en ${it.proyecto}`, texto: "Toca una para hacerla o dársela a Claude.", detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null }
        : { titulo: it.title, texto: it.texto || "", detalle: it.detalle ? [it.detalle] : [], medios: [], pasos: [], cifras: it.bloquea ? [{ k: "Desbloquea", v: String(it.bloquea) }] : [], sesion: null, tarea: it.id }),
      respuestasDe: (c) => (juntas(c) ? [] : [{ id: "hecho", label: "Hecho", primaria: true }, ...(c.dato.claude && window.SBN.tareasDeClaude() ? [{ id: "claude", label: "Que lo haga Claude" }] : [])]),
      ui: {
        sinComentar: true,
        detalleTrasBoton: true,
        etiquetas: { descartar: "No ahora" },
        dom: (ctx, J, c, st, v, rs) => (juntas(c) ? lista(ctx, c) : unaTarea(ctx, J, c, rs)),
        accion: (ctx, J, c, r) => (r.id === "claude" ? aClaude(ctx, c) : hecha(ctx, c)),
        descartar: (ctx, J, c) => ahoraNo(ctx, c),
      },
    });
  });
})();
