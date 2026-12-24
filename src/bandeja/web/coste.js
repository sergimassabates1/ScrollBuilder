"use strict";
// El aviso de coste del chat, sin DOM: cuándo toca y qué se ha ocultado. Los pesos por modelo llegan del servidor
// (bandeja/pesos.py). app.js la usa desde `window.SBCOSTE`; la prueba es tests/js/coste.test.js.
(function (root) {
  const CHAT_LARGO = 150000; // tokens de contexto: fijo, no depende de la ventana del modelo

  // Solo Opus y Fable de Claude: los de otro proveedor llevan «proveedor/» delante.
  function caro(modelo) {
    const m = String(modelo || "").toLowerCase();
    const x = m.includes("/") ? null : /opus|fable/.exec(m);
    return x ? x[0] : null;
  }

  // `memoria` es lo ocultado con la ✕ ({modelo: {conversación: cuál}, largo: {conversación: 1}}). Devuelve lo que
  // toca enseñar y, de paso, olvida lo que ya cambió: otro modelo, o el contexto otra vez por debajo del umbral.
  // Un dato que aún no ha llegado (sin modelo o sin tokens) no borra nada.
  function ver(modelo, tokens, pesos, memoria, conv) {
    const t = +tokens || 0;
    let clave = caro(modelo);
    if (clave && !(pesos && pesos[clave])) clave = null; // sin peso no se inventa una cifra
    let largo = t > CHAT_LARGO;
    if (modelo && memoria.modelo[conv] && memoria.modelo[conv] !== clave) delete memoria.modelo[conv];
    if (t && !largo) delete memoria.largo[conv];
    if (memoria.modelo[conv]) clave = null;
    if (memoria.largo[conv]) largo = false;
    return { modelo: clave, peso: clave ? pesos[clave] : null, largo, k: Math.round(t / 1000) };
  }

  function ocultar(memoria, conv, visto) {
    if (visto.modelo) memoria.modelo[conv] = visto.modelo;
    if (visto.largo) memoria.largo[conv] = 1;
  }

  // La conversación nueva ya tiene id: lo que se ocultó antes de enviar sigue oculto.
  function trasladar(de, a, conv, id) {
    if (de.modelo[conv]) a.modelo[id] = de.modelo[conv];
    if (de.largo[conv]) a.largo[id] = 1;
  }

  const vacia = () => ({ modelo: {}, largo: {} });
  const API = { CHAT_LARGO, caro, ver, ocultar, trasladar, vacia };
  root.SBCOSTE = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
