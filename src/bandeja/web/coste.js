"use strict";
// Qué modelos gastan más cuota, sin DOM: el selector del chat les pone su «≈N×» (los pesos llegan del servidor,
// src/bandeja/pesos.py). app.js lo usa desde `window.SBCOSTE`; la prueba es tests/js/coste.test.js.
(function (root) {
  // Solo Opus y Fable de Claude: los de otro proveedor llevan «proveedor/» delante.
  function caro(modelo) {
    const m = String(modelo || "").toLowerCase();
    const x = m.includes("/") ? null : /opus|fable/.exec(m);
    return x ? x[0] : null;
  }

  const API = { caro };
  root.SBCOSTE = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
