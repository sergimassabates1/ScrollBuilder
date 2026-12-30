// El aviso de límite de uso: qué dice y cuándo. Puro (sin DOM ni red); lo pintan `app.js` (la caja
// del chat) y `mazo_web/al-renovar.js` (la carta del Feed). Brief: docs/diseno/aviso-limite-concepto.md.
"use strict";

(() => {
  const DIA = 86400e3;
  const hora = (d) => d.toLocaleTimeString("es-ES", { hour: "numeric", minute: "2-digit" });
  const medianoche = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const dias = (d, ahora) => Math.round((medianoche(d) - medianoche(ahora)) / DIA);

  // «hoy a las 15:45», «mañana a las 9:00», «el lunes 4 de enero a las 9:00».
  function cuando(iso, ahora = new Date()) {
    const d = new Date(iso), n = dias(d, ahora);
    if (n === 0) return /*tr*/`hoy a las ${hora(d)}`;
    if (n === 1) return /*tr*/`mañana a las ${hora(d)}`;
    const dia = d.toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" }).replace(",", "");
    return /*tr*/`el ${dia} a las ${hora(d)}`;
  }

  // El del botón: «15:45», «mañana 9:00», «lun 9:00»; a más de 6 días, «4 ene, 9:00».
  function corto(iso, ahora = new Date()) {
    const d = new Date(iso), n = dias(d, ahora);
    if (n === 0) return hora(d);
    if (n === 1) return /*tr*/`mañana ${hora(d)}`;
    if (n <= 6) return `${d.toLocaleDateString("es-ES", { weekday: "short" }).replace(".", "")} ${hora(d)}`;
    return `${d.toLocaleDateString("es-ES", { day: "numeric", month: "short" }).replace(".", "")}, ${hora(d)}`;
  }

  const MODELOS = { seven_day_opus: ["Opus", "sonnet", "Sonnet"], seven_day_sonnet: ["Sonnet", "opus", "Opus"] };

  // Lo que enseña la caja de la última respuesta con límite. `al`: el envío programado de la conversación.
  // `botones`: `enviar` (programar o mandar ya), `anular`, `otro` (otro modelo) y `reintentar`.
  function caja(lim, al, ahora = new Date()) {
    const otro = MODELOS[lim.tipo];
    const cambiar = otro ? [{ id: "otro", texto: /*tr*/`Responder ahora con ${otro[2]}`, modelo: otro[1] }] : [];
    if (al && al.hasta) {
      const pasada = Date.parse(al.hasta) <= ahora.getTime();
      return {
        estado: "programado",
        titulo: pasada ? /*tr*/"Enviando…" : /*tr*/`Se enviará ${cuando(al.hasta, ahora)}`,
        frase: /*tr*/"Sale solo: puedes cerrar la app. Si apagas el ordenador, saldrá al encenderlo.",
        botones: pasada ? [] : [{ id: "anular", texto: /*tr*/"Anular envío" }, ...cambiar],
      };
    }
    if (lim.gasto) {
      return { estado: "gasto", titulo: /*tr*/"Has llegado a tu límite de gasto", frase: /*tr*/"Esperar no lo arregla. El límite se cambia en tu cuenta de Claude.", botones: [] };
    }
    if (!lim.hasta) {
      return { estado: "sinhora", titulo: /*tr*/"Has llegado al límite de uso", frase: /*tr*/"Claude no ha dicho a qué hora se renueva.", botones: [{ id: "reintentar", texto: /*tr*/"Reintentar", pri: true }, ...cambiar] };
    }
    const vencida = Date.parse(lim.hasta) <= ahora.getTime();
    const titulo = otro ? /*tr*/`Se acabó ${otro[0]} por esta semana`
      : lim.tipo === "seven_day" ? /*tr*/"Se acabó tu uso de Claude de esta semana"
        : /*tr*/"Se acabó tu uso de Claude por ahora";
    // Una conversación que no es de la persona: se dice cuándo, sin botón.
    if (!lim.sePuedeEsperar) {
      return { estado: "sinboton", titulo, frase: vencida ? /*tr*/"Ya se ha renovado." : /*tr*/`Se renueva ${cuando(lim.hasta, ahora)}.`, botones: [] };
    }
    if (vencida) {
      return { estado: "pasada", titulo: /*tr*/"Tu uso de Claude ya se ha renovado", frase: /*tr*/"Tu mensaje no se ha perdido.", botones: [{ id: "enviar", texto: /*tr*/"Enviar ahora", pri: true }] };
    }
    return {
      estado: otro ? /*id*/"modelo" : /*id*/"hora", titulo,
      frase: /*tr*/`Se renueva ${cuando(lim.hasta, ahora)}. Tu mensaje no se ha perdido.`,
      botones: [{ id: "enviar", texto: /*tr*/`Enviar cuando se renueve (${corto(lim.hasta, ahora)})`, pri: true }, ...cambiar],
    };
  }

  const API = { cuando, corto, caja };
  (typeof window === "undefined" ? globalThis : window).SBLIM = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})();
