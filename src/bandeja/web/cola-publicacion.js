"use strict";
// La cola de publicación, como un bloque más de «Ajustes, Por proyecto». Sin estilo propio: las
// piezas de ajustes-proyecto.js (bloque, escala, filas). textContent siempre (CSP).
(function () {
  const { api, h } = window.SBN;
  const SBPP = window.SBPP;
  if (!SBPP) return;
  const C = {}; // proyecto → { datos, error, ocupado, orden }
  const SINO = [{ id: "si", texto: "Sí" }, { id: "no", texto: "No" }];

  // Repinta solo este bloque: los datos llegan tarde y rehacer la sección quitaría de debajo lo que
  // se está pulsando o escribiendo en los demás.
  function repintar(ctx, id) {
    const viejo = document.querySelector('.pp [data-bloque="cola"]');
    if (!viejo || !ctx.det || ctx.det.id !== id) return;
    const nuevo = pintar(ctx);
    if (nuevo) viejo.replaceWith(nuevo); else viejo.remove();
  }

  async function hacer(ctx, id, ruta, opciones) {
    const x = C[id];
    x.ocupado = true; x.error = ""; if (opciones) repintar(ctx, id);
    try { x.datos = await api(ruta, opciones); if (opciones) delete x.orden; }
    catch (e) {
      if (!opciones && e && e.status === 404) x.fuera = true; // sin carpeta no hay qué publicar
      else x.error = (e && e.body && e.body.detalle) || "No se pudo guardar.";
    }
    x.ocupado = false; repintar(ctx, id);
  }

  function pintar(ctx) {
    const id = ctx.det.id;
    const ruta = `/api/cola/${encodeURIComponent(id)}`;
    if (!C[id]) { C[id] = {}; hacer(ctx, id, ruta); }
    const x = C[id], d = x.datos;
    if (x.fuera) return null;
    const titulo = "Publicar lo aprobado";
    const nota = "Prueba cada cambio en este equipo y lo publica solo. Si algo falla, lo aparta y te avisa en el Feed.";
    if (!d) return ctx.bloque("cola", titulo, nota, h("p", { class: "pp-nota", role: "status" }, x.error || "Cargando…"), { sinGuardar: true });
    const poner = (cuerpo) => hacer(ctx, id, ruta, { metodo: "PUT", cuerpo });
    const fila = (nombre, ayuda, valor, alElegir) => h("div", { class: "pp-gfila" },
      h("div", { class: "aj-nom" }, h("b", {}, nombre), h("span", { class: "aj-ayuda" }, ayuda)),
      ctx.escala(nombre, SINO, valor ? "si" : "no", (v) => { if ((v === "si") !== valor) alElegir(v === "si"); }, x.ocupado));
    const encendida = fila("Encendida", "Apagada, cada conversación publica por su cuenta, como hasta ahora.", d.encendida, (v) => poner({ encendida: v }));
    const error = x.error ? h("p", { class: "aj-error", role: "alert" }, x.error) : null;
    if (!d.encendida) return ctx.bloque("cola", titulo, nota, h("div", { class: "pp-filas" }, encendida, error), { sinGuardar: true });
    const orden = h("input", { class: "pp-input", type: "text", spellcheck: "false", autocomplete: "off", maxlength: "1000",
      "aria-label": "Orden de las pruebas", placeholder: "Vacío = lo de siempre", value: x.orden !== undefined ? x.orden : d.pruebas,
      oninput: (e) => { x.orden = e.target.value; },
      onchange: (e) => poner({ pruebas: e.target.value.trim() }) });
    const parados = d.cambios.some((c) => c.estado === /*id*/"parado");
    return ctx.bloque("cola", titulo, nota, h("div", { class: "pp-filas" },
      encendida,
      fila("Pide revisión", "Antes de publicar un cambio, otra conversación lo revisa.", d.revision, (v) => poner({ revision: v })),
      fila("Avisos", "Si algo no se publica o tarda demasiado, sale un recordatorio en tu Feed.", d.avisos !== false, (v) => poner({ avisos: v })),
      h("div", { class: "pp-gfila pp-ancha" },
        h("div", { class: "aj-nom" }, h("b", {}, "Pruebas"),
          h("span", { class: "aj-ayuda" }, "Qué se ejecuta para comprobar cada cambio antes de publicarlo.")),
        orden),
      error,
      d.aviso ? h("p", { class: "aj-error", role: "status" }, d.aviso) : null,
      ...d.cambios.slice(0, 5).map((c) => h("p", { class: "pp-nota" },
        `${c.titulo} · ${c.estado === /*id*/"esperando" && d.revision && !c.revisado ? "sin revisar" : c.estado}${c.motivo ? ` · ${c.motivo}` : ""}`)),
      parados || d.aviso ? h("div", { class: "pp-botones" }, h("button", { class: "btn sm", type: "button", disabled: x.ocupado ? "" : null,
        onclick: () => hacer(ctx, id, `${ruta}/reintentar`, { metodo: "POST" }) }, "Volver a probar")) : null,
      h("p", { class: "pp-nota" }, "La revisión ayuda a no colar fallos, pero no es un candado: Claude usa tu mismo usuario en este equipo.")), { sinGuardar: true });
  }

  SBPP.bloque({ id: "cola", orden: 50, guarda: false, pintar });
})();
