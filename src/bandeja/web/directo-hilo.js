"use strict";
// «El hilo» (En directo, arriba del todo): la semana de la suscripción en una línea fina por proyecto. El
// número manda; el color dice qué proyecto es y el nombre sale al pasar por encima, con el foco o al tocar
// el número, que abre su detalle. El punto es el límite: se arrastra y guarda al soltar
// (`PUT /api/directo/semana/{id}`). Todas las líneas van de 0 al techo de la semana, así que se comparan
// entre sí; con el punto al final no hay límite. Datos: `GET /api/directo/semana` y, para las demás
// suscripciones, `/api/suscripciones`. Sin dato de uso no sale y quedan los controles de siempre.
// La primera mitad es pura (tests/test_directo_hilo_js.py, con Node); la segunda, DOM con textContent.
(function (root) {
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  // Las demás, tras «N más»; en el móvil menos, para que el círculo asome en la primera pantalla.
  const visibles = () => (root.matchMedia && root.matchMedia("(max-width:760px)").matches ? 4 : 6);

  // Hasta dónde llegan las líneas: el techo o, si ya se ha pasado, lo usado.
  const escala = (d) => Math.max(1, Math.ceil(Math.max(num(d.techo) || 100, num(d.u) || 0)));
  const cifra = (v) => (v > 0 && v < 1 ? "<1" : String(Math.round(v)));
  const ancho = (v, max) => Math.max(0, Math.min(100, (v / max) * 100));
  // El % de una posición X; en el final de la línea, null: sin límite (si se puede quitar).
  function limiteDeX(x, izq, w, max, quitable) {
    const v = Math.round((w > 0 ? Math.max(0, Math.min(1, (x - izq) / w)) : 0) * max);
    return v >= max && quitable ? null : v;
  }
  // Flechas ±1, página ±10, Inicio y Fin; undefined si la tecla no es suya.
  function limiteDeTecla(tecla, v, max, quitable) {
    const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 10, PageDown: -10 }[tecla];
    if (d === undefined && tecla !== "Home" && tecla !== "End") return undefined;
    const n = tecla === "Home" ? 0 : tecla === "End" ? max : Math.max(0, Math.min(max, Math.round(v === null ? max : v) + d));
    return n >= max && quitable ? null : n;
  }
  // Dos proyectos del mismo color no se distinguen: entonces el nombre va siempre a la vista.
  const coloresRepetidos = (ps) => new Set(ps.map((p) => String(p.color).toLowerCase())).size < ps.length;
  const alTope = (p) => p.limite !== null && p.limite !== undefined && p.pct >= p.limite;

  const API = { escala, cifra, ancho, limiteDeX, limiteDeTecla, coloresRepetidos, alTope };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h, avisoBreve } = root.BandejaExt;
  const S = { nodo: null, d: null, sus: [], ver: "claude", abierto: null, todos: false, local: {}, mano: null, sucios: new Set(), enviando: null, pide: null, reloj: null, espera: {}, vez: 0, foco: null };
  const color = (c) => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c || "")) ? c : "var(--muted)");
  const hay = () => !!(S.d && num(S.d.u) !== null && Array.isArray(S.d.proyectos));
  // `partes`: el punto es lo que le toca del reparto, que no frena; los demás se reajustan al moverlo.
  const partes = () => !!(S.d && S.d.partes);
  const libre = (v) => v === null || (partes() && v === 0);
  const dicho = (v) => (v === null ? "sin límite" : !partes() ? /*tr*/`hasta ${cifra(v)} %` : v === 0 ? "fuera del reparto" : /*tr*/`su parte, ${cifra(v)} %`);
  const limite = (p) => (p.id in S.local ? S.local[p.id] : num(p.limite));

  function previsto() {
    const puro = root.SBN_CONC && root.SBN_CONC._puro, d = S.d;
    const x = puro ? puro.prevision({ at: d.at, u: d.u / 100, resetsAt: d.resetsAt, porHora: d.porHora }, d.techo) : null;
    return x ? { texto: x.texto, mal: x.tipo === "techo" || x.tipo === "llega" } : null;
  }

  function cabecera() {
    const otra = S.ver === "claude" ? null : S.sus.find((s) => s.id === S.ver);
    const top = otra ? [...(otra.ventanas || [])].sort((a, b) => b.utilization - a.utilization)[0] : null;
    const pre = otra ? null : previsto();
    const u = otra ? (top ? `${Math.round(top.utilization * 100)} %` : "–") : `${cifra(S.d.u)} %`;
    const tabs = S.sus.length < 2 ? null : h("div", { class: "hilo-sus", role: "group", "aria-label": "Suscripción" },
      ...S.sus.map((s) => h("button", { class: "hilo-tab", type: "button", "data-sus": s.id, "aria-pressed": String(s.id === S.ver), onclick: () => { S.ver = s.id; S.abierto = null; pintar(); foco(`[data-sus="${CSS.escape(s.id)}"]`); } }, s.nombre)));
    return h("header", { class: "hilo-cab" },
      h("div", {}, h("p", { class: "hilo-u" }, u),
        h("p", { class: `hilo-pre${pre && pre.mal ? " mal" : ""}`, role: "status" }, otra ? (top ? top.nombre : "Sin dato.") : pre ? pre.texto : "de la semana")),
      h("div", { class: "hilo-der" }, tabs, S.modo || null));
  }

  function fila(p, max, conNombre) {
    const lim = limite(p), abierta = S.abierto === p.id, fin = lim === null ? max : Math.min(lim, max);
    const mueve = S.d.limitable && !p.fijo, dentro = `hilo-d-${p.id}`;
    const oculto = lim === null && p.conLimite && !(p.id in S.local);
    const texto = oculto ? "con límite, aún sin %" : dicho(lim);
    const n = h("button", { class: "hilo-n", type: "button", "data-ver": p.id, "aria-expanded": String(abierta), "aria-controls": abierta ? dentro : null, "aria-label": `${p.name}: ${cifra(p.pct)} % de la semana, ${texto}`,
      onclick: () => { S.abierto = abierta ? null : p.id; pintar(); foco(`[data-ver="${CSS.escape(p.id)}"]`); } }, cifra(p.pct));
    const punto = !mueve && lim === null ? null : h("span", {
      class: `hilo-punto${libre(lim) ? " libre" : ""}${mueve ? "" : " fijo"}`, style: `left:${ancho(fin, max)}%`,
      ...(mueve ? { role: "slider", tabindex: "0", "data-punto": p.id, "aria-label": partes() ? /*tr*/`Parte de ${p.name}` : `Límite de ${p.name}`, "aria-valuemin": "0", "aria-valuemax": String(max), "aria-valuenow": String(Math.round(fin)), "aria-valuetext": texto } : {}),
    }, h("small", { "aria-hidden": "true" }, libre(lim) ? "" : cifra(lim)));
    const linea = h("div", { class: `hilo-l${mueve ? " mueve" : ""}`, "data-linea": p.id },
      h("i", { class: "hilo-gasto", style: `width:${ancho(p.pct, max)}%` }), punto);
    return h("li", { class: `hilo-f${abierta ? " abierta" : ""}${!partes() && alTope({ ...p, limite: lim }) ? " tope" : ""}`, style: `--c:${color(p.color)}` },
      n, h("div", { class: "hilo-c" }, h("span", { class: `hilo-nom${conNombre ? " fijo" : ""}`, "aria-hidden": "true" }, p.name), linea), abierta ? detalle(p, lim, dentro) : null);
  }

  function detalle(p, lim, id) {
    const mandos = root.SBN_BLOQUEOS, parado = mandos && mandos.bloqueado ? mandos.bloqueado(p.id) : null;
    const datos = [lim === null && p.conLimite && !(p.id in S.local) ? "Con límite, aún sin %" : partes() ? (lim ? /*tr*/`Su parte: ${cifra(lim)} %` : "Fuera del reparto") : lim === null ? "Sin límite" : alTope({ ...p, limite: lim }) ? /*tr*/`Al tope de su ${cifra(lim)} %` : /*tr*/`Hasta ${cifra(lim)} %`,
      p.enMarcha === 1 ? "1 tarea ahora" : /*tr*/`${p.enMarcha || 0} tareas ahora`,
      ...(num(p.dia) === null ? [] : [/*tr*/`${cifra(p.dia)} % en 24 h`])];
    return h("div", { class: "hilo-d", id },
      h("b", {}, p.name), ...datos.map((t) => h("span", {}, t)),
      h("span", { class: "hilo-acc" },
        parado === null ? null : h("button", { class: "btn sm", type: "button", "data-pausar": p.id, onclick: () => mandos.alternar(p.id) }, parado ? "Reanudar" : "Pausar"),
        lim !== null && S.d.quitable && S.d.limitable && !p.fijo ? h("button", { class: "btn sm", type: "button", onclick: () => { S.local[p.id] = null; pintar(); guardar(p.id); } }, "Quitar límite") : null));
  }

  function cuerpo() {
    if (S.ver !== "claude") {
      const s = S.sus.find((x) => x.id === S.ver);
      return h("ul", { class: "hilo-ls" }, ...((s && s.ventanas) || []).map((w) => {
        const v = Math.round((+w.utilization || 0) * 100);
        return h("li", { class: "hilo-f", style: "--c:var(--text)" }, h("span", { class: "hilo-n" }, String(v)),
          h("div", { class: "hilo-c" }, h("span", { class: "hilo-nom fijo" }, w.nombre), h("div", { class: "hilo-l" }, h("i", { class: "hilo-gasto", style: `width:${ancho(v, 100)}%` }))));
      }));
    }
    const max = escala(S.d), ps = S.d.proyectos, tope = visibles(), corta = !S.todos && ps.length > tope + 1;
    const vistos = corta ? ps.slice(0, tope) : ps, repite = coloresRepetidos(vistos);
    return h("ul", { class: `hilo-ls${S.abierto && vistos.some((p) => p.id === S.abierto) ? " con-abierta" : ""}` },
      ...vistos.map((p) => fila(p, max, repite)),
      num(S.d.resto) >= 1 ? h("li", { class: "hilo-f resto", style: "--c:var(--faint)" }, h("span", { class: "hilo-n" }, cifra(S.d.resto)),
        h("div", { class: "hilo-c" }, h("span", { class: "hilo-nom fijo" }, "Fuera de tus proyectos"), h("div", { class: "hilo-l" }, h("i", { class: "hilo-gasto", style: `width:${ancho(S.d.resto, max)}%` })))) : null,
      corta ? h("li", {}, h("button", { class: "hilo-mas", type: "button", onclick: () => { S.todos = true; pintar(); } }, `${ps.length - tope} proyectos más`)) : null);
  }

  const foco = (sel) => { const el = S.nodo.querySelector(sel); if (el) el.focus({ preventScroll: true }); };
  function pintar() {
    if (!S.nodo) return;
    S.nodo.hidden = !hay();
    // Con el hilo a la vista, el Automode va plegado en su esquina y la franja no repite la semana.
    document.documentElement.classList.toggle("con-hilo", hay());
    if (!hay() || S.mano) return;
    const a = S.nodo.contains(document.activeElement) ? document.activeElement : null;
    const vuelve = a && ["punto", "ver", "sus", "pausar"].filter((k) => a.dataset[k]).map((k) => `[data-${k}="${CSS.escape(a.dataset[k])}"]`)[0];
    S.nodo.replaceChildren(cabecera(), cuerpo());
    if (vuelve) foco(vuelve);
  }

  // --- el límite: arrastrar, teclado y guardar -----------------------------------------------------
  function mover(id, v) {
    S.local[id] = v;
    const max = escala(S.d), punto = S.nodo.querySelector(`[data-punto="${CSS.escape(id)}"]`);
    if (!punto) return;
    punto.style.left = `${ancho(v === null ? max : v, max)}%`;
    punto.classList.toggle("libre", libre(v));
    punto.setAttribute("aria-valuenow", String(v === null ? max : v));
    punto.setAttribute("aria-valuetext", dicho(v));
    punto.querySelector("small").textContent = libre(v) ? "" : String(v);
  }
  function alBajar(ev) {
    const linea = ev.target.closest && ev.target.closest(".hilo-l.mueve");
    // Solo desde el punto: tocar la línea al desplazar la página no puede cambiar un límite.
    if (!linea || !ev.target.closest(".hilo-punto") || ev.button) return;
    ev.preventDefault();
    const id = linea.dataset.linea, punto = linea.querySelector(".hilo-punto"), caja = linea.getBoundingClientRect();
    const guardado = () => num((S.d.proyectos.find((p) => p.id === id) || {}).limite);
    const antes = guardado(), max = escala(S.d);
    // Se coge por donde esté el dedo, sin saltos; un toque sin mover no cambia nada.
    const x0 = ev.clientX, centro = caja.left + (ancho(S.local[id] !== undefined ? S.local[id] ?? max : antes ?? max, max) / 100) * caja.width;
    const previo = S.local[id]; // lo ya soltado que aún espera su envío
    let movido = false;
    clearTimeout(S.espera[id]);
    S.mano = id;
    punto.classList.add("mano"); punto.focus({ preventScroll: true });
    const sigue = (e) => {
      movido = movido || Math.abs(e.clientX - x0) >= 3;
      if (movido) mover(id, limiteDeX(centro + e.clientX - x0, caja.left, caja.width, max, S.d.quitable));
    };
    const suelta = (e) => {
      punto.removeEventListener("pointermove", sigue);
      for (const t of ["pointerup", "pointercancel", "lostpointercapture"]) punto.removeEventListener(t, suelta);
      S.mano = null;
      // Solo soltar guarda: si el navegador se lleva el gesto (desplazar) o se repinta debajo, queda como estaba.
      if (e.type !== "pointerup" && previo !== undefined) { S.local[id] = previo; pintar(); guardar(id); } else if (e.type !== "pointerup" || S.local[id] === undefined || (S.enviando !== id && S.local[id] === guardado())) { delete S.local[id]; pintar(); } else guardar(id);
    };
    punto.setPointerCapture(ev.pointerId);
    punto.addEventListener("pointermove", sigue);
    for (const t of ["pointerup", "pointercancel", "lostpointercapture"]) punto.addEventListener(t, suelta);
  }
  function alTeclado(ev) {
    const id = ev.target.dataset && ev.target.dataset.punto;
    if (ev.key === "Escape" && S.abierto) { const era = S.abierto; S.abierto = null; pintar(); foco(`[data-ver="${CSS.escape(era)}"]`); return; }
    const p = id && S.d.proyectos.find((x) => x.id === id);
    if (!p) return;
    const v = limiteDeTecla(ev.key, limite(p), escala(S.d), S.d.quitable);
    if (v === undefined) return;
    ev.preventDefault();
    mover(id, v);
    clearTimeout(S.espera[id]);
    S.espera[id] = setTimeout(() => guardar(id), 450);
  }
  // Un solo envío a la vez: dos seguidos podrían acabar en otro orden y dejar guardado el primero.
  async function guardar(id) {
    S.sucios.add(id);
    if (S.enviando !== null) return;
    while (S.sucios.size) {
      const k = [...S.sucios].find((x) => x !== S.mano); // el que está en la mano, al soltarlo
      if (k === undefined) break;
      const v = S.local[k];
      S.sucios.delete(k);
      if (v === undefined) continue;
      S.enviando = k;
      S.vez++;
      try {
        const d = await api(`/api/directo/semana/${encodeURIComponent(k)}`, { metodo: "PUT", cuerpo: { limite: v } });
        if (num(d.u) !== null) S.d = d;
      } catch (e) { avisoBreve(`No se pudo guardar: ${e && e.message ? e.message : "sin conexión"}`); }
      S.vez++;
      S.enviando = null;
      if (S.local[k] === v && !S.sucios.has(k) && S.mano !== k) delete S.local[k]; // si se movió otra vez, manda lo nuevo
      pintar();
    }
    if (root.SBN && root.SBN.refrescarSecciones) root.SBN.refrescarSecciones("directo");
  }

  async function recargar() {
    if (S.pide) return S.pide;
    const vez = S.vez;
    return (S.pide = (async () => {
      const [d, s] = await Promise.all([api("/api/directo/semana").catch(() => null), api("/api/suscripciones").catch(() => null)]);
      S.pide = null;
      if (vez !== S.vez) return recargar(); // se guardó algo mientras: esto ya es viejo
      if (s && Array.isArray(s.suscripciones)) S.sus = s.suscripciones.filter((x) => x.conectada);
      if (!S.sus.some((x) => x.id === S.ver)) S.ver = "claude";
      if (d && d.calculando) { clearTimeout(S.reloj); S.reloj = setTimeout(recargar, 3000); } else if (d) S.d = d;
      pintar();
    })());
  }

  root.SBN_HILO = {
    // El botón del Automode (directo-bloqueos.js) va en la esquina de la cabecera.
    ponerModo(el) { S.modo = el; pintar(); },
    pintar,
  };
  root.BandejaExt.seccion("directo", {
    id: "hilo",
    orden: 7, // encima del Automode
    montar(donde) {
      if (!donde) return;
      if (!S.nodo) {
        S.nodo = h("section", { class: "hilo", "aria-label": "La semana por proyecto", hidden: true });
        S.nodo.addEventListener("pointerdown", alBajar);
        S.nodo.addEventListener("keydown", alTeclado);
        // La vista se rehace entera al repintarse: el foco vuelve a donde estaba, si no se fue a otro sitio.
        S.nodo.addEventListener("focusin", (ev) => { const k = ["punto", "ver", "sus", "pausar"].find((x) => ev.target.dataset[x]); S.foco = k ? `[data-${k}="${CSS.escape(ev.target.dataset[k])}"]` : null; });
        S.nodo.addEventListener("focusout", () => setTimeout(() => { if (!S.nodo.contains(document.activeElement)) S.foco = null; }, 0));
      }
      const vuelve = S.foco;
      donde.replaceChildren(S.nodo);
      pintar();
      if (vuelve && document.activeElement === document.body) foco(vuelve);
      if (!S.d) recargar();
    },
    ocupado: () => S.mano !== null,
    refrescar: () => recargar(),
  });
})(typeof window !== "undefined" ? window : globalThis);
