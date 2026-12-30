"use strict";
/* Volver atrás, de una sola forma para toda la app (DESIGN.md, «Volver»): el historial del navegador manda (tablero.js deja una
   entrada por vista, ficha, conversación y nivel), y aquí van las tres piezas que comparten todas las pantallas:
   - el gesto de arrastrar desde el borde izquierdo, con la pantalla siguiendo al dedo;
   - el sitio (scroll) en que se dejó cada entrada, para volver a él;
   - `capa(cerrar)`, la entrada de historial de una pantalla superpuesta que no tenga la suya. */
(function () {
  const BORDE = 28; // px desde la izquierda en los que arranca el gesto
  const estado = () => (history.state && history.state.sb ? history.state : null);

  /* ---------- Lo que hay encima, de arriba abajo, con el botón que lo cierra ---------- */
  const CAPAS = [
    [".vis-full", ".vis-cerrar"],
    [".rd-velo", ".rd-x"],
    [".pq-hoja", ".ph-x"],
    [".pn", ".pn-cerrar"],
    [".cj-juego", ".cj-x"],
    [".in-fondo:not([hidden]) .in-hoja", ".in-x"],
    ["#sheet-host .sheet", '[data-act="close"]'],
    [".mas-hoja", ".mas-x"],
  ];
  function capaDeArriba() {
    for (const [sel, cierre] of CAPAS) {
      const el = document.querySelector(sel);
      if (el) return { el, cierre: el.querySelector(cierre) };
    }
    return null;
  }
  const hay = () => !!capaDeArriba() || !!(estado() && estado().d > 0);
  // Con algo escrito sin guardar en lo de arriba, el gesto no lo cierra: un dedo en el borde no tira texto.
  const CAMPOS = "textarea, input:not([type]), input[type=text], input[type=password], input[type=url], input[type=email]";
  function aMedias() {
    const c = capaDeArriba();
    return !!c && [...c.el.querySelectorAll(CAMPOS)].some((x) => x.value.trim() && x.value !== x.defaultValue);
  }
  const puede = () => hay() && !aMedias();

  /* ---------- El gesto ---------- */
  // En el navegador de un iPhone o iPad el gesto ya es del sistema: hacerlo aquí también volvería dos veces.
  const delSistema = () => (/iP(hone|ad|od)/.test(navigator.userAgent) || (/Mac/.test(navigator.platform || "") && navigator.maxTouchPoints > 1))
    && !(navigator.standalone || matchMedia("(display-mode: standalone)").matches);
  let g = null; // {x, y, t, dx, fijo, el, ancho, nodo}
  let turno = 0;
  function quePinta() {
    const c = capaDeArriba();
    if (c) return c.el;
    const hilo = document.querySelector(".chat.con-hilo .c-hilo");
    return hilo && hilo.getClientRects().length ? hilo : document.querySelector("#content");
  }
  function limpiar(el) {
    if (!el) return;
    el.style.transform = el.style.transition = el.style.boxShadow = "";
  }
  function soltar(volver) {
    const x = g;
    g = null;
    if (!x) return;
    x.quitar();
    if (!x.fijo) return;
    const mio = ++turno;
    const ms = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 180;
    const el = x.el;
    el.style.transition = ms ? `transform ${ms}ms ease-out` : "";
    el.style.transform = `translateX(${volver ? x.ancho : 0}px)`;
    setTimeout(() => {
      if (!volver) { if (mio === turno) limpiar(el); return; }
      let hecho = false;
      // Se quita el desplazamiento cuando lo de detrás ya está puesto, para que no parpadee lo que se va.
      const fin = () => { if (hecho) return; hecho = true; window.removeEventListener("popstate", pronto); limpiar(el); };
      const pronto = () => requestAnimationFrame(fin);
      window.addEventListener("popstate", pronto);
      setTimeout(fin, 600);
      const c = capaDeArriba();
      if (c && c.cierre) c.cierre.click();
      else history.back();
    }, ms);
  }
  function mover(ev) {
    if (!g) return;
    if (ev.touches.length > 1) { soltar(false); return; }
    const t = ev.touches[0], dx = t.clientX - g.x, dy = t.clientY - g.y;
    if (!g.fijo) {
      if (Math.hypot(dx, dy) < 10) return;
      if (dx < Math.abs(dy) * 1.2 || !ev.cancelable) { soltar(false); return; }
      const el = quePinta();
      if (!el) { soltar(false); return; }
      turno++;
      Object.assign(g, { fijo: true, el, ancho: el.clientWidth || window.innerWidth });
      el.style.transition = "";
      el.style.boxShadow = "-12px 0 32px rgba(0,0,0,.18)";
    }
    if (ev.cancelable) ev.preventDefault();
    g.dx = Math.max(0, dx);
    g.el.style.transform = `translateX(${g.dx}px)`;
  }
  function acabar(ev) {
    if (!g) return;
    const { dx, ancho, t, fijo } = g;
    soltar(fijo && (dx > ancho / 3 || (dx > 50 && dx / Math.max(1, ev.timeStamp - t) > 0.5)));
  }
  window.addEventListener("touchstart", (ev) => {
    if (g) soltar(false);
    if (ev.touches.length !== 1 || delSistema()) return;
    const t = ev.touches[0];
    if (t.clientX > BORDE || (window.visualViewport && visualViewport.scale > 1.01) || !puede()) return;
    if (ev.target.closest && ev.target.closest("[role=slider], input[type=range]")) return;
    // En el nodo tocado: si se repinta a mitad del gesto, sus eventos ya no llegan a la ventana.
    const en = ev.target;
    const fin = (e) => (e.type === "touchend" ? acabar(e) : soltar(false));
    const quitar = () => {
      en.removeEventListener("touchmove", mover);
      en.removeEventListener("touchend", fin);
      en.removeEventListener("touchcancel", fin);
    };
    en.addEventListener("touchmove", mover, { passive: false });
    en.addEventListener("touchend", fin);
    en.addEventListener("touchcancel", fin);
    g = { x: t.clientX, y: t.clientY, t: ev.timeStamp, dx: 0, fijo: false, quitar };
  }, { capture: true, passive: true });
  // El dedo que arranca en el borde es de este gesto: lo de debajo (arrastrar una carta, el zoom del visor) no lo ve.
  const delBorde = new Set();
  window.addEventListener("pointerdown", (ev) => {
    delBorde.delete(ev.pointerId);
    if (ev.pointerType !== "touch" || ev.clientX > BORDE || delSistema() || !puede()) return;
    delBorde.add(ev.pointerId);
    ev.stopPropagation();
  }, true);
  for (const tipo of ["pointermove", "pointerup", "pointercancel"]) {
    window.addEventListener(tipo, (ev) => {
      if (!delBorde.has(ev.pointerId)) return;
      ev.stopPropagation();
      if (tipo !== "pointermove") delBorde.delete(ev.pointerId);
    }, true);
  }

  /* ---------- El sitio de cada entrada ---------- */
  const SITIOS = ["#content", "#sheet-host .sh-body", ".c-sesiones"];
  const sitios = new Map();
  let restaurando = 0;
  const clave = () => { const s = estado(); return s ? JSON.stringify([s.v, s.s, s.e, s.o, s.c, s.p]) : null; };
  document.addEventListener("scroll", (ev) => {
    const el = ev.target, k = clave();
    if (restaurando || !k || !el.matches) return;
    const sel = SITIOS.find((x) => el.matches(x));
    if (!sel) return;
    if (!sitios.has(k)) sitios.set(k, {});
    sitios.get(k)[sel] = el.scrollTop;
  }, true);
  const tocar = ["touchstart", "wheel", "keydown", "mousedown"];
  function dejarDeRestaurar() {
    restaurando = 0;
    for (const t of tocar) window.removeEventListener(t, dejarDeRestaurar, true);
  }
  // Lo de la entrada puede llegar después que ella (datos que se piden): se insiste un momento, hasta que se toque algo.
  function restaurar() {
    dejarDeRestaurar();
    const guardado = sitios.get(clave());
    if (!guardado) return;
    const quiere = Object.entries({ ...guardado });
    const mio = (restaurando = performance.now() + 1500);
    for (const t of tocar) window.addEventListener(t, dejarDeRestaurar, { capture: true, passive: true });
    let quietos = 0;
    (function paso() {
      if (restaurando !== mio) return;
      let bien = true;
      for (const [sel, y] of quiere) {
        const el = document.querySelector(sel);
        if (el && Math.abs(el.scrollTop - y) <= 1) continue;
        bien = false;
        if (el) el.scrollTop = y;
      }
      quietos = bien ? quietos + 1 : 0;
      // Un fotograma más de margen: el aviso de scroll de lo recién puesto llega después.
      if (quietos < 6 && performance.now() < mio) requestAnimationFrame(paso);
      else dejarDeRestaurar();
    })();
  }

  /* ---------- Una pantalla superpuesta sin entrada propia ---------- */
  // Tras recargar, la entrada de una capa sigue ahí: se cuenta desde ella y, si no queda ninguna viva, se aprovecha.
  let capas = (history.state && history.state.sbCapa) || 0;
  let vivas = 0;
  let yendo = null; // un soltar() sin terminar: su atrás aún no ha llegado
  function capa(cerrar) {
    const n = ++capas;
    vivas += 1;
    let puesta = false, viva = true;
    const fuera = () => { if (viva) { viva = false; vivas -= 1; } };
    const alVolver = () => {
      if (history.state && history.state.sbCapa >= n) return;
      window.removeEventListener("popstate", alVolver);
      puesta = false;
      fuera();
      cerrar();
    };
    const poner = () => {
      if (!viva) return;
      const sobra = vivas === 1 && !!(history.state && history.state.sbCapa);
      try { history[sobra ? "replaceState" : "pushState"]({ ...(history.state || {}), sbCapa: n }, ""); puesta = true; } catch (_) { /* sin historial */ }
      window.addEventListener("popstate", alVolver);
    };
    // Con un atrás en camino, se espera: si no, se llevaría esta entrada nada más ponerla.
    if (yendo) yendo.then(poner); else poner();
    return {
      // La cierra quien la abrió: se gasta su entrada. La promesa, para quien va a navegar justo después.
      soltar() {
        window.removeEventListener("popstate", alVolver);
        fuera();
        if (!puesta || !(history.state && history.state.sbCapa === n)) return yendo || Promise.resolve();
        puesta = false;
        const ida = new Promise((listo) => {
          const fin = () => { clearTimeout(tope); window.removeEventListener("popstate", fin); if (yendo === ida) yendo = null; listo(); };
          const tope = setTimeout(fin, 500);
          window.addEventListener("popstate", fin);
          history.back();
        });
        yendo = ida;
        return ida;
      },
    };
  }

  window.SBVolver = { BORDE, hay, capa, restaurar };
})();
