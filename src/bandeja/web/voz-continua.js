"use strict";
// La conexión continua del texto en vivo (protocolo en bandeja/src/bandeja/voz_ws.py). El navegador
// empuja cada trozo del MediaRecorder según sale, sin esperar a que vuelva la pasada anterior, y el núcleo
// devuelve el texto por la misma conexión. Aquí solo el transporte: qué se hace con cada respuesta (dónde se
// escribe, qué se fija) sigue en app.js y dictado-puro.js. Si la conexión no se abre o se cae, quien la usa lo sabe
// por `alFallo` y vuelve al HTTP de siempre (`/api/voz/parcial`), subiendo otra vez la grabación entera.
(function (root) {
  const ABRIR_MS = 4000; // una conexión que no se abre en 4 s se da por mala
  const MALA_MS = 5 * 60 * 1000; // y no se vuelve a intentar hasta pasados 5 min

  const estado = { hasta: 0 }; // `hasta`: hasta cuándo no se intenta (la última conexión falló al abrirse)

  function posible() {
    return typeof WebSocket !== "undefined" && Date.now() >= estado.hasta;
  }

  function url(loc) {
    return `${loc.protocol === "https:" ? "wss:" : "ws:"}//${loc.host}/api/voz/ws`;
  }

  // Abre la conexión de la grabación `id`. `alResultado(msg, ahora)`: una respuesta del núcleo (`ahora`:
  // performance.now() al recibirla). `alFallo(motivo)`: la conexión no sirve (una sola vez). Los trozos que se
  // mandan antes de que abra se guardan y salen al abrirse; `enviar` apunta la hora de cada uno (`envios[k]`).
  function abrir({ csrf, id, formato = "webm", alResultado, alFallo, loc = root.location, crear = (u) => new WebSocket(u) }) {
    const c = { envios: [], enviados: 0, abierta: false, cerrada: false, fallo: null, _cola: [], _esperaFin: null };
    let ws, tAbrir = 0;
    const fallar = (motivo) => {
      if (c.fallo) return;
      c.fallo = motivo;
      c.cerrada = true;
      if (!c.huboRespuesta) estado.hasta = Date.now() + MALA_MS;
      clearTimeout(tAbrir);
      if (c._esperaFin) c._esperaFin.reject(new Error(motivo));
      try { ws.close(); } catch (_) { /* ya cerrada */ }
      alFallo(motivo);
    };
    try { ws = crear(url(loc)); } catch (e) { setTimeout(() => fallar("no se pudo abrir"), 0); return c; }
    ws.binaryType = "arraybuffer";
    tAbrir = setTimeout(() => fallar("no abre"), ABRIR_MS);
    ws.onopen = () => {
      clearTimeout(tAbrir);
      ws.send(JSON.stringify({ t: "hola", csrf, id, formato }));
      c.abierta = true;
      for (const b of c._cola.splice(0)) ws.send(b);
      for (const m of c._colaTexto || []) ws.send(m);
      c._colaTexto = [];
    };
    ws.onmessage = (ev) => {
      let m;
      try { m = JSON.parse(ev.data); } catch (_) { return; }
      const ahora = performance.now();
      if (m.t === "res") {
        c.huboRespuesta = true;
        // La respuesta final se da por entregada cuando `alResultado` (que puede esperar al IME) acaba.
        const e = m.final ? c._esperaFin : null;
        if (e) c._esperaFin = null;
        Promise.resolve(alResultado(m, ahora)).then(() => { if (e) e.resolve(m); }, (err) => { if (e) e.reject(err); });
      } else if (m.t === "error") fallar(`el núcleo dice ${m.status}: ${m.error}`);
    };
    ws.onerror = () => fallar("error de conexión");
    ws.onclose = (ev) => { if (!c.cerrada || !c.fallo) fallar(`cerrada (${ev && ev.code})`); };

    c.enviar = (blob) => {
      c.envios[c.enviados++] = performance.now();
      if (c.cerrada) return;
      if (c.abierta) ws.send(blob); else c._cola.push(blob);
    };
    c.texto = (obj) => {
      if (c.cerrada) return;
      const m = JSON.stringify(obj);
      if (c.abierta) ws.send(m); else (c._colaTexto = c._colaTexto || []).push(m);
    };
    // Pide la pasada final (tras haber enviado todos los trozos) y espera su respuesta; rechaza si la conexión cae
    // o pasa `limiteMs`.
    c.finalizar = (limiteMs) => new Promise((resolve, reject) => {
      if (c.cerrada) { reject(new Error(c.fallo || "cerrada")); return; }
      const t = setTimeout(() => { c._esperaFin = null; reject(new Error("la pasada final tardó demasiado")); }, limiteMs);
      c._esperaFin = { resolve: (m) => { clearTimeout(t); resolve(m); }, reject: (e) => { clearTimeout(t); reject(e); } };
      c.texto({ t: "fin" });
    });
    c.cerrar = () => {
      if (c.cerrada && c.fallo) return;
      c.cerrada = true;
      c.fallo = c.fallo || "cerrada por la web";
      clearTimeout(tAbrir);
      try { ws.close(); } catch (_) { /* ya cerrada */ }
    };
    return c;
  }

  const API = { abrir, posible, url, ABRIR_MS, MALA_MS, _estado: estado };
  root.SBN_VOZ_CONTINUA = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
