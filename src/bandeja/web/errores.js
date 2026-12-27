"use strict";
// Los errores de la web que nadie cuenta. De cada uno salen solo dos palabras: `donde` (la pantalla propia,
// `web:<pantalla>`, o «extension») y `tipo` (la clase del error). El mensaje, la pila, la línea y la URL se miran aquí
// para clasificar y no salen de esta función. Solo se manda con la telemetría activada y el aviso actual aceptado
// (lo dice telemetria.js); el servidor lo vuelve a comprobar. Lo que falle antes de saber la decisión no se cuenta.
// Los iframes de los plugins tienen su propia ventana: sus errores no llegan aquí.
(function () {
  const PANTALLAS = ["bandeja", "chat", "ajustes", "silla", "directo", "empresa", "empresas", "roles", "todas", "cartas", "plugins", "reportes", "objetivos", "reunion", "integraciones", "demo", "circulo", "terminal"];
  // Las carpetas de `/ext/<nombre>/` que vienen con Scroll Builder; cualquier otra es de quien la escribió.
  const PROPIAS = ["circulo", "demos", "imagen", "integraciones", "llamada", "mazo", "objetivos", "plugins", "reportes", "reunion", "terminal"];
  const TIPOS = ["TypeError", "ReferenceError", "SyntaxError", "RangeError", "URIError", "EvalError"];
  const TOPE = 20; // por página abierta: un bucle de errores no llena nada (el servidor tiene además el suyo)
  let enviar = null, n = 0; // sin `enviar` (sin el sí al aviso actual) no se mira ni se guarda nada

  function ajeno(url) {
    let u;
    try { u = new URL(url, location.href); } catch (_) { return true; }
    if (u.origin !== location.origin) return true; // otra web o una extensión del navegador
    const m = u.pathname.match(/^\/ext\/([^/]+)\//);
    return !!m && !PROPIAS.includes(m[1]);
  }
  function pantalla() {
    const v = window.SBT && window.SBT.vista ? String(window.SBT.vista()) : "";
    if (PANTALLAS.includes(v)) return "web:" + v;
    return v ? "extension" : /*id*/"otro"; // una vista que no es nuestra (un plugin o una extensión)
  }
  // Sin red, un 4xx/5xx de la API (lo cuenta el servidor) o algo cancelado: no es un fallo de la web.
  function esperado(r, mensaje) {
    if (r && (typeof r.status === "number" || ["AbortError", "NotAllowedError", "NetworkError"].includes(r.name))) return true;
    return /ResizeObserver loop|Failed to fetch|Load failed|NetworkError/i.test(mensaje);
  }
  function anotar(error, mensaje, url, rechazo) {
    if (!enviar) return;
    if (esperado(error, mensaje)) return;
    if (n >= TOPE) return;
    n++;
    const esError = error instanceof Error;
    const pila = esError && typeof error.stack === "string" ? error.stack.match(/(?:[a-z-]+):\/\/[^\s)]+/gi) : null;
    const de = url || (pila && pila[0].replace(/(:\d+)+$/, ""));
    const donde = (de && ajeno(de)) || (!rechazo && !url) ? "extension" : pantalla();
    let tipo = /*id*/"otro";
    if (esError && TIPOS.includes(error.name)) tipo = error.name;
    else if (rechazo && !esError) tipo = "PromesaRechazada";
    enviar({ donde, tipo });
  }
  window.addEventListener("error", (e) => {
    try { anotar(e.error, String(e.message || ""), e.filename || "", false); } catch (_) { /* contar nunca rompe */ }
  });
  window.addEventListener("unhandledrejection", (e) => {
    try { anotar(e.reason, String((e.reason && e.reason.message) || e.reason || ""), "", true); } catch (_) { /* nada */ }
  });
  // telemetria.js, al saber lo que decidió la persona: con `null`, no se cuenta.
  window.SBERR = { activar(fn) { enviar = fn; }, activo: () => !!enviar };
})();
