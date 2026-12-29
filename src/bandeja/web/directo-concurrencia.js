"use strict";
// «En directo»: la franja de arriba con las tareas a la vez, la RAM y el techo de la semana.
// Tres deslizadores que guardan al soltar (PUT /api/concurrencia): (1) tareas a la vez, con dos asas
// en la misma pista, mínimo y máximo (de 0 a `tope`), con una marca de cuántas hay en marcha; (2) la RAM
// que la persona quiere para ella (el lanzador usa `ramMaxGb = total - liberar`); (3) el techo de la
// semana (30-100 %), con una marca del uso actual y una línea de previsión que se recalcula mientras
// se arrastra. Es el único sitio donde se cambian: Ajustes no los repite. La GPU solo se mira. Si se baja del mínimo, una línea dice por
// qué. Se toca poco: de entrada solo se ven tres medidores; al tocarlos se abren los deslizadores
// (se recuerda en el dispositivo). Con `{}` del servidor (sin tareas automáticas) no sale.
// La primera mitad es pura (se prueba con Node); la segunda, DOM.
(function (root) {
  // --- lo puro -----------------------------------------------------------------------------------
  const r1 = (x) => Math.round(x * 10) / 10;
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const EN = typeof document !== "undefined" && document.documentElement.lang === "en";
  const gb = (x) => (EN ? `${r1(x)}` : `${r1(x)}`.replace(".", ",")) + " GB";
  const RAM_MIN = 1; // GB que siempre se dejan al lanzador: `ramMaxGb` nunca baja de aquí
  const PASO_RAM = 0.5;
  const TOPE = 40; // hasta dónde llega la línea de tareas a la vez si el servidor no lo dice
  const RETARDO_MS = 450;
  const TECHO_MIN = 30, TECHO_MAX = 100; // % de la semana que se deja gastar

  // Mueve el asa `asa` («min» o «max») a `v` sin que se crucen; el máximo no baja de 1 (para no lanzar nada está el
  // Automode). La media (por debajo de ella no frena «Repartir el límite en la semana») ya no tiene asa: sigue al
  // mínimo cuando se mueve y nunca pasa del máximo.
  function mover(asa, v, a, tope) {
    const n = Math.max(0, Math.min(tope, Math.round(v)));
    if (asa === "min") { const min = Math.min(n, a.max); return { min, media: min, max: a.max }; }
    const max = Math.max(1, n, a.min);
    return { min: a.min, media: Math.min(a.media, max), max };
  }
  // El valor de una posición X sobre una pista de ancho `w` que empieza en `izq`, de 0 a `max`.
  const valorDeX = (x, izq, w, max, paso) => {
    const f = w > 0 ? Math.max(0, Math.min(1, (x - izq) / w)) : 0;
    const v = f * max;
    return paso >= 1 ? Math.round(v / paso) * paso : r1(Math.round(v / paso) * paso);
  };
  // Teclado de un deslizador: flechas ±paso, PageUp/PageDown ±10 pasos, Home/End; null si no es suya.
  function pasoTeclado(tecla, v, min, max, paso) {
    const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 10, PageDown: -10 }[tecla];
    if (tecla === "Home") return min;
    if (tecla === "End") return max;
    if (d === undefined) return null;
    return Math.max(min, Math.min(max, r1(v + d * paso)));
  }
  // --- el techo de la semana ---
  const pctDe = (f) => Math.round(f * 100);
  const clampTecho = (v) => Math.max(TECHO_MIN, Math.min(TECHO_MAX, Math.round(v)));
  // El % de una posición X sobre una pista que va de TECHO_MIN a TECHO_MAX.
  const techoDeX = (x, izq, w) => {
    const f = w > 0 ? Math.max(0, Math.min(1, (x - izq) / w)) : 0;
    return clampTecho(TECHO_MIN + f * (TECHO_MAX - TECHO_MIN));
  };
  const posTecho = (v) => `${Math.max(0, Math.min(100, ((v - TECHO_MIN) / (TECHO_MAX - TECHO_MIN)) * 100))}%`;
  // «jue 18:00» o, con `largo`, «miércoles», en la zona que diga el servidor (sin ella, la del equipo).
  function cuando(ms, largo, zona) {
    const o = largo ? { weekday: "long" } : { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
    const p = Object.fromEntries(new Intl.DateTimeFormat(EN ? "en-GB" : "es-ES", { ...o, ...(zona ? { timeZone: zona } : {}) }).formatToParts(new Date(ms)).map((x) => [x.type, x.value]));
    return largo ? p.weekday : `${p.weekday.replace(".", "")} ${p.hour}:${p.minute}`;
  }
  // La línea de previsión para un techo `techo` (% entero) con el uso `uso` de /api/concurrencia
  // ({at, u, resetsAt, porHora, zona}): null sin dato de uso. `porHora` es la fracción de la semana por hora.
  function prevision(uso, techo) {
    if (!uso || num(uso.u) === null) return null;
    const u = uso.u, t = techo / 100;
    if (u >= t - 1e-9) return { tipo: "techo", texto: `${pctDe(u) > techo ? "ya pasas del" : "ya estás en el"} ${techo} %: no se lanza nada nuevo hasta que se renueve la semana` };
    const ahora = Date.parse(uso.at), resets = Date.parse(uso.resetsAt);
    if (!Number.isFinite(ahora) || !Number.isFinite(resets) || resets <= ahora) return null;
    const ritmo = num(uso.porHora);
    if (ritmo === null) return { tipo: "sinritmo", texto: "sin ritmo reciente para prever cuándo se llega" };
    const horas = (resets - ahora) / 3600000;
    const previsto = u + Math.max(0, ritmo) * horas;
    if (ritmo > 0 && previsto >= t) {
      const llega = ahora + ((t - u) / ritmo) * 3600000;
      return { tipo: "llega", llega, texto: `a este ritmo llegas al techo el ${cuando(llega, false, uso.zona)}` };
    }
    const sobra = Math.max(1, pctDe(t - previsto));
    return { tipo: "sobra", sobra, texto: `te sobra un ${sobra} % al renovarse el ${cuando(resets, true, uso.zona)}` };
  }

  // `ramMaxGb` ↔ GB que se liberan: libero = total - ramMax; la RAM del lanzador no baja de RAM_MIN.
  const tope = (total) => Math.max(0, r1(total - RAM_MIN));
  const liberarDe = (total, ramMax) => Math.max(0, Math.min(tope(total), r1(total - ramMax)));
  const ramMaxDe = (total, liberar) => Math.max(RAM_MIN, Math.floor((total - Math.max(0, Math.min(tope(total), liberar))) * 10) / 10);

  const CAUSA = { RAM: "limita la RAM", CPU: "limita la CPU", "GPU memoria": "limita la memoria de la GPU", techo: "se llegó al techo de uso de la semana", "sin tareas listas": "sin causa justificada, no hay tareas listas (el triaje debe crear o desbloquear trabajo)" };
  // La línea de estado: solo cuando importa (por debajo del mínimo); si todo va bien, null.
  function textoEstado(e) {
    if (!e || e.nivel !== "bajo_minimo") return null;
    const c = e.causaTexto ? e.causaTexto : e.causa ? CAUSA[e.causa] || `sin causa justificada: ${e.causa}` : "sin causa justificada: hay tareas listas y no se lanzan";
    return `Tareas a la vez, por debajo del mínimo: ${c}`;
  }
  // Lo que pinta la franja a partir de la respuesta del servidor y lo que la persona tiene en las manos.
  function modelo(d, local) {
    if (!d || !d.ajustes) return null;
    const a = d.ajustes, ah = d.ahora || {};
    const max = num(a.max) ?? 0;
    const min = num(a.min) ?? 0;
    const tareas = local && local.tareas ? local.tareas : { min, media: num(a.media) ?? min, max };
    const total = num(ah.ramTotalGb);
    const liberar = total === null || num(a.ramMaxGb) === null ? null : liberarDe(total, a.ramMaxGb);
    return {
      ...tareas, escala: Math.max(num(a.tope) ?? TOPE, tareas.max), enMarcha: num(ah.enMarcha) ?? 0,
      gpuTotal: num(ah.gpuTotalGb), gpuUsada: num(ah.gpuUsadaGb),
      total, usada: num(ah.ramUsadaGb), tope: total === null ? 0 : tope(total),
      liberar: local && local.liberar !== undefined && local.liberar !== null ? local.liberar : liberar,
      estado: textoEstado(d.estado),
      techo: num(a.techo) === null ? null : (local && local.techo !== undefined ? local.techo : clampTecho(pctDe(a.techo))),
      uso: num(d.uso && d.uso.u) === null ? null : pctDe(d.uso.u),
      prevision: num(a.techo) === null ? null : prevision(d.uso, local && local.techo !== undefined ? local.techo : clampTecho(pctDe(a.techo))),
    };
  }

  const API = { r1, gb, mover, valorDeX, pasoTeclado, liberarDe, ramMaxDe, textoEstado, modelo, tope, PASO_RAM, RAM_MIN, techoDeX, posTecho, clampTecho, prevision, cuando, TECHO_MIN, TECHO_MAX };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) { if (typeof window !== "undefined") root.SBN_CONC_PURO = API; return; }

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
  const S = { nodo: null, d: null, local: null, tarea: null, error: "", timers: {}, guardando: 0, pide: null, el: {}, arrastrando: new Set() };

  const pct = (v, max) => `${max > 0 ? Math.max(0, Math.min(100, (v / max) * 100)) : 0}%`;

  // Cada control es una fila de «El hilo» (directo-hilo.css): la cifra a la izquierda y, encima de la
  // línea, qué es y cuánto se le pone; el punto se arrastra igual que en el reparto de arriba.
  function punto(nombre, etiqueta, hueco) {
    return h("span", { class: `hilo-punto${hueco ? " libre" : ""}`, role: "slider", tabindex: "0", "data-asa": nombre, "aria-label": etiqueta, "aria-valuemin": "0", "aria-valuemax": "0", "aria-valuenow": "0" });
  }
  function fila(clave, titulo, puntos) {
    const cifra = h("span", { class: "hilo-n" }), n = h("b", { class: "dxc-n" });
    const cupo = h("i", { class: "hilo-cupo" }), gasto = h("i", { class: "hilo-gasto" });
    const linea = h("div", { class: `hilo-l${puntos.length ? " mueve" : ""}` }, cupo, gasto, ...puntos);
    const extra = h("p", { class: "dxc-prev", role: "status", "aria-live": "polite", hidden: true });
    const li = h("li", { class: "hilo-f", "data-c": clave, style: "--c:var(--accent)" }, cifra,
      h("div", { class: "hilo-c" }, h("div", { class: "hilo-nom" }, h("span", {}, titulo), n), linea, extra));
    return { li, cifra, n, cupo, gasto, linea, extra };
  }

  function armar() {
    const aMin = punto("min", "Tareas a la vez: mínimo", true), aMax = punto("max", "Tareas a la vez: máximo");
    const aRam = punto("ram", "RAM que quiero liberar, en GB");
    const aTecho = punto("techo", "Techo de la semana, en % del uso semanal");
    const t = fila(/*id*/"tareas", "Tareas a la vez", [aMin, aMax]);
    const r = fila("ram", "RAM que quiero liberar", [aRam]);
    const k = fila("techo", "Techo de la semana", [aTecho]);
    const g = fila("gpu", "Memoria de la GPU", []);
    const estado = h("p", { class: "dxc-estado", role: "status", "aria-live": "polite" });
    // Plegado de fábrica (en el móvil, lo de debajo tiene que asomar); se recuerda en el dispositivo.
    const ls = h("ul", { class: "hilo-ls" }, t.li, r.li, g.li, k.li);
    const mas = h("button", { class: "hilo-mas", type: "button", "aria-label": "Tu equipo: ver o esconder sus límites", "aria-controls": "dxc-filas" });
    ls.id = "dxc-filas";
    const ayuda = h("p", {}, "Arrastra el punto para cambiar cada límite.");
    const plegar = (abierto) => { ls.hidden = ayuda.hidden = !abierto; mas.textContent = abierto ? "Ver menos" : "Ver más"; mas.setAttribute("aria-expanded", String(abierto)); };
    mas.addEventListener("click", () => { const abrir = ls.hidden; plegar(abrir); try { root.localStorage.setItem("sb-dxc-abierta", abrir ? "1" : "0"); } catch (_) { /* nada */ } });
    let guardado = null;
    try { guardado = root.localStorage.getItem("sb-dxc-abierta"); } catch (_) { /* nada */ }
    plegar(guardado === "1");
    S.el = { aMin, aMax, aRam, aTecho, t, r, k, g, estado };
    const nodo = h("section", { class: "hilo dxc", "aria-label": "Tareas a la vez, RAM y techo de la semana", hidden: true },
      h("header", { class: "hilo-cab" }, h("div", { class: "hilo-tit" }, h("h2", {}, "Tu equipo"), mas), ayuda),
      ls, estado);
    arrastrar(t.linea, /*id*/"tareas");
    arrastrar(r.linea, "ram");
    arrastrar(k.linea, "techo");
    nodo.addEventListener("keydown", alTeclado);
    return nodo;
  }

  const hayPendiente = (l) => !!(l && (l.tareas || l.techo !== undefined || (l.liberar !== undefined && l.liberar !== null)));
  function m() { return modelo(S.d, S.local); }
  const actual = () => ({ min: m().min, media: m().media, max: m().max });

  const cifraDe = (valor, unidad) => (unidad ? [valor, h("small", {}, unidad)] : [valor]);

  function pintar() {
    const x = m();
    const { nodo } = S;
    if (!x) { nodo.hidden = true; return; }
    nodo.hidden = false;
    const e = S.el;
    // tareas a la vez
    for (const [el, v, texto] of [[e.aMin, x.min, `mínimo ${x.min} tareas a la vez`], [e.aMax, x.max, `máximo ${x.max} tareas a la vez`]]) {
      el.style.left = pct(v, x.escala);
      el.setAttribute("aria-valuenow", String(v));
      el.setAttribute("aria-valuetext", texto);
    }
    e.aMin.setAttribute("aria-valuemax", String(x.max));
    e.aMax.setAttribute("aria-valuemin", String(Math.max(1, x.min)));
    e.aMax.setAttribute("aria-valuemax", String(x.escala));
    e.t.cifra.replaceChildren(...cifraDe(String(x.enMarcha)));
    e.t.cupo.style.width = pct(x.max, x.escala);
    e.t.gasto.style.width = pct(x.enMarcha, x.escala);
    // Sin mínimo puesto, un cero no se entiende: no sale.
    e.t.n.textContent = x.min > 0 ? /*tr*/`mín ${x.min} · máx ${x.max}` : /*tr*/`máx ${x.max}`;
    // RAM
    const hayRam = x.total !== null && x.liberar !== null;
    e.r.li.hidden = !hayRam;
    if (hayRam) {
      e.aRam.style.left = pct(x.liberar, x.total);
      e.aRam.setAttribute("aria-valuemin", "0");
      e.aRam.setAttribute("aria-valuemax", String(x.tope));
      e.aRam.setAttribute("aria-valuenow", String(x.liberar));
      e.aRam.setAttribute("aria-valuetext", `${gb(x.liberar)} para ti; el lanzador usa hasta ${gb(ramMaxDe(x.total, x.liberar))}`);
      e.r.cifra.replaceChildren(...cifraDe(x.usada === null ? "?" : String(Math.round(x.usada)), " GB"));
      e.r.cupo.style.width = pct(x.liberar, x.total);
      e.r.n.textContent = /*tr*/`${gb(x.liberar)} de ${gb(x.total)}`;
    }
    // memoria de la GPU: solo se mira
    const hayGpu = x.gpuTotal !== null && x.gpuTotal > 0;
    e.g.li.hidden = !hayGpu;
    if (hayGpu) {
      e.g.cifra.replaceChildren(...cifraDe(x.gpuUsada === null ? "?" : String(Math.round(x.gpuUsada)), " GB"));
      e.g.gasto.style.width = pct(x.gpuUsada || 0, x.gpuTotal);
      e.g.n.textContent = /*tr*/`de ${gb(x.gpuTotal)}`;
    }
    // techo de la semana
    const hayTecho = x.techo !== null;
    e.k.li.hidden = !hayTecho;
    if (hayTecho) {
      e.aTecho.style.left = posTecho(x.techo);
      e.aTecho.setAttribute("aria-valuemin", String(TECHO_MIN));
      e.aTecho.setAttribute("aria-valuemax", String(TECHO_MAX));
      e.aTecho.setAttribute("aria-valuenow", String(x.techo));
      e.aTecho.setAttribute("aria-valuetext", `${x.techo} % de la semana${x.uso === null ? "" : /*tr*/`; uso actual ${x.uso} %`}`);
      e.k.cifra.replaceChildren(...cifraDe(x.uso === null ? "?" : String(x.uso), /*tr*/" %"));
      e.k.cupo.style.width = posTecho(x.techo);
      // El uso, en la misma escala que el punto.
      e.k.gasto.style.width = x.uso === null ? "0" : posTecho(x.uso);
      e.k.n.textContent = /*tr*/`${x.techo} %`;
      e.k.extra.textContent = x.prevision ? x.prevision.texto : "";
      e.k.extra.hidden = !x.prevision;
      e.k.extra.classList.toggle("rojo", !!x.prevision && x.prevision.tipo === "techo");
    }
    // Lo que se ve sin confirmar el servidor se marca: solo es «guardado» cuando contesta.
    nodo.classList.toggle("pendiente", hayPendiente(S.local) || S.guardando > 0);
    const linea = S.error ? `No se pudo guardar: ${S.error}` : x.estado;
    e.estado.textContent = linea || "";
    e.estado.hidden = !linea;
    e.estado.classList.toggle("rojo", !!linea);
  }

  // --- arrastrar y teclado -----------------------------------------------------------------------
  function alMover(tipo, ev, caja, asa) {
    const r = caja.getBoundingClientRect(), x = m();
    if (tipo === "tareas") {
      const v = valorDeX(ev.clientX, r.left, r.width, x.escala, 1);
      S.local = { ...(S.local || {}), tareas: mover(asa, v, actual(), x.escala) };
      return;
    }
    if (tipo === "techo") {
      S.local = { ...(S.local || {}), techo: techoDeX(ev.clientX, r.left, r.width) };
      return;
    }
    const v = Math.min(x.tope, valorDeX(ev.clientX, r.left, r.width, x.total, PASO_RAM));
    S.local = { ...(S.local || {}), liberar: v };
  }
  function arrastrar(caja, tipo) {
    // Se coge por el punto; un toque sin mover no cambia ni guarda nada.
    let asaViva = null, x0 = 0, movido = false, juntos = false;
    // Terminar un arrastre, lo suelte la persona o se pierda la captura (si un repintado mueve el nodo,
    // el navegador la quita sin `pointerup`): en los dos casos se guarda lo que lleva.
    const terminar = () => {
      if (asaViva === null) return;
      asaViva = null;
      S.arrastrando.delete(tipo);
      if (movido) guardar(tipo);
    };
    caja.addEventListener("pointerdown", (ev) => {
      // Solo desde el punto: tocar la línea al desplazar la página no puede cambiar nada.
      const el = ev.target.closest(".hilo-punto");
      if (!el || (ev.button !== undefined && ev.button !== 0) || !m()) return;
      ev.preventDefault();
      caja.setPointerCapture(ev.pointerId);
      asaViva = el.dataset.asa; x0 = ev.clientX; movido = false;
      juntos = tipo === "tareas" && m().min === m().max;
      S.arrastrando.add(tipo);
      el.focus({ preventScroll: true });
    });
    caja.addEventListener("pointermove", (ev) => {
      if (asaViva === null || !caja.hasPointerCapture(ev.pointerId)) return;
      if (!movido && Math.abs(ev.clientX - x0) < 3) return;
      // Con los dos puntos en el mismo sitio, decide hacia dónde se tira.
      if (!movido && juntos) asaViva = ev.clientX < x0 ? "min" : "max";
      movido = true;
      alMover(tipo, ev, caja, asaViva);
      pintar();
    });
    const soltar = (ev) => {
      if (caja.hasPointerCapture(ev.pointerId)) caja.releasePointerCapture(ev.pointerId);
      terminar();
    };
    caja.addEventListener("pointerup", soltar);
    caja.addEventListener("pointercancel", soltar);
    caja.addEventListener("lostpointercapture", terminar);
  }
  function alTeclado(ev) {
    const a = ev.target.closest && ev.target.closest("[data-asa]");
    if (!a || !m()) return;
    const x = m(), nombre = a.dataset.asa;
    let nuevo;
    if (nombre === "techo") {
      nuevo = pasoTeclado(ev.key, x.techo, TECHO_MIN, TECHO_MAX, 1);
      if (nuevo === null) return;
      S.local = { ...(S.local || {}), techo: nuevo };
    } else if (nombre === "ram") {
      nuevo = pasoTeclado(ev.key, x.liberar, 0, x.tope, 1);
      if (nuevo === null) return;
      S.local = { ...(S.local || {}), liberar: nuevo };
    } else {
      const [lo, hi] = nombre === "min" ? [0, x.max] : [Math.max(1, x.min), x.escala];
      nuevo = pasoTeclado(ev.key, x[nombre], lo, hi, 1);
      if (nuevo === null) return;
      S.local = { ...(S.local || {}), tareas: mover(nombre, nuevo, actual(), x.escala) };
    }
    ev.preventDefault();
    pintar();
    guardar(nombre === "ram" || nombre === "techo" ? nombre : /*id*/"tareas");
  }

  // --- guardar (con antirrebote) y pedir ---------------------------------------------------------
  function guardar(tipo) {
    clearTimeout(S.timers[tipo]);
    S.timers[tipo] = setTimeout(() => enviar(tipo), RETARDO_MS);
  }
  async function enviar(tipo) {
    const x = m(), l = S.local;
    if (!x || !l) return;
    const clave = tipo === "ram" ? "liberar" : tipo === "techo" ? "techo" : /*id*/"tareas";
    const cuerpo = tipo === "ram" ? (l.liberar === undefined ? null : { ramMaxGb: ramMaxDe(x.total, l.liberar) })
      : tipo === "techo" ? (l.techo === undefined ? null : { techo: l.techo / 100 })
      : (l.tareas || null);
    if (!cuerpo) return;
    S.guardando++;
    try {
      const d = await api("/api/concurrencia", { metodo: "PUT", cuerpo });
      S.d = d; S.error = "";
      delete S.local[clave];
    } catch (e) {
      S.error = e && e.message ? e.message : "sin conexión";
      delete S.local[clave]; // vuelve a lo guardado
    } finally { S.guardando--; }
    pintar();
  }
  async function recargar() {
    if (S.pide) return S.pide;
    return (S.pide = (async () => {
      try {
        const d = await api("/api/concurrencia");
        // Con algo a medio arrastrar o sin guardar no se pisa lo que la persona tiene en las manos.
        if (S.local && (S.local.tareas || S.local.liberar !== undefined || S.local.techo !== undefined)) return;
        if (JSON.stringify(d) !== JSON.stringify(S.d)) { S.d = d; if (S.nodo) pintar(); }
      } catch (_) { /* sin dato nuevo: se queda lo que había */ } finally { S.pide = null; }
    })());
  }

  // Lo llama la sección de «En directo» (`BandejaExt.seccion`) tras cada repintado de la vista: el nodo es persistente, así que repintar
  // la vista no borra lo que la persona está moviendo.
  function montar(hueco) {
    if (!hueco) return;
    if (!S.nodo) S.nodo = armar();
    if (S.nodo.parentNode !== hueco) hueco.replaceChildren(S.nodo);
    pintar();
    if (!S.d) recargar();
    if (!S.timer) S.timer = setInterval(() => { if (S.nodo && S.nodo.isConnected) recargar(); }, 30000);
  }

  // `arrastrando`: la vista no repinta «En directo» mientras la persona mueve un asa.
  root.SBN_CONC = { montar, recargar, arrastrando: () => S.arrastrando.size > 0, _puro: API };
  root.BandejaExt.seccion("directo", {
    id: "concurrencia",
    orden: 10, // bajo el Automode
    montar(donde) {
      if (!donde) return;
      donde.classList.add("dxc-host");
      montar(donde);
    },
    ocupado: () => S.arrastrando.size > 0, // con un asa en la mano la vista no se repinta
    refrescar: () => recargar(),
  });
})(typeof window !== "undefined" ? window : globalThis);
