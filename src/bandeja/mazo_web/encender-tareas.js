// La carta de lo que pediste y no ha empezado porque las tareas automáticas están apagadas (`ofrecer_automaticas.py`). Lo
// carga `cartas.js`; sus datos son `encender_tareas` de `/api/bandeja`.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const contestar = (ctx, c, empezar, texto) => ({
      texto,
      commit: (s) => ctx.apiSeguro("/api/automaticas/ofrecer", { metodo: "POST", cuerpo: { ids: c.dato.tareas, empezar }, etiqueta: "Respuesta", seguir: s }),
    });
    const ahoraNo = (ctx, c) => contestar(ctx, c, false, "No se encienden");

    api.tipo({
      id: "encender", nombre: "Sin empezar", sello: "#0f8b8d", detalle: "Lo que pediste y no ha empezado", respuestas: ["Encender y empezar", "Ahora no"],
      fuentes: [{ clave: "encender_tareas", fuente: "encender" }],
      carta: (it) => {
        const n = (it.tareas || []).length;
        const donde = (it.proyectos || []).join(", ");
        return {
          titulo: n === 1 ? /*tr*/`«${it.titulos[0]}» no ha empezado` : /*tr*/`${n} tareas que pediste no han empezado`,
          texto: /*tr*/`Las automáticas de ${donde} están apagadas. Encenderlas gasta tu suscripción.`,
          detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: n === 1 ? it.tareas[0] : null,
        };
      },
      respuestasDe: () => [{ id: "encender", label: "Encender y empezar", primaria: true }, { id: "no", label: "Ahora no" }],
      ui: {
        sinComentar: true,
        sinAcciones: true,
        izquierda: "Ahora no.",
        accion: (ctx, J, c, r) => (r.id === "no" ? ahoraNo(ctx, c) : contestar(ctx, c, true, "Encendidas: empieza en unos segundos")),
        descartar: (ctx, J, c) => ahoraNo(ctx, c),
        masTarde: () => true,
      },
    });
  });
})();
