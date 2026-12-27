"use strict";
// «En directo»: la franja de arriba con las tareas a la vez, la RAM y el techo de la semana.
// Tres deslizadores que guardan al soltar (PUT /api/concurrencia): (1) tareas a la vez, con dos asas
// en la misma pista, mínimo y media (0 a máximo), con una marca de cuántas hay en marcha; (2) la RAM
// que la persona quiere para ella (el lanzador usa `ramMaxGb = total - liberar`); (3) el techo de la
// semana (30-100 %), con una marca del uso actual y una línea de previsión que se recalcula mientras
// se arrastra. El máximo y la GPU no llevan control aquí. Si se baja del mínimo, una línea dice por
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
  const RETARDO_MS = 450;
  const TECHO_MIN = 30, TECHO_MAX = 100; // % de la semana que se deja gastar

  // Mueve el asa `asa` («min» o «media») a `v` sin que el mínimo pase de la media.
  function mover(asa, v, a, max) {
    const n = Math.max(0, Math.min(max, Math.round(v)));
    return asa === "min" ? { min: Math.min(n, a.media), media: a.media } : { min: a.min, media: Math.max(n, a.min) };
  }
  // El asa más cercana al valor `v`; en empate, la de la media si está por encima (así se puede
  // tirar de las dos aunque estén juntas).
  function asaCercana(v, a) {
    const dm = Math.abs(v - a.min), dd = Math.abs(v - a.media);
    if (dm === dd) return v >= a.media ? "media" : "min";
    return dm < dd ? "min" : "media";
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
    const tareas = { min: num(a.min) ?? 0, media: num(a.media) ?? 0 };
    const total = num(ah.ramTotalGb);
    const liberar = total === null || num(a.ramMaxGb) === null ? null : liberarDe(total, a.ramMaxGb);
    return {
      max, enMarcha: num(ah.enMarcha) ?? 0,
      min: local && local.tareas ? local.tareas.min : tareas.min,
      media: local && local.tareas ? local.tareas.media : tareas.media,
      gpuTotal: num(ah.gpuTotalGb), gpuUsada: num(ah.gpuUsadaGb),
      total, usada: num(ah.ramUsadaGb), tope: total === null ? 0 : tope(total),
      liberar: local && local.liberar !== undefined && local.liberar !== null ? local.liberar : liberar,
      estado: textoEstado(d.estado),
      techo: num(a.techo) === null ? null : (local && local.techo !== undefined ? local.techo : clampTecho(pctDe(a.techo))),
      uso: num(d.uso && d.uso.u) === null ? null : pctDe(d.uso.u),
      prevision: num(a.techo) === null ? null : prevision(d.uso, local && local.techo !== undefined ? local.techo : clampTecho(pctDe(a.techo))),
    };
  }

  // Los tres medidores de la línea plegada: {id, nombre, valor, de, unidad, pct}; sin dato, el medidor no sale.
  function medidores(x) {
    const p = (v, max) => (max > 0 ? Math.max(0, Math.min(100, Math.round((v / max) * 100))) : 0);
    const out = [{ id: "tareas", nombre: "A la vez", valor: String(x.enMarcha), de: String(x.media || x.max), unidad: "", pct: p(x.enMarcha, x.media || x.max) }];
    if (x.usada !== null && x.total !== null) out.push({ id: "ram", nombre: "RAM", valor: String(Math.round(x.usada)), de: String(Math.round(x.total)), unidad: " GB", pct: p(x.usada, x.total) });
    if (x.gpuUsada !== null && x.gpuTotal) out.push({ id: "gpu", nombre: "GPU", valor: String(Math.round(x.gpuUsada)), de: String(Math.round(x.gpuTotal)), unidad: " GB", pct: p(x.gpuUsada, x.gpuTotal) });
    if (x.uso !== null && x.techo !== null) out.push({ id: "semana", nombre: "Semana", valor: String(x.uso), de: String(x.techo), unidad: /*tr*/" %", pct: p(x.uso, x.techo) });
    return out;
  }

  const API = { medidores, r1, gb, mover, asaCercana, valorDeX, pasoTeclado, liberarDe, ramMaxDe, textoEstado, modelo, tope, PASO_RAM, RAM_MIN, techoDeX, posTecho, clampTecho, prevision, cuando, TECHO_MIN, TECHO_MAX };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) { if (typeof window !== "undefined") root.SBN_CONC_PURO = API; return; }

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
  const S = { nodo: null, d: null, local: null, tarea: null, error: "", timers: {}, guardando: 0, pide: null, el: {}, arrastrando: new Set() };

  const ABIERTA_KEY = "sb-dxc-abierta";
  const lsGet = (k) => { try { return root.localStorage.getItem(k); } catch (_) { return null; } };
  const lsSet = (k, v) => { try { root.localStorage.setItem(k, v); } catch (_) { /* nada */ } };

  const pct = (v, max) => `${max > 0 ? Math.max(0, Math.min(100, (v / max) * 100)) : 0}%`;

  function pista(clase, asas) {
    const marca = h("span", { class: "dxc-marca", "aria-hidden": "true" });
    const relleno = h("span", { class: "dxc-relleno", "aria-hidden": "true" });
    const caja = h("div", { class: `dxc-pista ${clase}` }, h("span", { class: "dxc-riel", "aria-hidden": "true" }), relleno, marca, ...asas);
    return { caja, marca, relleno };
  }
  function asa(nombre, etiqueta) {
    return h("div", { class: "dxc-asa", role: "slider", tabindex: "0", "data-asa": nombre, "aria-label": etiqueta, "aria-valuemin": "0", "aria-valuemax": "0", "aria-valuenow": "0" });
  }

  function armar() {
    const aMin = asa("min", "Tareas a la vez: mínimo"), aMedia = asa("media", "Tareas a la vez: media");
    const aRam = asa("ram", "RAM que quiero liberar, en GB");
    const aTecho = asa("techo", "Techo de la semana, en % del uso semanal");
    const t = pista("dxc-p-tareas", [aMin, aMedia]);
    const r = pista("dxc-p-ram", [aRam]);
    const k = pista("dxc-p-techo", [aTecho]);
    const marcaTxt = h("span", { class: "dxc-marca-txt", "aria-hidden": "true" });
    k.caja.append(marcaTxt);
    const nTareas = h("span", { class: "dxc-n" }), nRam = h("span", { class: "dxc-n" }), nTecho = h("span", { class: "dxc-n" });
    const prev = h("p", { class: "dxc-prev", role: "status", "aria-live": "polite" });
    const estado = h("p", { class: "dxc-estado", role: "status", "aria-live": "polite" });
    const mem = h("div", { class: "dxc-mem", hidden: true });
    S.el = { aMin, aMedia, aRam, aTecho, t, r, k, marcaTxt, nTareas, nRam, nTecho, prev, estado, mem, meds: h("span", { class: "dxc-meds" }), proy: h("div", { class: "dxc-proy" }) };
    const fold = h("details", { class: "dxc-fold" },
      h("summary", { "aria-label": "Tareas a la vez, RAM y techo de la semana: ver y cambiar" }, S.el.meds,
        h("span", { class: "dx-conf" }, h("span", { class: "dx-conf-no" }, "Configurar"), h("span", { class: "dx-conf-si" }, "Cerrar"))),
      h("div", { class: "dxc-cuerpo" },
        mem,
        h("div", { class: "dxc-fila" },
          h("div", { class: "dxc-c" }, h("div", { class: "dxc-r" }, h("span", { class: "dxc-t" }, "Tareas a la vez"), nTareas), t.caja),
          h("div", { class: "dxc-c", "data-c": "ram" }, h("div", { class: "dxc-r" }, h("span", { class: "dxc-t" }, "RAM que quiero liberar"), nRam), r.caja),
          h("div", { class: "dxc-c", "data-c": "techo" }, h("div", { class: "dxc-r" }, h("span", { class: "dxc-t" }, "Techo de la semana"), nTecho), k.caja, prev)),
        S.el.proy));
    fold.open = lsGet(ABIERTA_KEY) === "1";
    fold.addEventListener("toggle", () => lsSet(ABIERTA_KEY, fold.open ? "1" : "0"));
    const nodo = h("div", { class: "dxc", role: "group", "aria-label": "Tareas a la vez, RAM y techo de la semana", hidden: true }, fold, estado);
    arrastrar(t.caja, /*id*/"tareas");
    arrastrar(r.caja, "ram");
    arrastrar(k.caja, "techo");
    nodo.addEventListener("keydown", alTeclado);
    return nodo;
  }

  const hayPendiente = (l) => !!(l && (l.tareas || l.techo !== undefined || (l.liberar !== undefined && l.liberar !== null)));
  function m() { return modelo(S.d, S.local); }
  const actual = () => ({ min: m().min, media: m().media });

  function pintarMemoria(caja, x) {
    const partes = [["RAM", x.usada, x.total, "m-ram"], ["GPU", x.gpuUsada, x.gpuTotal, "m-gpu"]].filter((p) => p[2] !== null && p[2] > 0);
    caja.hidden = !partes.length;
    if (!partes.length) return;
    const total = partes.reduce((n, p) => n + p[2], 0);
    const usado = partes.reduce((n, p) => n + (p[1] || 0), 0);
    caja.replaceChildren(
      h("div", { class: "dxc-r" }, h("span", { class: "dxc-t" }, "Memoria del equipo"), h("span", { class: "dxc-n" }, h("b", {}, gb(usado)), ` usados de ${gb(total)}`)),
      h("div", { class: "dxc-mb", role: "img", "aria-label": partes.map((p) => `${p[0]} ${p[1] === null ? "?" : gb(p[1])} de ${gb(p[2])}`).join("; ") },
        ...partes.map((p) => h("span", { class: `dxc-ms ${p[3]}`, style: `flex:${p[2]}` }, h("i", { style: `width:${pct(p[1] || 0, p[2])}` })))),
      h("div", { class: "dxc-ml" }, ...partes.map((p) => h("span", { class: p[3] }, h("b", {}, p[0]), ` ${p[1] === null ? "?" : gb(p[1])} / ${gb(p[2])}`))));
  }

  function pintar() {
    const x = m();
    const { nodo } = S;
    if (!x) { nodo.hidden = true; return; }
    nodo.hidden = false;
    const e = S.el;
    e.meds.replaceChildren(...medidores(x).map((d) => h("span", { class: "dxc-med", "data-m": d.id },
      h("span", { class: "dxc-med-n" }, d.nombre), h("span", { class: "dxc-med-v" }, h("b", {}, d.valor), `/${d.de}${d.unidad}`),
      h("span", { class: "dxc-med-b", "aria-hidden": "true" }, h("i", { style: `width:${d.pct}%` })))));
    // tareas a la vez
    for (const [el, v, texto] of [[e.aMin, x.min, `mínimo ${x.min} tareas a la vez`], [e.aMedia, x.media, `media ${x.media} tareas a la vez`]]) {
      el.style.left = pct(v, x.max);
      el.setAttribute("aria-valuemax", String(x.max));
      el.setAttribute("aria-valuenow", String(v));
      el.setAttribute("aria-valuetext", texto);
    }
    e.aMin.setAttribute("aria-valuemax", String(x.media));
    e.aMedia.setAttribute("aria-valuemin", String(x.min));
    e.t.relleno.style.left = pct(x.min, x.max);
    e.t.relleno.style.width = `${Math.max(0, ((x.media - x.min) / Math.max(1, x.max)) * 100)}%`;
    e.t.marca.style.left = pct(Math.min(x.enMarcha, x.max), x.max);
    e.t.marca.title = `${x.enMarcha} en marcha ahora`;
    // Sin mínimo ni media puestos, dos ceros junto a lo que hay en marcha no se entienden: no salen.
    const puestos = x.media > 0 ? [`mín `, h("b", {}, String(x.min)), /*tr*/` · media `, h("b", {}, String(x.media)), ` · `] : [];
    e.nTareas.replaceChildren(...puestos, /*tr*/`ahora `, h("b", {}, String(x.enMarcha)), /*tr*/` · tope `, h("b", {}, String(x.max)));
    // Memoria del equipo: RAM y memoria de la GPU (el PC nuevo reparte sus 128 GB a medias) en una sola barra.
    pintarMemoria(e.mem, x);
    // RAM
    const hayRam = x.total !== null && x.liberar !== null;
    e.r.caja.parentNode.hidden = !hayRam;
    if (hayRam) {
      e.aRam.style.left = pct(x.liberar, x.total);
      e.aRam.setAttribute("aria-valuemin", "0");
      e.aRam.setAttribute("aria-valuemax", String(x.tope));
      e.aRam.setAttribute("aria-valuenow", String(x.liberar));
      e.aRam.setAttribute("aria-valuetext", `${gb(x.liberar)} para ti; el lanzador usa hasta ${gb(ramMaxDe(x.total, x.liberar))}`);
      e.r.relleno.style.left = "0";
      e.r.relleno.style.width = pct(x.liberar, x.total);
      if (x.usada !== null) { e.r.marca.style.left = pct(x.total - x.usada, x.total); e.r.marca.title = `${gb(x.usada)} usados de ${gb(x.total)}`; e.r.marca.hidden = false; } else e.r.marca.hidden = true;
      e.nRam.replaceChildren(h("b", {}, gb(x.liberar)), ` · usada ${x.usada === null ? "?" : gb(x.usada)} de ${gb(x.total)}`);
    }
    // techo de la semana
    const hayTecho = x.techo !== null;
    e.k.caja.parentNode.hidden = !hayTecho;
    if (hayTecho) {
      e.aTecho.style.left = posTecho(x.techo);
      e.aTecho.setAttribute("aria-valuemin", String(TECHO_MIN));
      e.aTecho.setAttribute("aria-valuemax", String(TECHO_MAX));
      e.aTecho.setAttribute("aria-valuenow", String(x.techo));
      e.aTecho.setAttribute("aria-valuetext", `${x.techo} % de la semana${x.uso === null ? "" : /*tr*/`; uso actual ${x.uso} %`}`);
      e.k.relleno.style.left = "0";
      e.k.relleno.style.width = posTecho(x.techo);
      const hayUso = x.uso !== null;
      e.k.marca.hidden = !hayUso;
      e.marcaTxt.hidden = !hayUso;
      if (hayUso) {
        e.k.marca.style.left = e.marcaTxt.style.left = posTecho(Math.max(TECHO_MIN, Math.min(TECHO_MAX, x.uso)));
        e.k.marca.title = /*tr*/`uso actual ${x.uso} %`;
        e.marcaTxt.textContent = /*tr*/`uso actual ${x.uso} %`;
        // La etiqueta no se sale de la pista: pegada a la izquierda cerca del 30 %, a la derecha cerca del 100 %.
        const pos = ((Math.max(TECHO_MIN, Math.min(TECHO_MAX, x.uso)) - TECHO_MIN) / (TECHO_MAX - TECHO_MIN)) * 100;
        e.marcaTxt.classList.toggle("izq", pos < 18);
        e.marcaTxt.classList.toggle("der", pos > 82);
      }
      e.nTecho.replaceChildren(h("b", {}, /*tr*/`${x.techo} %`), x.uso === null ? "" : /*tr*/` · uso ${x.uso} %`);
      e.prev.textContent = x.prevision ? x.prevision.texto : "";
      e.prev.hidden = !x.prevision;
      e.prev.classList.toggle("rojo", !!x.prevision && x.prevision.tipo === "techo");
    }
    // Lo que se ve sin confirmar el servidor se marca: solo es «guardado» cuando contesta.
    nodo.classList.toggle("pendiente", hayPendiente(S.local) || S.guardando > 0);
    const linea = S.error ? `No se pudo guardar: ${S.error}` : x.estado;
    e.estado.textContent = linea || "";
    e.estado.hidden = !linea;
    e.estado.classList.toggle("rojo", !!linea);
  }

  // --- arrastrar y teclado -----------------------------------------------------------------------
  function alMover(tipo, ev, caja, asaPrev) {
    const r = caja.getBoundingClientRect(), x = m();
    if (tipo === "tareas") {
      const v = valorDeX(ev.clientX, r.left, r.width, x.max, 1);
      const a = asaPrev || asaCercana(v, actual());
      S.local = { ...(S.local || {}), tareas: mover(a, v, actual(), x.max) };
      return a;
    }
    if (tipo === "techo") {
      S.local = { ...(S.local || {}), techo: techoDeX(ev.clientX, r.left, r.width) };
      return "techo";
    }
    const v = Math.min(x.tope, valorDeX(ev.clientX, r.left, r.width, x.total, PASO_RAM));
    S.local = { ...(S.local || {}), liberar: v };
    return "ram";
  }
  function arrastrar(caja, tipo) {
    let asaViva = null;
    // Terminar un arrastre, lo suelte la persona o se pierda la captura (si un repintado mueve el nodo,
    // el navegador la quita sin `pointerup`): en los dos casos se guarda lo que lleva.
    const terminar = () => {
      if (asaViva === null) return;
      asaViva = null;
      S.arrastrando.delete(tipo);
      guardar(tipo);
    };
    caja.addEventListener("pointerdown", (ev) => {
      if (ev.button !== undefined && ev.button !== 0) return;
      if (!m()) return;
      ev.preventDefault();
      caja.setPointerCapture(ev.pointerId);
      asaViva = alMover(tipo, ev, caja, null);
      S.arrastrando.add(tipo);
      pintar();
      const el = caja.querySelector(`[data-asa="${asaViva}"]`);
      if (el) el.focus({ preventScroll: true });
    });
    caja.addEventListener("pointermove", (ev) => {
      if (asaViva === null || !caja.hasPointerCapture(ev.pointerId)) return;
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
      const [lo, hi] = nombre === "min" ? [0, x.media] : [x.min, x.max];
      nuevo = pasoTeclado(ev.key, nombre === "min" ? x.min : x.media, lo, hi, 1);
      if (nuevo === null) return;
      S.local = { ...(S.local || {}), tareas: mover(nombre, nuevo, actual(), x.max) };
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
      : (l.tareas ? { min: l.tareas.min, media: l.tareas.media } : null);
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
    if (root.SBN_BLOQUEOS) root.SBN_BLOQUEOS.colocar();
    if (!S.d) recargar();
    if (!S.timer) S.timer = setInterval(() => { if (S.nodo && S.nodo.isConnected) recargar(); }, 30000);
  }

  // `arrastrando`: la vista no repinta «En directo» mientras la persona mueve un asa.
  root.SBN_CONC = { montar, recargar, huecoProyectos: () => S.el.proy || null, arrastrando: () => S.arrastrando.size > 0, _puro: API };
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
