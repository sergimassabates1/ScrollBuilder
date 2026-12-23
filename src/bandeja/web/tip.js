"use strict";
// Tooltips de la bandeja: la información de una celda, un punto o un chip aparece solo
// mientras el cursor está encima y desaparece al salir; nunca se queda fija ocupando sitio.
// Cualquier elemento con `data-tip="texto"` lo tiene. Con ratón: al pasar el cursor o al enfocar con
// el teclado; se oculta al salir, al desenfocar, al hacer scroll y con Escape. En pantallas sin hover
// (`(hover: none)`), un toque lo muestra y tocar fuera lo oculta. El texto va con textContent, nunca
// como HTML. La posición (`posicion`) es pura y no deja el globo fuera de la pantalla.
(function (root) {
  const MARGEN = 8; // px hasta el borde de la pantalla
  const SEPARACION = 14; // px entre el cursor y el globo

  // Dónde poner un globo de `w` × `h` junto al punto `(x, y)` en una ventana de `vw` × `vh`: abajo a
  // la derecha del cursor; si no cabe, a la izquierda o arriba; y, como último recurso, pegado al borde.
  function posicion(x, y, w, h, vw, vh) {
    let left = x + SEPARACION;
    if (left + w > vw - MARGEN) left = x - SEPARACION - w;
    let top = y + SEPARACION;
    if (top + h > vh - MARGEN) top = y - SEPARACION - h;
    return {
      left: Math.round(Math.max(MARGEN, Math.min(left, vw - MARGEN - w))),
      top: Math.round(Math.max(MARGEN, Math.min(top, vh - MARGEN - h))),
    };
  }

  const API = { posicion };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof document === "undefined") return;

  const ID = "sb-tip";
  const TACTIL = () => !!(root.matchMedia && root.matchMedia("(hover: none)").matches);
  let globo = null; // el nodo (uno solo, `role="tooltip"`)
  let objetivo = null; // el elemento que lo tiene ahora
  let punto = null; // último punto del cursor, para seguirlo
  let toque = -1e9; // cuándo fue el último toque: tras él, Chromium simula un ratón quieto
  const simulado = (ev) => ev.pointerType === "touch" || performance.now() - toque < 700;

  function nodo() {
    if (globo && globo.isConnected) return globo;
    globo = document.createElement("div");
    globo.id = ID;
    globo.className = "sb-tip";
    globo.setAttribute("role", "tooltip");
    globo.hidden = true;
    document.body.append(globo);
    return globo;
  }

  function colocar() {
    if (!objetivo || !globo || globo.hidden) return;
    let p = punto;
    if (!p) {
      const r = objetivo.getBoundingClientRect();
      p = { x: r.left + r.width / 2, y: r.bottom };
    }
    const w = globo.offsetWidth, h = globo.offsetHeight;
    const pos = posicion(p.x, p.y, w, h, root.innerWidth, root.innerHeight);
    globo.style.left = `${pos.left}px`;
    globo.style.top = `${pos.top}px`;
  }

  function ver(el, ev) {
    const texto = el.getAttribute("data-tip");
    if (!texto) return;
    if (objetivo && objetivo !== el) objetivo.removeAttribute("aria-describedby");
    objetivo = el;
    punto = ev && typeof ev.clientX === "number" && (ev.clientX || ev.clientY) ? { x: ev.clientX, y: ev.clientY } : null;
    const g = nodo();
    g.textContent = texto;
    g.hidden = false;
    el.setAttribute("aria-describedby", ID);
    colocar();
  }

  function ocultar() {
    if (objetivo) objetivo.removeAttribute("aria-describedby");
    objetivo = null;
    punto = null;
    if (globo) globo.hidden = true;
  }

  const con = (ev) => (ev.target && ev.target.closest ? ev.target.closest("[data-tip]") : null);

  // Ratón y bolígrafo: pasar el cursor. Con el dedo, `pointerover` llega justo antes del clic: ahí
  // manda el toque (abajo).
  document.addEventListener("pointerover", (ev) => {
    if (simulado(ev)) return;
    const el = con(ev);
    if (el) ver(el, ev);
    else if (objetivo) ocultar();
  });
  document.addEventListener("pointermove", (ev) => {
    if (simulado(ev) || !objetivo || !con(ev)) return;
    punto = { x: ev.clientX, y: ev.clientY };
    colocar();
  });
  document.addEventListener("pointerout", (ev) => {
    if (simulado(ev)) return;
    const el = con(ev);
    if (el && el === objetivo && !(ev.relatedTarget && el.contains(ev.relatedTarget))) ocultar();
  });
  // Teclado: enfocar muestra, desenfocar oculta.
  document.addEventListener("focusin", (ev) => {
    const el = con(ev);
    if (el && el.matches && el.matches(":focus-visible")) ver(el, null);
  });
  document.addEventListener("focusout", (ev) => { if (con(ev) === objetivo) ocultar(); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && objetivo) ocultar(); });
  // Con scroll (en cualquier contenedor) la posición ya no vale.
  document.addEventListener("scroll", () => { if (objetivo) ocultar(); }, true);
  root.addEventListener("resize", () => { if (objetivo) ocultar(); });
  // Táctil: un toque muestra el de ese elemento (y quita el anterior); tocar fuera lo oculta.
  document.addEventListener("pointerdown", (ev) => {
    if (ev.pointerType === "touch") toque = performance.now();
    if (ev.pointerType !== "touch" && !TACTIL()) return;
    const el = con(ev);
    if (el) ver(el, ev);
    else ocultar();
  });

  root.SBTip = { ocultar, _puro: API };
})(typeof window !== "undefined" ? window : globalThis);
