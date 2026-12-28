"use strict";
// Carrusel de izquierda a derecha: varias imágenes, vídeos o lo que sea en un solo sitio,
// para no scrollear una pantalla entera por cada opción. Lo usan las preguntas con imagen en cada
// opción (preguntas.js: chat y Bandeja), las imágenes concepto de `imaginar` (app.js) y los visuales
// de una tarea de la Bandeja. Se desliza con el dedo (scroll-snap, sin JS), arrastrando con el ratón, con las flechas, con las
// letras (A, B, C…) o con las flechas del teclado. El contenido lo pone quien lo pide; aquí solo
// se coloca, sin tocar su HTML. Si se quita o se añade una diapositiva, se recuenta solo.
(function () {
  const { h } = window.SBN;

  const letra = (k) => (k < 26 ? String.fromCharCode(65 + k) : String(k + 1));
  const quieto = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  // opts: { diapositivas: [Node] (cada una pasa a ser una diapositiva: se le añade la clase `carr-diapo`), nombre, pie?: Node, alCambiar?(k),
  //         numeros?, asoma?, sinFichas? }. `pie` va entre la pista y las letras.
  // Tres opciones que no cambian el uso de antes (las usa la tira de imágenes del Feed): `numeros` rotula 1, 2, 3 en vez de A, B, C (las letras son
  // de las opciones); `asoma` deja ver el borde de la siguiente (la diapositiva es más estrecha que la pista y `ir(k)` se desplaza con el
  // `offsetLeft` de la diapositiva); `sinFichas` quita la fila de letras (el indicador de quien lo usa ya dice dónde está).
  // Devuelve { el, pista, ir(k, suave), actual(), total(), refrescar() }.
  function carrusel(opts) {
    const o = opts || {};
    const pista = h("div", { class: "carr-pista", tabindex: "0", "aria-label": o.nombre || "Imágenes" });
    const ant = h("button", { class: "carr-flecha ant", type: "button", "aria-label": "Anterior" }, "‹");
    const sig = h("button", { class: "carr-flecha sig", type: "button", "aria-label": "Siguiente" }, "›");
    const letras = h("div", { class: "carr-letras", role: "group", "aria-label": "Ir a una" });
    const vista = h("div", { class: "carr-vista" }, pista, ant, sig);
    const el = h("div", { class: `carr${o.asoma ? " carr-asoma" : ""}${o.sinFichas ? " carr-sin-fichas" : ""}`, role: "group", "aria-roledescription": "carrusel", "aria-label": o.nombre || "Imágenes" }, vista, o.pie || null, o.sinFichas ? null : letras);
    const rotulo = (k) => (o.numeros ? String(k + 1) : letra(k));
    let cur = 0;
    let chips = [];

    const diapos = () => [...pista.children];
    const total = () => pista.children.length;
    const ancho = () => pista.clientWidth;
    // Dónde se para la pista para ver la diapositiva k: un ancho por diapositiva, o su `offsetLeft` si asoma la siguiente.
    const izq = (k) => { const d = diapos()[k]; return o.asoma && d ? d.offsetLeft - pista.offsetLeft : k * ancho(); };
    const cual = () => {
      if (!o.asoma) return Math.round(pista.scrollLeft / ancho());
      let mejor = 0, dist = Infinity;
      diapos().forEach((d, k) => { const x = Math.abs(d.offsetLeft - pista.offsetLeft - pista.scrollLeft); if (x < dist) { dist = x; mejor = k; } });
      return mejor;
    };

    function pintar() {
      const n = total();
      cur = Math.max(0, Math.min(n - 1, cur));
      el.dataset.n = String(n);
      el.classList.toggle("una", n < 2); // con una sola, ni flechas ni letras
      ant.disabled = cur <= 0;
      sig.disabled = cur >= n - 1;
      diapos().forEach((d, k) => { d.dataset.k = String(k); d.setAttribute("role", "group"); d.setAttribute("aria-roledescription", "diapositiva"); d.setAttribute("aria-label", `${rotulo(k)} de ${rotulo(n - 1)}`); d.toggleAttribute("data-actual", k === cur); });
      chips.forEach((c, k) => { c.setAttribute("aria-current", k === cur ? "true" : "false"); });
    }

    function recontar() {
      const n = total();
      if (!o.sinFichas && chips.length !== n) {
        chips = Array.from({ length: n }, (_, k) => h("button", { class: "carr-letra", type: "button", "aria-label": `Ver la ${rotulo(k)}`, onclick: () => ir(k, true) }, rotulo(k)));
        letras.replaceChildren(...chips);
      }
      pintar();
    }

    function ir(k, suave) {
      const n = total();
      if (!n) return;
      const nuevo = Math.max(0, Math.min(n - 1, k));
      const w = ancho();
      if (w) pista.scrollTo({ left: izq(nuevo), behavior: suave && !quieto() ? "smooth" : "auto" });
      if (nuevo !== cur) { cur = nuevo; pintar(); if (o.alCambiar) o.alCambiar(cur); }
    }

    // El dedo (o la rueda) mueve la pista; la diapositiva que se ve es la que manda.
    let espera = 0;
    pista.addEventListener("scroll", () => {
      cancelAnimationFrame(espera);
      espera = requestAnimationFrame(() => {
        const w = ancho();
        if (!w) return;
        const k = Math.max(0, Math.min(total() - 1, cual()));
        if (k !== cur) { cur = k; pintar(); if (o.alCambiar) o.alCambiar(cur); }
      });
    }, { passive: true });
    ant.addEventListener("click", () => ir(cur - 1, true));
    sig.addEventListener("click", () => ir(cur + 1, true));
    pista.addEventListener("keydown", (ev) => {
      if (ev.target !== pista) return; // las flechas de un vídeo o de un campo, para ellos
      if (ev.key === "ArrowLeft") { ev.preventDefault(); ir(cur - 1, true); }
      else if (ev.key === "ArrowRight") { ev.preventDefault(); ir(cur + 1, true); }
    });
    // Con el ratón también se arrastra, como en el visor: la pista sigue al puntero y al soltar pasa a la vecina (o vuelve).
    let tira = null;
    const esControl = (ev) => ev.target.tagName === "VIDEO" && ev.clientY > ev.target.getBoundingClientRect().bottom - 64;
    pista.addEventListener("pointerdown", (ev) => {
      if (ev.pointerType !== "mouse" || ev.button !== 0 || total() < 2 || esControl(ev) || ev.target.closest("input, textarea, select")) return;
      tira = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, izq: pista.scrollLeft, k: cur, vivo: false, vx: 0, ult: { x: ev.clientX, t: ev.timeStamp } };
    });
    pista.addEventListener("pointermove", (ev) => {
      if (!tira || ev.pointerId !== tira.id) return;
      if (!ev.buttons) { soltar(ev); return; } // se soltó fuera de la ventana: sin esto la pista seguiría pegada al puntero
      const dx = ev.clientX - tira.x;
      if (!tira.vivo) {
        if (Math.abs(dx) < 8 || Math.abs(dx) < Math.abs(ev.clientY - tira.y)) return;
        tira.vivo = true;
        try { pista.setPointerCapture(ev.pointerId); } catch (_) { /* el puntero ya no está */ }
        pista.classList.add("arrastrando"); // sin imán mientras se arrastra
      }
      const dt = ev.timeStamp - tira.ult.t;
      if (dt > 0) { tira.vx = (ev.clientX - tira.ult.x) / dt; tira.ult = { x: ev.clientX, t: ev.timeStamp }; }
      pista.scrollLeft = tira.izq - dx;
    });
    let arrastrada = false; // el clic que sigue a un arrastre no abre la imagen
    const soltar = (ev) => {
      if (!tira || ev.pointerId !== tira.id) return;
      const t = tira, dx = ev.clientX - t.x;
      tira = null;
      if (!t.vivo) return;
      arrastrada = true;
      setTimeout(() => { arrastrada = false; }, 80);
      const pasa = ev.type !== "pointercancel" && (Math.abs(dx) > ancho() * 0.2 || (Math.abs(t.vx) > 0.4 && Math.sign(t.vx) === Math.sign(dx)));
      ir(pasa ? t.k - Math.sign(dx) : t.k, true);
      // el imán vuelve cuando la pista ha llegado: antes cortaría la animación
      const listo = () => { clearTimeout(tope); pista.removeEventListener("scrollend", listo); if (!tira) pista.classList.remove("arrastrando"); };
      const tope = setTimeout(listo, 600);
      pista.addEventListener("scrollend", listo);
    };
    pista.addEventListener("pointerup", soltar);
    pista.addEventListener("pointercancel", soltar);
    pista.addEventListener("click", (ev) => { if (arrastrada) { arrastrada = false; ev.preventDefault(); ev.stopPropagation(); } }, true);
    pista.addEventListener("dragstart", (ev) => ev.preventDefault()); // ni la imagen ni el enlace se arrastran fuera
    pista.addEventListener("selectstart", (ev) => { if (tira) ev.preventDefault(); });
    // Al girar el móvil o cambiar el ancho, la diapositiva actual se queda en su sitio.
    // Solo si cambia el ANCHO: una imagen que acaba de llegar cambia el alto y no debe devolver el carrusel a la anterior.
    let anchoVisto = 0;
    if (typeof ResizeObserver === "function") new ResizeObserver(() => { const w = ancho(); if (w && w !== anchoVisto) { pista.scrollLeft = izq(cur); anchoVisto = w; } }).observe(pista);
    if (typeof MutationObserver === "function") new MutationObserver(recontar).observe(pista, { childList: true });

    for (const d of o.diapositivas || []) { d.classList.add("carr-diapo"); pista.append(d); }
    recontar();
    return { el, pista, ir, actual: () => cur, total, refrescar: recontar };
  }

  window.SBC = { carrusel, letra };
})();
