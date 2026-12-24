"use strict";
// Encargar desde la llamada, con resultado: la lógica sin DOM de lo que la web manda al núcleo
// cuando la voz encarga algo. Los segundos de llamada hablando del encargo (desde que la persona empieza a
// hablar de él hasta que la voz lo encarga) viajan con el encargo y el núcleo los suma a los minutos
// «antes» (brief) de esa entrega; los de una corrección posterior, a «después».
// llamada-live.js la usa desde `window.SBLLLIVE_ENCARGO`; tests/js/llamada-live-encargo.test.js, con `require`.
(function (root) {
  const TOPE_S = 900; // el mismo tope por tramo que el núcleo (`TOPE_VOZ_S`)

  /** Segundos desde el primer turno de la persona posterior a `desdeN` (el último turno ya encargado) hasta `ahoraMs`. */
  function segundosDeBrief(transcripcion, desdeN, ahoraMs, quien) {
    const turnos = Array.isArray(transcripcion) ? transcripcion : [];
    const primero = turnos.find((t) => t && t.quien === quien && Number(t.n) > (desdeN || 0));
    if (!primero) return 0;
    const inicio = Date.parse(primero.at);
    if (Number.isNaN(inicio)) return 0;
    return Math.max(0, Math.min(TOPE_S, Math.round((ahoraMs - inicio) / 1000)));
  }

  /** El cuerpo de `POST /api/llamada/live/encargo`. */
  function cuerpoEncargo({ llamada, proyecto, encargo, texto, persona, segundos }) {
    return {
      llamada: llamada || undefined,
      proyecto,
      encargo,
      texto,
      persona: persona || undefined,
      brief_s: segundos || 0,
    };
  }

  /**
   * Manda un encargo al núcleo. Un encargo nuevo SIEMPRE es una tarea con su propia conversación
   * (`POST /api/llamada/live/encargo`), llames desde donde llames: la conversación desde la que se llama solo conversa.
   * Única excepción: `enEstaConversacion` (la persona corrige o amplía una entrega) y la conversación es la de un encargo
   * (el núcleo contesta con su `tarea` al apuntar los segundos): entonces el texto se escribe en ella y los segundos
   * van a «después». Devuelve `{ aqui, tarea, sesion, r }`.
   */
  async function enviarEncargo({ api, sesion, llamada, proyecto, encargo, texto, persona, segundos, enEstaConversacion }) {
    if (enEstaConversacion && sesion) {
      const t = await api("/api/llamada/live/voz-tiempo", { metodo: "POST", cuerpo: { llamada: llamada || undefined, sesion, segundos } });
      if (t && t.tarea) {
        await api(`/api/sesiones/${encodeURIComponent(sesion)}/mensajes`, { metodo: "POST", cuerpo: { texto } });
        return { aqui: true, tarea: String(t.tarea), sesion, r: null };
      }
      // La conversación no es la de un encargo: no hay entrega que corregir, así que es una tarea nueva.
    }
    const r = await api("/api/llamada/live/encargo", { metodo: "POST", cuerpo: cuerpoEncargo({ llamada, proyecto, encargo, texto, persona, segundos }) });
    return { aqui: false, tarea: r && r.tarea ? String(r.tarea) : "", sesion: r && r.session && r.session.id ? String(r.session.id) : "", r };
  }

  const API = { TOPE_S, segundosDeBrief, cuerpoEncargo, enviarEncargo };
  root.SBLLLIVE_ENCARGO = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
