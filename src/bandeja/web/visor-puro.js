"use strict";
// Las cuentas del zoom y de los gestos del visor, sin DOM. Las comparten el visor de visuales (visuales.js) y el
// Mazo (mazo-puro.js). tests/js/visor.test.js las ejercita con `node --test`.
(function (root) {
  const ZOOM_MIN = 1, ZOOM_MAX = 6, ZOOM_DOBLE = 2.5;
  // El estado es `{ z, x, y }`: escala y desplazamiento (px) de la imagen dentro de un visor `vw`×`vh`
  // cuya imagen cabe entera a z=1 con tamaño `iw`×`ih`. El desplazamiento nunca deja ver fuera de ella.
  function limitar(e, vw, vh, iw, ih) {
    const z = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, e.z));
    const mx = Math.max(0, (iw * z - vw) / 2), my = Math.max(0, (ih * z - vh) / 2);
    return { z, x: Math.max(-mx, Math.min(mx, e.x)), y: Math.max(-my, Math.min(my, e.y)) };
  }
  // Acerca/aleja con el punto (cx, cy) —respecto al centro del visor— quieto bajo el dedo.
  function zoomEn(e, factor, cx, cy, vw, vh, iw, ih) {
    const z = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, e.z * factor));
    const k = z / e.z;
    return limitar({ z, x: cx - (cx - e.x) * k, y: cy - (cy - e.y) * k }, vw, vh, iw, ih);
  }
  // Vuelve al tamaño de la pantalla sin perder el sitio: en una imagen, centrada; en un PDF, la página que se leía.
  function alAjuste(e, cx, cy, vw, vh, iw, ih) {
    const r = limitar({ z: 1, x: cx - (cx - e.x) / e.z, y: cy - (cy - e.y) / e.z }, vw, vh, iw, ih);
    return { z: 1, x: r.x + 0, y: r.y + 0 }; // `+ 0`: nunca -0
  }
  // Doble toque: del tamaño de la pantalla a ×2,5 sobre el punto, y de vuelta.
  function dobleToque(e, cx, cy, vw, vh, iw, ih) {
    return e.z > 1.05 ? alAjuste(e, cx, cy, vw, vh, iw, ih) : zoomEn(e, ZOOM_DOBLE, cx, cy, vw, vh, iw, ih);
  }

  // Un PDF es una columna de páginas más alta que la pantalla (`ih` > `vh`): el dedo la recorre. Arrastrar en vertical
  // solo cierra si ya se estaba en ese extremo al empezar y se tira hacia fuera (al final, hacia arriba).
  function enExtremo(e, dy, vh, ih) {
    const my = Math.max(0, (ih * e.z - vh) / 2);
    return dy < 0 ? e.y <= -my + 1 : e.y >= my - 1;
  }
  // La página que se está leyendo: la que cruza el centro del visor. `tops`: dónde empieza cada una (px, sin zoom).
  function paginaEn(e, ih, tops) {
    const y = ih / 2 - e.y / e.z;
    let n = 0;
    while (n + 1 < tops.length && tops[n + 1] <= y) n++;
    return n;
  }

  // Qué hace soltar un arrastre de un dedo sin zoom. `eje`: "x" (pasar de visual) o "y" (cerrar); `d`: px arrastrados;
  // `v`: velocidad en px/ms en ese eje. Vale con recorrido suficiente o con un golpe rápido en la misma dirección.
  const PASAR_PX = 60, CERRAR_PX = 100, GOLPE = 0.45;
  function alSoltar(eje, d, v) {
    const largo = eje === "x" ? PASAR_PX : CERRAR_PX;
    const golpe = Math.abs(v) > GOLPE && Math.sign(v) === Math.sign(d) && Math.abs(d) > 20;
    if (!golpe && Math.abs(d) <= largo) return null;
    if (eje === "y") return "cerrar";
    return d < 0 ? "siguiente" : "anterior";
  }
  // Al arrastrar para cerrar, la imagen encoge un poco y el fondo se va apagando: se ve lo que hay debajo.
  const escalaAlCerrar = (dy) => 1 - Math.min(Math.abs(dy) / 1400, 0.3);
  const fondoAlCerrar = (dy) => Math.max(0, 1 - Math.abs(dy) / 360);

  const API = { ZOOM_MIN, ZOOM_MAX, ZOOM_DOBLE, limitar, zoomEn, alAjuste, dobleToque, enExtremo, paginaEn, alSoltar, escalaAlCerrar, fondoAlCerrar };
  root.SBZ = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
