"use strict";
// Un solo reloj para lo que la bandeja repite mientras está abierta (sondear cambios, mirar si hay versión nueva, repintar
// «En directo»…). Con la pestaña oculta se para todo lo que solo sirve a la vista (el móvil con la pantalla apagada no
// despierta la CPU ni la radio cada pocos segundos) y, al volver, cada tarea corre al momento y sigue su ritmo. Una tarea
// `oculta` hace lo contrario: solo corre con la pestaña oculta (mirar la bandeja para los avisos). Lo que no toca el DOM
// vive aquí; app.js lo expone como `SBN.cada` y tests/js/reloj.test.js lo prueba con un reloj falso.
(function (root) {
  // `ahora()`: ms actuales; `fijar(fn, ms)` / `quitar(id)`: setTimeout y clearTimeout; `oculta()`: ¿la pestaña está oculta?
  function crear({ ahora = Date.now, fijar = (fn, ms) => setTimeout(fn, ms), quitar = (id) => clearTimeout(id), oculta = () => false } = {}) {
    const tareas = new Map(); // nombre -> {ms, fn, soloOculta, ultimo}
    let timer = null;
    const activa = (t) => t.soloOculta === oculta(); // lo de la vista corre con la pestaña a la vista; lo de fondo, con ella oculta
    function programar() {
      if (timer !== null) { quitar(timer); timer = null; }
      let proxima = Infinity;
      for (const t of tareas.values()) if (activa(t)) proxima = Math.min(proxima, t.ultimo + t.ms);
      if (proxima === Infinity) return;
      timer = fijar(tick, Math.max(0, proxima - ahora()));
    }
    function correr(t) {
      t.ultimo = ahora();
      try { const r = t.fn(); if (r && typeof r.catch === "function") r.catch((e) => console.error("reloj:", e)); }
      catch (e) { console.error("reloj:", e); }
    }
    function tick() {
      timer = null;
      const n = ahora();
      for (const t of [...tareas.values()]) if (activa(t) && t.ultimo + t.ms <= n) correr(t);
      programar();
    }
    return {
      // Registra (o sustituye) una tarea. No corre al registrarla: la primera vez toca a los `ms`.
      cada(nombre, ms, fn, { oculta: soloOculta = false } = {}) {
        tareas.set(nombre, { ms, fn, soloOculta: !!soloOculta, ultimo: ahora() });
        programar();
      },
      quitar(nombre) { tareas.delete(nombre); programar(); },
      // La pestaña se ocultó o volvió a verse. Al volver, lo de la vista corre ya (refresco inmediato).
      visibilidad() {
        if (!oculta()) {
          for (const t of [...tareas.values()]) if (activa(t)) correr(t);
        } else {
          for (const t of tareas.values()) if (activa(t)) t.ultimo = ahora();
        }
        programar();
      },
      pendiente: () => timer !== null,
    };
  }
  const API = { crear };
  root.SBN_RELOJ = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
