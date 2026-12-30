"use strict";
// «Trabajando ahora»: los runs vivos de verdad en «En directo», no las tareas en `running` del tablero.
// Una fila por run (persona, tarea, modelo, minutos desde su última actividad) con sus subagentes debajo; si el
// lanzador está parado, la causa en una línea tranquila («techo 95 %: 28 tareas listas esperando») para que cero
// runs no parezca un fallo; y las tareas reclamadas sin nadie detrás, marcadas «sin proceso» y fuera de la cuenta.
// La primera mitad es pura (la prueba tests/test_directo_runs_js.py con Node); la segunda, DOM. Los textos que escriben los
// agentes (títulos, encargos de subagentes) se pintan con textContent y los colores pasan por colorCss.
(function (root) {
  const VISIBLES_SIN = 5; // tareas «sin proceso» que se ven de entrada; el resto, tras «Ver las N restantes»
  const VISIBLES_SIN_MOVIL = 3; // en el móvil (390 px) caben 3 filas compactas de una línea
  const NUEVAS_MAX = 3; // filas de run que emergen a la vez, escalonadas (240 ms cada una)
  const FRESCO_MIN = 15; // hasta aquí, «reciente»; hasta una hora, «quieto»; más, «parado»

  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const colorCss = (c, d = "#8f98a6") => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c || "")) ? String(c) : d);
  const plural = (n, a, b) => `${n} ${n === 1 ? a : b}`;

  // «hace 3 min», «hace 2 h», «hace 4 d»; sin dato, «sin dato».
  function hace(min) {
    const m = num(min);
    if (m === null) return "sin dato";
    if (m < 1) return "ahora mismo";
    if (m < 60) return `hace ${Math.round(m)} min`;
    const h = m / 60;
    if (h < 48) return `hace ${Math.round(h)} h`;
    return `hace ${Math.round(h / 24)} d`;
  }
  // reciente (punto lleno), quieto (medio) o parado (hueco): cuánto lleva sin escribir su log.
  function frescura(min) {
    const m = num(min);
    if (m === null) return "parado";
    return m < FRESCO_MIN ? "reciente" : m < 60 ? "quieto" : "parado";
  }
  const titular = (n) => plural(n, "tarea en marcha", "tareas en marcha");
  // Las cifras de arriba de «En directo» (`totales` del servidor); sin ellas, null.
  const totales = (v) => (v && v.totales && num(v.totales.tareas) !== null ? v.totales : null);
  const enMarcha = (v) => (totales(v) ? v.totales.tareas : ((v && v.runs) || []).length);
  // La línea que explica por qué no hay más: solo si el servidor trae un motivo.
  function textoLanzador(lz, n) {
    // El servidor ya manda la frase entera («Lanzador parado por el techo de uso (95 %): 28 tareas listas esperan…»).
    if (!lz || !lz.motivo) return n ? "" : "Ahora mismo no hay nada en marcha.";
    return `${n ? "" : /*tr*/"Nada en marcha. "}${lz.motivo}`;
  }
  const textoSub = (s) => {
    const base = s && (s.descripcion || s.actividad) ? String(s.descripcion || s.actividad) : "sin detalle";
    return `${s && s.tipo ? s.tipo : "subagente"} · ${base}`;
  };
  // tarea → {minutos, ultima} de sus runs vivos: lo que usa «En directo» para no contar como en marcha lo que no corre.
  function mapa(v) {
    if (!v || !Array.isArray(v.runs)) return null;
    const m = Object.create(null);
    v.runs.forEach((r) => { if (r && r.task) m[r.task] = { minutos: num(r.minutos), ultima: r.ultima || null }; });
    return m;
  }
  // Las listas por proyecto, si el servidor las cuenta (con las tareas automáticas del paquete); un
  // lanzador propio puede mandar ahí solo un número, que no sirve para esto
  const listasDe = (v) => {
    const l = v && v.lanzador && v.lanzador.listas;
    return l && typeof l === "object" ? l : null;
  };
  // Las paradas: primero las que están sin proceso y luego las demás
  const atascadas = (v) => [...((v && v.sinProceso) || []), ...((v && v.atascadas) || [])];
  // El botón de cada fila, según lo que la desatasca
  const BOTONES = { retomar: "Devolver a la cola", reintentar: "Reintentar", desbloquear: "Quitar el bloqueo", seguir: "Que siga", cerrar: "Cerrar" };
  // La línea del bloque plegado: «3 runs vivos · 1 atascada»; sin dato aún, nada.
  function textoResumen(v) {
    if (!v) return "";
    const n = enMarcha(v), s = atascadas(v).length;
    return `${titular(n)}${s ? ` · ${plural(s, "atascada", "atascadas")}` : ""}`;
  }
  // Cambia solo cuando cambia quién corre o qué está sin proceso (no con cada minuto que pasa): evita repintar en bucle.
  function firma(v) {
    if (!v) return "";
    return JSON.stringify([(v.runs || []).map((r) => r.run).sort(), (v.sinProceso || []).map((x) => x.id).sort(), listasDe(v), (v.atascadas || []).map((x) => x.id).sort()]);
  }

  const API = { VISIBLES_SIN, VISIBLES_SIN_MOVIL, NUEVAS_MAX, FRESCO_MIN, hace, frescura, titular, textoResumen, textoLanzador, textoSub, mapa, totales, firma, colorCss, atascadas, BOTONES };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
  const REFRESCO_MS = 30000;
  // Una petición que se queda colgada (móvil dormido, cambio de red) no puede dejar las cifras congeladas: sin tope,
  // `S.pide` no se soltaba nunca y no se volvía a pedir hasta recargar.
  const LIMITE_MS = 20000;
  const ESPERA_MAX_MS = 5000; // sin respuesta pasado esto, la vista se pinta igual (sin saber quién corre)
  const movil = () => typeof root.matchMedia === "function" && root.matchMedia("(max-width:700px)").matches;
  const S = { subs: new Set(), vistos: new Set(), nuevas: 0, nodo: null, ctx: null, datos: null, error: "", ultimo: 0, pide: null, todas: false, timer: null, firma: "", listo: false, inicio: 0, avisa: null };
  // ¿Ya se sabe quién corre? La vista espera a esto antes de pintar quién trabaja: así nunca enseña un instante las
  // tareas en `running` como si fueran gente trabajando.
  const listo = () => S.listo || (S.inicio > 0 && Date.now() - S.inicio > ESPERA_MAX_MS);

  async function cargar() {
    try {
      const r = await api("/api/directo/runs", { limiteMs: LIMITE_MS });
      S.datos = r && typeof r === "object" ? r : null; S.error = ""; S.ultimo = Date.now();
    } catch (e) { S.error = "No llega lo que está en marcha."; }
  }
  async function refrescar(forzar) {
    if (S.pide) return forzar ? S.pide.then(() => refrescar(true)) : S.pide; // lo pedido antes de un cambio no sirve
    if (!forzar && Date.now() - S.ultimo < 10000) return null;
    if (!S.inicio) S.inicio = Date.now();
    S.pide = (async () => {
      await cargar(); S.pide = null;
      const primera = !S.listo; S.listo = true;
      if (root.BandejaExt.resumen) root.BandejaExt.resumen("runs");
      if (S.nodo && S.nodo.isConnected) pintar();
      const f = firma(S.datos);
      if (primera || f !== S.firma) { S.firma = f; if (S.avisa) S.avisa(); } // quién corre cambió: el resto de la vista se rehace
    })();
    return S.pide;
  }

  const scopes = () => (S.ctx && S.ctx.scopes ? S.ctx.scopes() : []);
  const color = (id) => { const sc = scopes().find((x) => x.id === id); return sc ? colorCss(sc.color) : "#8f98a6"; };
  const nombreScope = (id) => { const sc = scopes().find((x) => x.id === id); return sc ? sc.name : id; };
  const quien = (w, sc, d) => (S.ctx && S.ctx.quien ? S.ctx.quien(w, sc) : { name: d, sigla: d });
  const hora = (iso) => { const t = Date.parse(iso || ""); return Number.isNaN(t) ? "" : new Date(t).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }); };

  // La fila común de «En directo» la pinta el paquete (`SBT.fila`), con todo escapado.
  // ¿Se puede cancelar? Solo una tarea abierta (una conversación puede colgar de una ya cerrada).
  const abierta = (id) => { const t = root.SBT && root.SBT.tarea && root.SBT.tarea(id); return !t || !["done", "cancelled"].includes(t.status || t.st); };

  function subagente(s) {
    return h("li", { class: "dxr-sub" },
      h("span", { class: "dxr-sub-t" }, textoSub(s)),
      s.modelo ? h("span", { class: "dxr-chip" }, String(s.modelo)) : null,
      s.desde ? h("span", { class: "dxr-sub-d" }, hace(Math.max(0, (Date.now() - Date.parse(s.desde)) / 60000))) : null);
  }

  function fila(r) {
    // Una fila que no estaba antes emerge desde su suelo (CSS `nueva`); como mucho 3 a la vez, escalonadas.
    const nueva = !S.vistos.has(r.run) && S.nuevas < NUEVAS_MAX;
    const orden = nueva ? S.nuevas++ : 0;
    S.vistos.add(r.run);
    const p = quien(r.owner, r.s, r.persona || "Claude");
    const subs = Array.isArray(r.subagentes) ? r.subagentes : [];
    const ver = S.subs.has(r.run);
    const linea = [p.name || r.persona, r.modelo || "sin modelo", hace(r.minutos), r.lanzador ? "" : /*tr*/"a mano"].filter(Boolean).join(" · ");
    const mas = subs.length ? h("button", { class: "dxr-mas-sub", type: "button", "data-dxr": "subs", "data-run": r.run, "aria-expanded": String(ver) }, `+${plural(subs.length, "ayudante", "ayudantes")}`) : null;
    const nodo = root.SBT.fila({ lista: "runs", id: r.task || "", titulo: r.titulo || r.task || "Conversación", color: color(r.s), nombre: nombreScope(r.s), icono: "running", linea, mas, cancela: !!r.task && abierta(r.task), corre: true });
    if (ver && subs.length) nodo.append(h("ul", { class: "dxr-subs", "aria-label": `Ayudantes de ${r.task || "la conversación"}` }, ...subs.map(subagente)));
    return h("li", { class: `dxr-fila${nueva ? " nueva" : ""}`, style: nueva ? `--i:${orden}` : "", "data-run": r.run }, nodo);
  }

  function filaSin(x) {
    const p = quien(x.quien, x.s, x.quien);
    const boton = BOTONES[x.accion];
    return h("li", { class: "dxr-fila sin", "data-id": x.id },
      root.SBT.fila({ lista: "sin", id: x.id, titulo: x.titulo || x.id, color: color(x.s), nombre: nombreScope(x.s), icono: "pending",
        linea: p.name || x.quien, cancela: abierta(x.id) }),
      h("div", { class: "dxr-atasco" },
        h("p", { class: "dxr-porque" }, x.porque || "Sin proceso"),
        boton ? h("button", { class: "btn sm", type: "button", "data-dxr": "desatascar", "data-id": x.id, "data-accion": x.accion, "data-v": String(x.version) }, boton) : null));
  }

  function pintar() {
    if (!S.nodo) return;
    const n = S.nodo, d = S.datos;
    S.nuevas = 0;
    const cab = h("div", { class: "dxr-cab" }, h("h2", { class: "dxr-h" }, "Trabajando ahora"));
    if (!d) {
      n.replaceChildren(cab, h("div", { class: S.error ? "dxr-vacio" : "loading local" }, S.error || "Cargando…"), S.error ? h("button", { class: "btn sm", type: "button", "data-dxr": "reintentar" }, "Reintentar") : null);
      return;
    }
    const runs = Array.isArray(d.runs) ? d.runs : [], sin = atascadas(d);
    const hijos = [cab, h("p", { class: "dxr-cifra" }, h("b", {}, String(enMarcha(d))), h("span", {}, enMarcha(d) === 1 ? "tarea en marcha" : "tareas en marcha"))];
    const lz = textoLanzador(d.lanzador, runs.length);
    if (lz) hijos.push(h("p", { class: "dxr-lz", role: "status" }, lz));
    if (S.error) hijos.push(h("p", { class: "dxr-err", role: "status" }, S.error, " ", h("button", { class: "btn sm", type: "button", "data-dxr": "reintentar" }, "Reintentar")));
    if (runs.length) hijos.push(h("ol", { class: "dxr-lista" }, ...runs.map(fila)));
    if (sin.length) {
      const vis = movil() ? VISIBLES_SIN_MOVIL : VISIBLES_SIN;
      const verTodas = S.todas || sin.length <= vis + 1;
      const vistas = verTodas ? sin : sin.slice(0, vis);
      hijos.push(h("div", { class: "dxr-sinh", id: "dx-sinproc" },
        h("h3", { class: "dxr-h3" }, `Atascadas · ${sin.length}`),
        h("p", { class: "dxr-nota" }, "No van a avanzar solas. Cada una dice por qué.")),
      h("ol", { class: "dxr-lista" }, ...vistas.map(filaSin)));
      if (!verTodas) hijos.push(h("button", { class: "btn sm dxr-mas", type: "button", "data-dxr": "todas" }, `Ver las ${sin.length - vis} restantes`));
      else if (S.todas && sin.length > vis + 1) hijos.push(h("button", { class: "btn sm dxr-mas", type: "button", "data-dxr": "pocas" }, "Ver solo las primeras"));
    }
    n.replaceChildren(...hijos.filter(Boolean));
  }

  function alClic(ev) {
    const b = ev.target.closest("[data-dxr]");
    if (!b) return;
    const a = b.dataset.dxr;
    if (a === "todas") { S.todas = true; pintar(); }
    else if (a === "pocas") { S.todas = false; pintar(); }
    else if (a === "reintentar") refrescar(true);
    else if (a === "desatascar") desatascar(b);
    else if (a === "subs") {
      const id = b.dataset.run;
      if (!S.subs.delete(id)) S.subs.add(id);
      pintar();
      const n = S.nodo.querySelector(`.dxr-mas-sub[data-run="${CSS.escape(id)}"]`);
      if (n) n.focus({ preventScroll: true });
    }
  }

  async function desatascar(b) {
    b.disabled = true;
    const { id, accion, v } = b.dataset;
    const url = `/api/directo/atascos/${encodeURIComponent(id)}`;
    const r = await guardar(url, { accion, if_version: Number(v) });
    // Cerrar no deja fila a la que volver: el aviso trae «Deshacer»
    if (accion === "cerrar" && r) root.SBN_CANCELAR.toastDeshacer(/*tr*/`${id} cerrada`, () => guardar(`${url}/deshacer`, { antes: r.antes, if_version: r.version }));
  }

  // Manda el cambio, repinta y dice si falló; devuelve la respuesta, o null.
  async function guardar(url, cuerpo) {
    let r = null, fallo = "";
    try { r = await api(url, { metodo: "POST", cuerpo }); }
    catch (e) { fallo = e && e.status === 0 ? "Sin conexión: no se ha guardado." : (e && e.message) || "No se ha guardado."; }
    await refrescar(true);
    if (fallo) { S.error = fallo; pintar(); }
    return r;
  }

  // Lo llama la sección de «En directo» (`BandejaExt.seccion`) tras cada repintado de la vista: el nodo persiste; los datos se piden como mucho cada 10 s.
  function montar(hueco, ctx) {
    if (!hueco) return;
    S.ctx = ctx;
    if (!S.nodo) { S.nodo = h("section", { class: "dxr", "aria-label": "En marcha ahora" }); S.nodo.addEventListener("click", alClic); }
    if (S.nodo.parentNode !== hueco) hueco.replaceChildren(S.nodo);
    pintar();
    refrescar(false);
    if (!S.timer) S.timer = setInterval(() => { if (S.nodo && S.nodo.isConnected) refrescar(true); }, REFRESCO_MS);
  }
  root.SBN_RUNS = { montar, recargar: () => refrescar(true), listo, mapa: () => mapa(S.datos), alCambiar: (fn) => { S.avisa = fn; }, _puro: API };
  // La vista del núcleo da el contexto (`ctx`): las empresas con su color y quién es cada persona. Cómo llamar a
  // «yo» lo puede decir el servidor (`datos.yo`); sin él, como en el resto de la vista.
  const ctxDe = (base) => ({
    scopes: () => (base && typeof base.scopes === "function" ? base.scopes() : []),
    quien: (w, sc) => (w === "yo" && S.datos && S.datos.yo ? { name: S.datos.yo, sigla: S.datos.yo, cos: false }
      : base && typeof base.quien === "function" ? base.quien(w, sc) : { name: String(w).toUpperCase(), sigla: String(w).toUpperCase().slice(0, 3), cos: false }),
  });
  // Quién corre de verdad, para la vista de «En directo» (`BandejaExt.procesos`): sin un run vivo detrás, una tarea
  // `running` no cuenta como en marcha. La vista espera a `listo()` y se repinta cuando cambia quién corre.
  S.avisa = () => { if (root.SBT && root.SBT.vista && root.SBT.vista() === "directo") root.BandejaExt.repintar(); };
  root.BandejaExt.procesos({
    mapa: () => mapa(S.datos),
    listas: () => listasDe(S.datos),
    porque: () => (S.datos && S.datos.lanzador && S.datos.lanzador.motivo) || "",
    totales: () => totales(S.datos),
    atascadas: () => Object.fromEntries(atascadas(S.datos).map((x) => [x.id, true])),
    // La cifra «sin proceso» sale de las mismas filas que la lista
    sinProceso: () => (S.datos ? Object.fromEntries((S.datos.sinProceso || []).map((x) => [x.id, true])) : null),
    listo: () => { if (!S.inicio) refrescar(false); return listo(); }, // aún sin pedir: se pide ya
  });
  root.BandejaExt.seccion("directo", {
    id: "runs",
    orden: 26, // la primera de la lista plegada
    titulo: "Trabajando ahora",
    resumen: () => textoResumen(S.datos),
    montar(donde, ctxVista) {
      if (!donde) return;
      donde.classList.add("dxr-host");
      montar(donde, ctxDe(ctxVista));
    },
    refrescar: () => refrescar(true),
  });
})(typeof window !== "undefined" ? window : globalThis);
