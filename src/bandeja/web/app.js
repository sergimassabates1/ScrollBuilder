"use strict";
// Bandeja y chat del núcleo. Sin dependencias. Todo el texto que viene del
// tablero o de Claude se pinta con textContent (nunca HTML): lo escriben agentes y no es de fiar.
// El tablero (tablero.js) pinta la estructura y monta aquí dos nodos persistentes, Bandeja y Chat,
// para que sus repintados no borren borradores ni corten el directo.
(function () {
  const S = {
    csrf: null, dentro: false, boot: null, scopes: [], modelos: [], pesos: {}, bandeja: null, filtro: "",
    alDia: new Set(), borradores: {}, adjTarjetas: {}, npqs: {}, enviadas: {}, juzgadas: {}, enfocar: null, sucioB: true, alSoltar: new Set(), dictando: 0, dictandoSuelto: 0,
    chat: { sesiones: [], sesion: null, nueva: null, fuente: null, fuenteDe: null, borradores: {}, adjuntos: {}, turnos: new Map(), vivo: null, parar: null, scroll: 0, restauraHasta: 0, pegadoHasta: 0, ultimoAlto: 0, alFondo: true, enMenu: 0, verOcultas: false, verAuto: false, mostradas: 30, busqueda: { q: "", resultados: null, cargando: false }, respuestas: new Map(), tarjetas: new Map() },
  };
  try { S.filtro = localStorage.getItem("sb.scope") || ""; } catch (_) { /* sin almacenamiento */ }
  // La Bandeja alternativa de una extensión (`BandejaExt.bandeja`) es la vista principal; la lista de siempre queda a un toque.
  try { S.vistaB = localStorage.getItem("sb.bandeja.vista") === "lista" ? /*id*/"lista" : "alterna"; } catch (_) { S.vistaB = "alterna"; }
  try { S.chat.sesion = sessionStorage.getItem("sb-sesion") || null; } catch (_) { /* nada */ }
  try { S.detalle = localStorage.getItem("sb.detalle") === "1"; } catch (_) { S.detalle = false; }
  try { S.chat.verAuto = localStorage.getItem("sb.chat.verAuto") === "1"; } catch (_) { /* nada */ }
  const recordarSesion = (id) => { try { if (id) sessionStorage.setItem("sb-sesion", id); else sessionStorage.removeItem("sb-sesion"); } catch (_) { /* nada */ } };

  // --- vistas de extensión ------------------------------------------------------------
  // `/api/yo` da `vistas: [{id, nombre, script, css, grupo, icono, extension}]`. Tras el login se cargan
  // sus CSS y scripts (del mismo origen: la CSP es script-src 'self') y cada script se registra con
  // `BandejaExt.vista(id, {montar, cambios, refrescar, insignia?, alBandeja?(ctx), montada?()})`. Con `montada()` cierto, un repintado no mueve su nodo y llama a `montar(null)`. Una vista que nadie registra no sale en el menú.
  // `despues` (opcional) pone su pestaña justo tras la de otra vista (la Bandeja, p. ej.).
  const EXT = {
    anunciadas: [], registro: new Map(), cargadas: new Set(), orden: [],
    secciones: { ajustes: new Map(), directo: new Map(), bandeja: new Map(), reunion: new Map() }, // bloques dentro de una vista del núcleo
    items: new Map(), // clave de /api/bandeja -> {contar?, tarjeta}
    valorador: null, escribiendo: null, control: null,
    bandeja: null, // la Bandeja alternativa: {nombre, pintar(donde, ctx), ocupado?, ocultas?, enfocar?, huecoUso?, alTocarPestana?}
    esperas: [], // promesas de extensiones que terminan de arrancar después de cargar su script (`BandejaExt.esperar`)
    demanda: new Map(), // clave (una vista, «ajustes» o «directo») -> promesa de la carga de sus scripts
    silencio: 0, // mientras carga una de demanda, sus registros no repintan una vez cada uno: se repinta una vez al acabar
    alias: new Map(), // nombre antiguo de una vista -> id de la vista que lo recoge (`BandejaExt.alias`)
    procesos: null, // {mapa(), listo()}: quién corre de verdad (`BandejaExt.procesos`)
    alEntrar: [], // funciones que corren tras iniciar sesión en esta página
    alCambiarVista: [], // funciones que corren al cambiar de vista (p. ej. cerrar un diálogo propio de la extensión)
    tarea: [], // {etiqueta?(t), accion?(t, donde), panel?(t)}: lo que una extensión añade a las tareas
  };
  const mismoOrigen = (u) => {
    try { return typeof u === "string" && new URL(u, location.href).origin === location.origin; } catch (_) { return false; }
  };
  const vistasValidas = (lista) => (Array.isArray(lista) ? lista : []).filter((v) => v && typeof v === "object"
    && typeof v.id === "string" && /^[a-z0-9_-]+$/.test(v.id) && mismoOrigen(v.script)
    && (v.demanda === undefined || v.demanda === null || (typeof v.demanda === "string" && /^[a-z0-9_-]+$/.test(v.demanda)))
    && (v.css === undefined || v.css === null || (Array.isArray(v.css) && v.css.every(mismoOrigen))));
  function cargarCss(href) {
    if (EXT.cargadas.has(href)) return;
    EXT.cargadas.add(href);
    document.head.append(h("link", { rel: "stylesheet", href }));
  }
  function cargarScript(src) {
    if (EXT.cargadas.has(src)) return Promise.resolve();
    EXT.cargadas.add(src);
    return new Promise((ok) => {
      const el = h("script", { src });
      const fin = () => { clearTimeout(t); ok(); };
      const t = setTimeout(fin, 8000); // un script que no responde no deja la bandeja en blanco
      el.addEventListener("load", fin);
      // Si no llegó (sin red), se podrá pedir otra vez al abrir la vista de nuevo.
      el.addEventListener("error", () => { console.error("bandeja: no se pudo cargar", src); EXT.cargadas.delete(src); EXT.demanda.clear(); el.remove(); fin(); });
      document.head.append(el);
    });
  }
  // Qué carga al entrar y qué al abrir su vista (`demanda` en `vistas.json`, que da `/api/yo`). Al entrar carga todo lo que
  // aporta algo que se ve sin abrir la vista: insignias de la barra, tarjetas y avisos de la Bandeja, ganchos de las tareas,
  // el valorador, el control de cada pregunta… Solo se pospone lo que no aporta nada de eso: una vista que se pinta al
  // abrirla (su script se carga entonces) y las secciones que solo viven en «Ajustes» o «En directo» (se cargan al abrirlas).
  async function cargarExtensiones() {
    const alEntrar = EXT.anunciadas.filter((v) => !v.demanda);
    for (const v of alEntrar) for (const c of v.css || []) cargarCss(c);
    await Promise.all([...new Set(alEntrar.map((v) => v.script))].map(cargarScript));
    // Un script puede pedir otros al cargarse (el Mazo: mazo-puro.js y cartas-puro.js) y registrar sus contadores solo después.
    // Con `BandejaExt.esperar(promesa)` avisa de que aún no ha terminado: la Bandeja no se da por lista (`S.listo`, `data-sb-listo`)
    // hasta entonces, para que su título ya cuente lo que el Mazo aporta. Tope de 8 s, como un script que no responde.
    const tope = new Promise((ok) => setTimeout(ok, 8000));
    await Promise.race([Promise.all(EXT.esperas.map((p) => Promise.resolve(p).catch(() => null))), tope]);
  }
  const pendienteDeVista = (id) => EXT.anunciadas.some((v) => v.demanda === id && v.id === id) && !EXT.registro.has(id);
  function cargarDemanda(clave) {
    if (EXT.demanda.has(clave)) return EXT.demanda.get(clave);
    const lista = EXT.anunciadas.filter((v) => v.demanda === clave);
    if (!lista.length) return Promise.resolve();
    EXT.silencio++;
    for (const v of lista) for (const c of v.css || []) cargarCss(c);
    const p = Promise.all([...new Set(lista.map((v) => v.script))].map(cargarScript)).finally(() => {
      EXT.silencio--;
      if (!EXT.silencio && S.listo) repintarTablero(); // una sola vez: la vista o las secciones ya están registradas
    });
    EXT.demanda.set(clave, p);
    return p;
  }
  // Lo que cada vista registró: solo cuentan las anunciadas por `/api/yo`.
  function registrarVista(id, def) {
    const meta = EXT.anunciadas.find((v) => v.id === id);
    if (!meta) { console.error("bandeja: vista no anunciada por el servidor:", id); return; }
    if (!def || typeof def.montar !== "function") { console.error("bandeja: la vista", id, "necesita montar(donde)"); return; }
    EXT.registro.set(id, def);
    if (S.listo && !EXT.silencio) repintarTablero();
  }
  // Vistas que aparecen y desaparecen con la web abierta (los plugins instalados): no vienen en `/api/yo`, las pone quien
  // las gestiona. Solo ids `p-<plugin>` y solo se quita lo que se puso así.
  function anadirVista(meta, def) {
    if (!meta || !/^p-[a-z0-9-]{2,38}$/.test(meta.id) || !def || typeof def.montar !== "function") { console.error("bandeja: anadirVista necesita id p-… y montar(donde)"); return; }
    const v = { id: meta.id, nombre: String(meta.nombre || meta.id), imagen: typeof meta.imagen === "string" ? meta.imagen : "", grupo: "mas", dinamica: true };
    const i = EXT.anunciadas.findIndex((x) => x.id === v.id), antes = EXT.anunciadas[i];
    if (antes && !antes.dinamica) return;
    const igual = antes && antes.nombre === v.nombre && antes.imagen === v.imagen;
    if (antes) EXT.anunciadas[i] = v; else EXT.anunciadas.push(v);
    EXT.registro.set(v.id, def);
    if (!igual && S.listo) repintarTablero();
  }
  function quitarVista(id) {
    const i = EXT.anunciadas.findIndex((x) => x.id === id && x.dinamica);
    if (i < 0) return;
    EXT.anunciadas.splice(i, 1);
    EXT.registro.delete(id);
    if (!S.listo) return;
    if (window.SBT && SBT.vista() === id) SBT.setView("bandeja", { reemplazar: true });
    else repintarTablero();
  }
  // Las pestañas: las registradas y las que se cargan al abrirse (su pestaña sale desde el principio).
  const vistasExt = () => EXT.anunciadas.filter((v) => EXT.registro.has(v.id) || pendienteDeVista(v.id))
    .map((v) => ({ id: v.id, nombre: String(v.nombre || v.id), grupo: v.grupo === "mas" ? "mas" : "principal", icono: typeof v.icono === "string" ? v.icono : "", fijada: v.fijada === true, interna: v.interna === true, despues: typeof v.despues === "string" ? v.despues : "", ...(EXT.registro.get(v.id)?.rota?.() ? { rota: true } : null), ...(v.dinamica && v.imagen ? { imagen: v.imagen } : null) }));
  function montarExt(id, donde) {
    try { EXT.registro.get(id).montar(donde); }
    catch (e) { console.error("bandeja: falló la vista", id, e); if (donde) donde.textContent = "Esta vista no se pudo cargar."; }
  }
  function cambiosExt(lista) {
    for (const [id, d] of EXT.registro) {
      if (typeof d.cambios !== "function") continue;
      try { d.cambios(lista); } catch (e) { console.error("bandeja: cambios de la vista", id, e); }
    }
    cambiosSecciones(lista);
  }
  // --- secciones dentro de una vista del núcleo ------------------------------------------------
  // `BandejaExt.seccion(lugar, {id, orden?, titulo?, resumen?(), montar(donde, ctx), cambios?(lista), refrescar?()})`: una extensión añade
  // un bloque a «ajustes» o a «directo» sin ser una pestaña. `montar` recibe una caja propia (<section
  // data-seccion=id>) dentro de la vista del núcleo; en «directo» la vista se repinta entera y `montar` se
  // llama otra vez con una caja nueva (`ctx` trae lo que la vista sabe: ver tablero.js). `cambios` oye
  // /api/cambios y `refrescar` se llama al volver a la pestaña y, en «directo», al entrar y cada minuto con la
  // vista abierta. `ocupado()` (opcional) dice que hay algo en la mano (un asa arrastrándose): «directo» no se
  // repinta entonces. La vista del núcleo pide
  // `SBN.secciones(lugar, host, ctx, persistente)`; si el host es persistente (Ajustes), las secciones
  // que se registren después también se montan en él.
  // En «directo», con `titulo` el bloque es una línea plegada: `resumen()` es el texto corto de esa línea (tras cambiarlo,
  // `BandejaExt.resumen(id)`) y `montar` corre al abrirla. Sin `titulo` se ve siempre: para controles, no para información.
  // `bandeja` (el bloque va debajo de la Bandeja, fuera de su lista): además de `montar` (una vez) lleva `pintar(ctx)`, que
  // corre tras cada repintado de la Bandeja con los datos al día (`ctx` es el de la Bandeja alternativa: `ctx.b`, acciones…).
  const LUGARES = ["ajustes", "directo", "bandeja", "reunion"];
  const alSeccion = { ajustes: [], directo: [], bandeja: [], reunion: [] };
  function registrarSeccion(lugar, def) {
    if (!LUGARES.includes(lugar)) { console.error("bandeja: lugar de sección desconocido:", lugar); return; }
    if (!def || typeof def.id !== "string" || !/^[a-z0-9_-]+$/.test(def.id) || (typeof def.montar !== "function" && !(lugar === "reunion" && def.registro))) {
      console.error("bandeja: una sección necesita id (a-z, 0-9, - y _) y montar(donde)"); return;
    }
    if (EXT.secciones[lugar].has(def.id)) { console.error("bandeja: sección repetida:", lugar, def.id); return; }
    EXT.secciones[lugar].set(def.id, def);
    for (const f of alSeccion[lugar]) f(def); // los hosts persistentes la montan al momento
    if (lugar === "directo" && S.listo && !EXT.silencio) repintarTablero(); // el host de «directo» se rehace al repintar
    if (lugar === "bandeja" && S.bandeja) pintarSeccionesB(def); // la Bandeja ya cargó: no espera al siguiente repintado
  }
  // «reunion» (el plugin «Reuniones»): cada sección es un apartado más, y lo pinta la vista: la vista pide aquí cada una, las
  // que ya están y las que lleguen después. `demanda: "reunion"` en la vista de la extensión carga su script al abrirla.
  function cadaSeccion(lugar, fn) {
    if (!EXT.secciones[lugar] || typeof fn !== "function") return Promise.resolve();
    for (const def of EXT.secciones[lugar].values()) fn(def);
    alSeccion[lugar].push(fn);
    return cargarDemanda(lugar);
  }
  function montarSecciones(lugar, host, ctx, persistente, filtro) {
    if (!host || !EXT.secciones[lugar]) return;
    if (lugar === "ajustes" || lugar === "directo") cargarDemanda(lugar); // sus secciones de demanda llegan y se montan solas
    const hechas = new Set();
    const poner1 = (def) => {
      if (hechas.has(def.id) || (filtro && !filtro(def))) return;
      hechas.add(def.id);
      const caja = h("section", { class: `ext-seccion ext-${lugar}`, "data-seccion": def.id });
      const montarla = () => { try { def.montar(caja, ctx || {}); } catch (e) { console.error("bandeja: falló la sección", def.id, e); caja.remove(); } };
      if (lugar !== "directo" || typeof def.titulo !== "string" || !def.titulo) { host.append(caja); montarla(); return; }
      // Con `titulo`, en «En directo» es una línea plegada (título y `resumen()`): se monta al abrirla, no antes.
      const clave = `sec:${def.id}`, abierta = !!(ctx && ctx.abierta && ctx.abierta(clave));
      const d = h("details", { class: "dx-f", id: `dx-sec-${def.id}`, "data-dxfold": clave, open: abierta, "aria-label": def.titulo },
        h("summary", {}, h("span", { class: "dx-chev", "aria-hidden": "true" }), h("h3", {}, def.titulo), h("span", { class: "sub", "data-resumen": def.id }, resumenDe(def))), caja);
      let hecha = false;
      const una = () => { if (!hecha) { hecha = true; montarla(); } };
      d.addEventListener("toggle", () => { if (d.open) una(); });
      host.append(d);
      if (abierta) una();
    };
    // Por `orden` (menor, antes; sin él, al final) y, a igual `orden`, por registro: cada script llega cuando llega.
    const orden = (d) => (Number.isFinite(d.orden) ? d.orden : 1000);
    for (const def of [...EXT.secciones[lugar].values()].sort((x, y) => orden(x) - orden(y))) poner1(def);
    // La que llega más tarde también va en su sitio, no al final: si no, el orden dependería de qué script llegó antes.
    if (persistente) alSeccion[lugar].push((def) => {
      const antes = host.lastElementChild;
      poner1(def);
      const suya = host.lastElementChild, ordenEn = (n) => { const d = EXT.secciones[lugar].get(n.dataset.seccion); return d ? orden(d) : -Infinity; };
      const sigue = suya !== antes && [...host.children].find((n) => n !== suya && ordenEn(n) > orden(def));
      if (sigue) host.insertBefore(suya, sigue);
    });
  }
  function resumenDe(def) {
    if (typeof def.resumen !== "function") return "";
    try { return String(def.resumen() || ""); } catch (e) { console.error("bandeja: resumen de la sección", def.id, e); return ""; }
  }
  // La extensión tiene datos nuevos: se rehace solo la línea de su sección plegada.
  function pintarResumen(id) {
    const def = EXT.secciones.directo.get(id), el = def && document.querySelector(`[data-resumen="${id}"]`);
    if (el) el.textContent = resumenDe(def);
  }
  function cambiosSecciones(lista) {
    for (const mapa of Object.values(EXT.secciones)) {
      for (const [id, d] of mapa) {
        if (typeof d.cambios !== "function") continue;
        try { d.cambios(lista); } catch (e) { console.error("bandeja: cambios de la sección", id, e); }
      }
    }
  }
  // `lugar`: solo las de ese lugar (al entrar en «En directo» y cada minuto con la vista abierta); sin él, todas.
  function refrescarSecciones(lugar) {
    for (const [l, mapa] of Object.entries(EXT.secciones)) {
      if (lugar && l !== lugar) continue;
      for (const [id, d] of mapa) {
        if (typeof d.refrescar !== "function") continue;
        try { d.refrescar(); } catch (e) { console.error("bandeja: refrescar la sección", id, e); }
      }
    }
  }

  // ¿Alguna sección de ese lugar está ocupada (`ocupado()`: un asa arrastrándose…)? Entonces la vista no se repinta.
  function seccionesOcupadas(lugar) {
    for (const d of (EXT.secciones[lugar] || new Map()).values()) {
      if (typeof d.ocupado !== "function") continue;
      try { if (d.ocupado()) return true; } catch (e) { console.error("bandeja: ocupado de la sección", e); }
    }
    return false;
  }

  // Al volver a la pestaña, la vista de extensión abierta se refresca.
  function refrescarExt() {
    const id = window.SBT && SBT.vista ? SBT.vista() : null, d = id && EXT.registro.get(id);
    if (d && typeof d.refrescar === "function") { try { d.refrescar(); } catch (e) { console.error("bandeja: refrescar", id, e); } }
    refrescarSecciones();
  }

  const $ = (sel) => document.querySelector(sel);
  // Pantalla táctil sin ratón (el móvil): sin Mayús + Enter, Enter es salto de línea.
  const TACTIL = !!(window.matchMedia && matchMedia("(hover: none) and (pointer: coarse)").matches);

  // Android: un `accept` solo de imágenes abre el selector de fotos de Chrome. Con un tipo que no es
  // imagen, abre el menú del sistema, que ofrece la galería del móvil y la cámara.
  const ANDROID = /Android/i.test(navigator.userAgent);
  const ACCEPT_IMAGEN = ANDROID ? "image/*,application/x-galeria" : "image/*";

  function h(tag, attrs, ...hijos) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "class") el.className = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of hijos.flat()) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }
  // replaceChildren(null) escribe «null»: aquí los vacíos se descartan.
  const poner = (el, ...hijos) => el.replaceChildren(...hijos.flat().filter((c) => c !== null && c !== undefined && c !== false));
  // Un botón dentro de una fila que abre la tarea: que su toque no abra también la ficha.
  const parar = (fn) => (ev) => { ev.stopPropagation(); fn(ev); };
  // Un color que va a CSS: solo #rgb o #rrggbb (lo escriben agentes; no se deja inyectar CSS).
  const colorCss = (color, defecto = "var(--faint)") => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(color || "")) ? color : defecto);
  const punto = (color) => h("span", { class: "dot", style: `background:${colorCss(color)}` });

  // Cuándo empezó un corte y qué parte no contesta (Scroll Builder, el PC o la red de este dispositivo; ver
  // cola-envio.js): el aviso la nombra y se quita solo al volver la conexión.
  const COLA = window.SBN_COLA;
  // El único reloj de lo que se repite mientras la bandeja está abierta: con la pestaña oculta se para y al volver refresca
  // al momento (reloj.js). tablero.js lo usa como `SBN.cada`. Los relojes cortos de una grabación o de un subagente en
  // marcha no entran: duran lo que dura eso.
  const RELOJ = window.SBN_RELOJ.crear({ oculta: () => document.hidden });
  let ultimoFallo = 0; // cuándo falló la última petición
  const corte = COLA.crearCorte(Date.now, () => navigator.onLine === false, COLA.esDirecto(location.hostname));
  // `calma`: un aviso que no es una avería (un corte corto, «Guardado…»), sin el rojo de las alertas.
  const DE_AVISO = /[?&]abrir=mazo:/.test(location.search); // la app se abre tocando un aviso del Feed (sw.js)
  let refrescando = 0; // lecturas del Feed pedidas al tocar un aviso con la app ya abierta
  // Quien viene de un aviso busca lo que acaba de llegar: durante este rato entra solo, sin esperar tras la píldora.
  const AVISO_ENTRA_MS = 15000;
  let entranHasta = DE_AVISO ? Date.now() + AVISO_ENTRA_MS : 0;
  let breve = null; // el `avisoBreve` mientras se lee: quien limpia la barra por su cuenta (una respuesta, un refresco) no lo borra
  function aviso(texto, calma) {
    const el = $("#aviso");
    // Sin texto propio, queda el del corte si lo hay. Un corte que se arregla solo (reinicio, red) y «Actualizando…» (llegan los datos de verdad tras pintar
    // la copia) no van en esta barra: el corte sale con el cargador, en el centro; lo segundo, en la barra de arriba, sin tapar nada.
    // Y solo si la real tarda más de AVISO_ACTUALIZANDO_MS (una apertura normal no estrena un aviso que parpadea) o si se
    // viene de un aviso: ahí se busca algo que acaba de llegar.
    const pasajero = corte.calma();
    // `desde` es 0 hasta leer todas las copias: aún no hay desde cuándo contar.
    const actualizando = !corte.texto() && (refrescando > 0 || (copiaReal.pendientes > 0 && copiaReal.desde > 0 && (DE_AVISO || Date.now() - copiaReal.desde >= AVISO_ACTUALIZANDO_MS)));
    document.documentElement.toggleAttribute("data-al-dia", actualizando);
    ponerCargador(pasajero ? corte.texto() : "");
    let t = texto || (pasajero ? "" : corte.texto());
    if (texto) breve = null; // lo nuevo sustituye al breve
    else if (!t && breve) ({ texto: t, calma } = breve);
    el.textContent = t;
    el.hidden = !t;
    el.classList.toggle("calma", !!(texto || (breve && t === breve.texto)) && !!calma);
  }
  function ponerCargador(texto) {
    const el = $("#cargador");
    if (el.classList.contains("lleno")) return; // la página se está recargando
    if (el.textContent !== texto) el.textContent = texto;
    el.classList.toggle("corte", corte.calma()); // este se lee aunque la vista tenga su propio cargador
    el.hidden = !texto;
  }
  // Recargar para estrenar una versión: el cargador tapa la página vieja y la nueva sigue con el mismo texto.
  function recargarVersion() {
    ponerCargador("Actualizando…");
    $("#cargador").classList.add("lleno");
    try { sessionStorage.setItem("sb.actualizando", "1"); } catch (_) { /* la página nueva dirá «Cargando…» */ }
    // Si algo a medias (una grabación) hace que el navegador pregunte y la persona se queda, la página vuelve a verse. El reloj
    // no corre mientras la pregunta está abierta.
    window.addEventListener("beforeunload", (ev) => { if (ev.defaultPrevented || ev.returnValue) setTimeout(destaparPagina, 0); }, { once: true });
    setTimeout(() => location.reload(), 60); // que llegue a pintarse
  }
  function destaparPagina() {
    $("#cargador").classList.remove("lleno");
    try { sessionStorage.removeItem("sb.actualizando"); } catch (_) { /* nada */ }
    aviso("");
  }
  try {
    if (sessionStorage.getItem("sb.actualizando")) {
      sessionStorage.removeItem("sb.actualizando");
      const el = $("#root > .loading");
      if (el) el.textContent = "Actualizando…";
    }
  } catch (_) { /* sin almacenamiento */ }

  class ErrorApi extends Error {
    constructor(status, body) { super((body && (body.detalle || body.error)) || `error ${status}`); this.status = status; this.body = body; }
  }

  const LIMITE_SALUD_MS = 10000; // una red que se traga las peticiones no las rechaza: se cortan y se vuelve a probar
  let vigiaCorte = 0, cola = null;
  function sinConexion(status) {
    ultimoFallo = Date.now();
    corte.fallo(status);
    aviso("");
    // Un microcorte no se avisa al fallar: se vuelve a mirar al pasar ese margen, aunque la vigilancia siga esperando respuesta.
    setTimeout(() => { if (corte.activo()) aviso(""); }, COLA.MICROCORTE_MS + 50);
    vigilarCorte();
  }
  function hayConexion() {
    const habia = corte.activo();
    corte.ok();
    aviso("");
    if (habia && cola) cola.despertar(); // lo guardado se reenvía ya, sin esperar a su turno
    if (pushSinPc) reenlazarPush();
  }
  // Mientras dura el corte se pregunta al PC con espera creciente (1, 2, 4, 8 y 15 s): el aviso se actualiza con
  // lo que dura y desaparece al contestar, aunque la persona no toque nada.
  function vigilarCorte(ya) {
    if (vigiaCorte && !ya) return;
    clearTimeout(vigiaCorte);
    let n = 0;
    const paso = async () => {
      vigiaCorte = 0;
      if (!corte.activo()) return;
      aviso("");
      const ctl = new AbortController(), corta = setTimeout(() => ctl.abort(), LIMITE_SALUD_MS);
      try {
        const r = await fetch("/api/salud", { cache: "no-store", credentials: "same-origin", signal: ctl.signal });
        if (r.ok) { hayConexion(); return; }
        if (corte.activo() && COLA.sinPc(r.status)) corte.fallo(r.status); // la causa puede cambiar a mitad del corte
      } catch (_) { if (corte.activo()) corte.fallo(0); } finally { clearTimeout(corta); }
      aviso("");
      vigiaCorte = setTimeout(paso, COLA.espera(n++));
    };
    vigiaCorte = setTimeout(paso, ya ? 0 : COLA.espera(n++));
  }
  window.addEventListener("online", () => { if (corte.activo()) vigilarCorte(true); else if (cola) cola.despertar(); });
  window.addEventListener("offline", () => { aviso(""); });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && corte.activo()) vigilarCorte(true); });

  // Con la app pintada de la copia (`yoGuardado`), lo que escribe espera a que la sesión de verdad dé su CSRF.
  // Si no llega (`false`), es como no tener conexión: la cola lo guarda y lo reintenta.
  const conCsrf = async () => { if (!S.csrf && pedirSesion) { await pedirSesion().catch(() => null); return !!S.csrf; } return true; };

  // `bruto`: un Blob que va tal cual (el audio del dictado), en vez de `cuerpo` en JSON.
  // `form`: un FormData (multipart: el audio de un turno de la llamada); el navegador pone el content-type con su frontera.
  // `seguir`: la petición sigue aunque se cierre la página (lo que una Bandeja alternativa manda al irse con algo sin enviar).
  // `cid`: la acción lleva su identificador (cabecera X-Cid) para que un reenvío no la repita (ver `enviarAccion`).
  // `limiteMs`: si el PC no ha empezado a contestar en ese tiempo, se corta (y cuenta como un fallo de conexión, que se reintenta).
  async function apiPlano(path, { metodo = "GET", cuerpo, bruto, form, seguir, limiteMs, cid, alEvento, errorPropio } = {}) {
    if (metodo !== "GET" && !path.startsWith("/login") && !await conCsrf()) throw new ErrorApi(0, null);
    const opts = { method: metodo, credentials: "same-origin", headers: {} };
    if (seguir) opts.keepalive = true;
    if (metodo !== "GET") {
      if (!form) opts.headers["content-type"] = bruto ? bruto.type || "application/octet-stream" : "application/json";
      if (S.csrf) opts.headers["x-csrf"] = S.csrf;
      if (cid) opts.headers["x-cid"] = cid; // la cola reintenta con el mismo cid: el servidor da la respuesta de la primera vez
      opts.body = form || bruto || JSON.stringify(cuerpo || {});
    }
    let r, corta = 0, porTiempo = false;
    const salio = Date.now(), turno = turnoSesion;
    try {
      if (limiteMs) { const ctl = new AbortController(); opts.signal = ctl.signal; corta = setTimeout(() => { porTiempo = true; ctl.abort(); }, limiteMs); }
      r = await fetch(path, opts);
    } catch (_) {
      // Cortada por nuestro propio límite: el PC está pero tarda, no es un reinicio ni un corte. Quien llama la
      // cuenta como «lenta» y no la repite sin fin.
      if (porTiempo) { const e = new ErrorApi(0, { error: "El PC tardó demasiado en contestar." }); e.limitado = true; throw e; }
      sinConexion(0);
      throw new ErrorApi(0, null);
    } finally { clearTimeout(corta); }
    // `errorPropio`: la ruta contesta 502/503 por lo suyo (GitHub sin red), con `{error}`; sin él, es que falta el PC.
    if (COLA.sinPc(r.status) && !(errorPropio && ((await r.clone().json().catch(() => null)) || {}).error)) {
      sinConexion(r.status);
      throw new ErrorApi(r.status, null);
    }
    // Lo que se pidió antes del corte no prueba que haya vuelto: lo dirá la vigilancia o la siguiente petición.
    if (salio >= ultimoFallo) hayConexion();
    // Un chorro de eventos (la voz de la llamada por frases): cada `data: {...}` va a `alEvento` según llega y
    // el resultado es el de `final`. Sin `alEvento` o con una respuesta normal (JSON), todo sigue como siempre.
    if (alEvento && r.ok && r.body && (r.headers.get("content-type") || "").includes("text/event-stream")) return leerEventos(r, alEvento);
    let body = null;
    try { body = await r.json(); } catch (_) { /* sin cuerpo */ }
    if (r.status === 401 && !path.startsWith("/login") && turno === turnoSesion) mostrarLogin();
    if (!r.ok) throw new ErrorApi(r.status, body);
    return body;
  }

  async function leerEventos(r, alEvento) {
    const rd = r.body.getReader(), deco = new TextDecoder();
    let resto = "", final = null;
    const evento = (bloque) => {
      const datos = bloque.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trim()).join("");
      if (!datos) return;
      let ev; try { ev = JSON.parse(datos); } catch (_) { return; }
      if (ev && ev.final !== undefined) final = ev.final;
      else if (ev && ev.error) throw new ErrorApi(500, ev);
      else alEvento(ev);
    };
    for (;;) {
      const { done, value } = await rd.read();
      resto += deco.decode(value || new Uint8Array(), { stream: !done });
      let i;
      while ((i = resto.indexOf("\n\n")) >= 0) { const b = resto.slice(0, i); resto = resto.slice(i + 2); evento(b); }
      if (done) break;
    }
    if (resto.trim()) evento(resto);
    if (final === null) throw new ErrorApi(0, null); // el chorro se cortó sin el final: como una conexión caída
    return final;
  }

  // Lo que se lee entero al abrir (datos del tablero, bandeja, empresas, conversaciones) pasa por la copia de la última
  // vez: la primera lectura de la página devuelve esa copia al momento (la misma vista de siempre, con datos de antes) y
  // la real, que ya viaja desde que se abrió la página, llega detrás y repinta. Ver cache-rapida.js.
  let lector = null, copias = new Map();
  const copiaReal = { pendientes: 0, desde: 0 }; // copias servidas cuya real aún no ha llegado (y desde cuándo se espera)
  const AVISO_ACTUALIZANDO_MS = 1000;
  // Sube con cada entrada: el 401 de una petición anterior que llega tarde no cierra lo recién abierto.
  let turnoSesion = 0;
  async function api(path, o = {}) {
    if (o.copia) return conCopia(path);
    if (lector && (o.metodo || "GET") === "GET" && !o.bruto && !o.form && window.SBN_CACHE.guardable(path)) return lector.leer(path, copias.get(path));
    return apiPlano(path, o);
  }
  // Lo que una vista necesita para arrancar: la de verdad y, viniendo de un aviso, la copia de la última vez si la hay.
  async function conCopia(ruta) {
    window.SBN_CACHE.admitir(ruta);
    const real = apiPlano(ruta).then((d) => { if (S.cache) S.cache.guardar(ruta, d); return d; });
    const copia = DE_AVISO && S.cache ? await S.cache.leer(ruta) : undefined;
    if (copia === undefined) return real;
    real.catch(() => null);
    return copia;
  }
  const conSesion = () => { try { return localStorage.getItem("sb.sesion") === "1"; } catch (_) { return false; } };
  const marcarSesion = (si) => { try { if (si) localStorage.setItem("sb.sesion", "1"); else { localStorage.removeItem("sb.sesion"); localStorage.removeItem("sb.yo"); } } catch (_) { /* nada */ } };
  // La última respuesta de `/api/yo`, sin nada de la sesión: al tocar un aviso, el Feed se pinta con ella y con las copias
  // sin esperar al PC. Solo si es de esta misma versión de la web (sus vistas son las de estos ficheros) y hubo sesión.
  function guardarYo({ csrf: _c, usuario: _u, persona: _p, sinArrancar: _s, cambios: _k, ...yo }) { try { localStorage.setItem("sb.yo", JSON.stringify({ at: Date.now(), yo })); } catch (_) { /* nada */ } }
  function yoGuardado() {
    try {
      const { at, yo } = JSON.parse(localStorage.getItem("sb.yo")) || {};
      return conSesion() && yo && WEB && yo.web === WEB && Date.now() - at < window.SBN_CACHE.VIDA_MS ? yo : null;
    } catch (_) { return null; }
  }
  function iniciarLectura() {
    if (lector) return lector.copiasListas;
    const CA = window.SBN_CACHE;
    let almacen;
    try { almacen = window.indexedDB ? CA.almacenIDB(window.indexedDB) : CA.almacenMemoria(); } catch (_) { almacen = CA.almacenMemoria(); }
    S.cache = CA.crear({ almacen });
    const alTerminar = () => { copiaReal.pendientes = Math.max(0, copiaReal.pendientes - 1); aviso(""); };
    lector = CA.lector({
      cache: S.cache, pedir: (ruta) => apiPlano(ruta, { limiteMs: limiteLectura(ruta) }),
      alServir: () => { copiaReal.pendientes++; aviso(""); },
      alReal: (ruta, real) => { lector.dejar(ruta, real); alTerminar(); if (S.listo) ponerAlDia(ruta); else S.alDia.add(ruta); },
      // Sin conexión, el aviso del corte dice el resto. La cortada por tardar se pide otra vez: la copia ya está pintada.
      alFallo: (ruta, e) => { alTerminar(); if (e.limitado) ponerAlDia(ruta); },
    });
    // La petición sale ya, a la vez que /api/yo, si esta página ya tuvo sesión (sin ella serían cuatro 401 de más).
    if (conSesion()) for (const ruta of CA.RUTAS) lector.precargar(ruta);
    lector.copiasListas = Promise.all([...CA.RUTAS].map(async (ruta) => {
      const c = await S.cache.leer(ruta);
      if (c !== undefined) copias.set(ruta, c);
    })).then(() => {
      copiaReal.desde = Date.now();
      aviso("");
      setTimeout(() => aviso(""), AVISO_ACTUALIZANDO_MS + 30); // si la real sigue sin llegar, entonces sí se avisa
    });
    return lector.copiasListas;
  }
  // La primera lista de proyectos no puede quedarse sin contestar: de ella cuelgan el Feed y el arranque. Al cortarla se
  // sigue sin ella (ver `reintentarScopes`), y los reintentos esperan más, para que un PC lento acabe dándola.
  const limiteLectura = (ruta) => ruta !== "/api/scopes" || S.scopesCargados ? undefined : S.scopesFallo ? 30000 : 6000;
  // La real llegó tras pintar con la copia: se pone al día lo que se pintó (sin pedirla otra vez: `dejar` la guarda).
  function ponerAlDia(ruta) {
    if (ruta === "/api/datos") { if (window.SBT && window.SBT.recargar) window.SBT.recargar(true); }
    else if (ruta === "/api/bandeja") cargarBandeja().then(() => { revisarFiltro(); return repintarTablero(); }).catch(() => null);
    else if (ruta === "/api/scopes") cargarScopes().then(() => { revisarFiltro(); return repintarTablero(); }).catch(() => null);
    else if (ruta === "/api/sesiones") cargarSesiones().then(() => { pintarListaSesiones(); pintarAyuda(); }).catch(() => null);
  }

  function hace(iso) {
    if (!iso) return "";
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (!isFinite(s)) return "";
    if (s < 90) return /*tr*/"ahora";
    if (s < 3600) return `hace ${Math.round(s / 60)} min`;
    if (s < 86400) return `hace ${Math.round(s / 3600)} h`;
    return `hace ${Math.round(s / 86400)} d`;
  }
  function fmtTok(n) {
    n = +n || 0;
    const f = (v, u) => `${v.toLocaleString("es-ES", { maximumFractionDigits: 1 })} ${u}`;
    if (n >= 1e6) return f(n / 1e6, "M");
    if (n >= 1e3) return f(n / 1e3, "k");
    return n.toLocaleString("es-ES");
  }
  function fmtDur(s) {
    s = Math.round(+s || 0);
    if (s < 60) return `${s} s`;
    const m = Math.floor(s / 60), r = s % 60;
    if (m >= 60) return m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.floor(m / 60)} h`;
    return r ? `${m} min ${r} s` : `${m} min`;
  }
  const SIN_PROYECTO = "Sin proyecto"; // una conversación con `scope` vacío: Claude sin plugin ni ficheros
  const nombreScope = (id) => !id ? SIN_PROYECTO : (S.scopes.find((s) => s.id === id) || {}).name || (window.SBT ? SBT.scopeName(id) : id);
  // El color lo da el servidor con la lista de proyectos (llega en la primera carga); el tablero, para los que no están en ella.
  const colorScope = (id) => !id ? "" : (S.scopes.find((s) => s.id === id) || {}).color || (window.SBT ? SBT.scopeColor(id) : "");
  // El logo de un proyecto, el mismo en todas partes: con el que nació o el que dé una extensión; sin él, null (su inicial).
  const logoScope = (id) => (S.scopes.find((s) => s.id === id) || {}).logo || (window.SBC_PURO ? window.SBC_PURO.logoProyecto(id) : null);
  const repintarTablero = () => { if (window.SBT) SBT.render(); };

  // --- login y arranque ------------------------------------------------------------

  function mostrarLogin() {
    S.dentro = false;
    marcarSesion(false);
    if (S.cache) S.cache.borrar(); // sin sesión no se guarda nada de lo que había: otra persona podría abrir esta pantalla
    copias = new Map();
    copiaReal.pendientes = 0;
    pintarPend();
    ponerTitulo(); // sin sesión, sin número
    $("#root").hidden = true;
    if (window.SBBV) SBBV.cerrar();
    $("#login").hidden = false;
    $("#login").dataset.sinSesion = "1"; // confirmado por el servidor, no solo pintado (`cuenta.js`)
    cerrarFuente();
    window.dispatchEvent(new Event("sb-sin-sesion")); // el panel del micro vive fuera de #root: se cierra él
  }

  // Una web privada que pidió entrar (`privada.js`) llega con `?volver=`: con la sesión abierta se vuelve a ella. Se guarda
  // porque entrar con la cuenta sale de esta página. Solo rutas propias bajo `/w/`: nunca una dirección de fuera.
  const VOLVER = "sb-volver";
  const rutaDeWeb = (v) => {
    try {
      const u = new URL(v, location.origin);
      return u.origin === location.origin && /^\/w\/[^/]+\//.test(u.pathname) ? u.pathname + u.search + u.hash : "";
    } catch (_) { return ""; }
  };
  let pedidaAlLlegar = "";
  try { pedidaAlLlegar = rutaDeWeb(new URLSearchParams(location.search).get("volver") || ""); } catch (_) { /* sin URL: nada */ }
  if (pedidaAlLlegar) try { sessionStorage.setItem(VOLVER, JSON.stringify([pedidaAlLlegar, Date.now()])); } catch (_) { /* nada */ }
  function volverAWeb() {
    let ruta = pedidaAlLlegar;
    try {
      const [guardada, cuando] = JSON.parse(sessionStorage.getItem(VOLVER) || "[]");
      sessionStorage.removeItem(VOLVER);
      if (!ruta && Date.now() - cuando < 10 * 60000) ruta = rutaDeWeb(guardada);
    } catch (_) { /* nada */ }
    if (ruta) location.replace(ruta);
    return !!ruta;
  }

  // Entrar mientras el primer `/api/yo` sigue en camino: se le espera, o su 401 cerraría lo recién abierto.
  let entrada = null, reintento = 0;
  let pedirSesion = null; // con la app pintada de lo guardado y hasta tener la de verdad: la pide, o espera a la que ya viaja
  const fallaEntrada = (texto) => {
    $("#entrada-fallo").hidden = !texto;
    if (texto) $("#entrada-fallo p").textContent = texto;
  };
  $("#entrada-fallo button").addEventListener("click", () => {
    if (entrada) location.reload(); // la petición anterior no contesta: se empieza de cero
    else arrancar();
  });

  $("#form-login").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    const err = $("#login-error");
    err.textContent = "";
    const btn = ev.target.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      if (entrada) await Promise.race([entrada.catch(() => null), new Promise((ok) => setTimeout(ok, 8000))]);
      const r = await api("/login", { metodo: "POST", cuerpo: { usuario: f.get("usuario"), password: f.get("password") } });
      // Se había pintado con lo guardado y la sesión estaba caducada: lo que las vistas pidieron al cargar falló. De cero.
      if (pedirSesion) { marcarSesion(true); location.reload(); return; }
      S.csrf = r.csrf;
      turnoSesion++;
      delete $("#login").dataset.sinSesion;
      if (entrada) lector = null; // la primera sigue en camino: sus lecturas son de antes de entrar
      ev.target.reset();
      await arrancar();
      for (const fn of EXT.alEntrar) { try { fn(); } catch (e2) { console.error("bandeja: alEntrar", e2); } }
    } catch (e) {
      if (e.status === 429) err.textContent = "Demasiados intentos. Prueba en 15 minutos.";
      else if (e.status === 401) err.textContent = "Usuario o contraseña incorrectos.";
      else if (e.status !== 0) err.textContent = e.message;
    } finally { btn.disabled = false; }
  });
  $("#form-login button[type=submit]").disabled = false;
  const espera = $("#login-espera");
  if (espera) espera.remove();

  async function arrancar(boot) {
    if (boot) S.boot = boot;
    const copiasListas = iniciarLectura(); // las lecturas de arranque ya viajan mientras llega /api/yo
    clearTimeout(reintento);
    const turno = turnoSesion;
    const tarda = setTimeout(() => { if (turno === turnoSesion) fallaEntrada("Scroll Builder está tardando en responder."); }, 8000);
    const previo = DE_AVISO && !S.listo ? yoGuardado() : null;
    // Pintado con lo guardado, la sesión pudo caducar: su 401 enseña la entrada y el arranque no sigue por detrás.
    const fuera = () => !!previo && (turno !== turnoSesion || $("#login").dataset.sinSesion === "1");
    try {
      if (previo) confirmarYo(turno, tarda);
      else entrada = api("/api/yo");
      const yo = previo || await entrada;
      if (turno !== turnoSesion) return; // ya se entró con otra
      if (!previo) {
        fallaEntrada("");
        S.csrf = yo.csrf;
        if (volverAWeb()) return;
        recibirYo(yo);
      }
      ajustesDeYo(yo);
      EXT.anunciadas = vistasValidas(yo.vistas);
      S.logo = typeof yo.logo === "string" && /^\/ext\/[\w-]+\/[\w.-]+\.(svg|png)$/.test(yo.logo) ? yo.logo : "";
    } catch (e) {
      if (turno !== turnoSesion) return;
      fallaEntrada(e.status === 401 ? "" : "No se puede conectar con Scroll Builder. Se reintenta solo.");
      if (e.status === 401) mostrarLogin();
      else reintento = setTimeout(() => arrancar(), 10000); // PC apagado: se reintenta solo
      return;
    } finally {
      if (!previo) {
        clearTimeout(tarda);
        if (turno === turnoSesion) entrada = null;
      }
    }
    $("#login").hidden = true;
    $("#root").hidden = false;
    S.dentro = true;
    if (window.SBTEL) SBTEL.entrar(); // La tarjeta de datos de uso, solo si aún no decidió
    if (window.SBACT) SBACT.entrar();
    marcarSesion(true);
    let sinVista = false; // ¿entra sin haber elegido vista ni venir de un enlace?
    try { sinVista = !sessionStorage.getItem("sb-vista") && !location.hash && !location.search; } catch (_) { /* nada */ }
    const sinEnlace = !location.hash && !/[?&]abrir=/.test(location.search); // un enlace a algo concreto manda
    if (guiaPedida) S.chat.sesion = null; // con una conversación abierta, el móvil la taparía
    await Promise.all([cargarExtensiones(), copiasListas]); // antes del tablero: su menú ya cuenta con las vistas registradas
    if (fuera()) return;
    await Promise.all([cargarScopes(), cargarBandeja(), cargarSesiones()]).catch(() => null);
    if (fuera()) return;
    revisarFiltro();
    // La bienvenida va antes que la guía «Empieza por aquí» (mientras está abierta, la guía no sale). Sola, solo para quien
    // de verdad empieza: sin un espacio de plugin puesto y con el PC diciendo ahora mismo que no hay nada (lo pintado puede
    // ser una copia de hace días).
    const sinEspacio = !(window.SBESP && (SBESP.activo || SBESP.elegido()));
    const nueva = !!window.SBBV && sinEspacio && !S.scopes.length && !S.chat.sesiones.length && S.puedeAnadir && await sigueVacia();
    if (window.SBBV && S.scopesCargados && S.chat.cargadas) SBBV.entrar({
      nueva,
      enlace: sinEnlace && !guiaPedida,
      scopes: conCarpeta(), puedeAnadir: S.puedeAnadir, salir: salirDeBienvenida, proyectos: (o) => apiPlano("/api/scopes", o),
    });
    if (S.boot) await S.boot();
    if (fuera()) return;
    S.listo = true;
    if (window.SBPN) SBPN.reanudar(); // crear un proyecto a medias (proyecto-nuevo.js)
    // Una vista que se carga al entrar (el Mazo) pudo registrar sus contadores antes de este punto, cuando `itemBandeja`
    // aún no refrescaba el título: sin esto quedaba con la cuenta vieja hasta el siguiente repintado. `data-sb-listo` marca que la
    // Bandeja terminó de cargar (los tests de navegador esperan a esta señal, no a que pase un rato).
    ponerTitulo();
    if (!document.hidden) NOVEDADES.abrir();
    atenderAbrir(); // antes que la suscripción a los avisos, que pregunta fuera y puede tardar
    if (guiaPedida) history.replaceState(history.state, "", location.pathname + location.hash); // recargar ya no la abre
    if (window.SBT && conPrimeros() && (guiaPedida || (sinVista && !misSesiones().length && !S.scopes.length))) SBT.setView("chat", { reemplazar: true });
    if (conPrimeros()) pintarListaSesiones();
    document.documentElement.dataset.sbListo = "1";
    for (const ruta of S.alDia) ponerAlDia(ruta); // las reales que llegaron mientras arrancaba con la copia
    S.alDia.clear();
    recuperarEnvios().catch((e) => console.error("bandeja: recuperar envíos", e));
    cargarUso();
    cargarCatalogo().catch(() => null); // el selector de modelo abre ya con todos los proveedores
    if (!S.pushIniciado) { S.pushIniciado = true; iniciarPush(); }
  }

  function ajustesDeYo(yo) {
    S.modelos = Array.isArray(yo.modelos) ? yo.modelos.map(String) : [];
    S.modeloSinProyecto = String(yo.modeloSinProyecto || "");
    S.codexPorDefecto = !!yo.codexPorDefecto;
    S.pesos = yo.pesos || {};
    S.puedeAnadir = yo.puedeAnadirProyectos === true;
    S.tareasDeClaude = yo.tareasDeClaude === true;
    S.persona = typeof yo.persona === "string" ? yo.persona : "";
  }
  function recibirYo(yo) {
    S.csrf = yo.csrf;
    pedirSesion = null;
    guardarYo(yo);
    comprobarVersion(yo, true);
    pintarSinArrancar(yo.sinArrancar);
  }
  // Tras pintar con lo guardado: la sesión de verdad. Un 401 ya enseñó la entrada; sin conexión, se vuelve a pedir a los
  // 10 s o en cuanto algo se quiera enviar.
  function confirmarYo(turno, tarda) {
    let luego = 0;
    pedirSesion = () => {
      if (entrada) return entrada;
      clearTimeout(luego);
      const esta = entrada = api("/api/yo").then((yo) => {
        if (turno !== turnoSesion) return;
        fallaEntrada("");
        recibirYo(yo);
        ajustesDeYo(yo);
      }).finally(() => { clearTimeout(tarda); if (entrada === esta) entrada = null; });
      esta.catch((e) => { if (turno === turnoSesion && e.status !== 401) luego = setTimeout(() => { if (turno === turnoSesion && pedirSesion) pedirSesion().catch(() => null); }, 10000); });
      return esta;
    };
    pedirSesion().catch(() => null);
  }

  // Pregunta al PC sin copia. Si falla, tarda o trae algo, no está vacía.
  async function sigueVacia() {
    try {
      const listas = await Promise.all(["/api/scopes", "/api/sesiones"].map((r) => apiPlano(r, { limiteMs: 4000 })));
      return listas.every((l) => Array.isArray(l) && !l.length);
    } catch (_) { return false; }
  }

  // Al cerrar la bienvenida: lo que creó (proyecto, objetivos) a la vista, y al Feed; sin proyecto, al Chat.
  async function salirDeBienvenida(como) {
    await Promise.all([cargarScopes(), cargarBandeja(), cargarSesiones()]).catch(() => null);
    revisarFiltro();
    if (window.SBT) SBT.setView(como === "hecha" && EXT.registro.has("cartas") ? "cartas" : "chat", { reemplazar: true });
    repintarTablero();
    pintarListaSesiones();
  }

  // `sucioB`: si la lista se pintó antes de llegar los proyectos, sus filas llevan el id; el siguiente repintado pone el nombre.
  async function cargarScopes() {
    const firma = () => JSON.stringify(S.scopes.map((s) => [s.id, s.name, s.color, s.logo]));
    const quienes = () => JSON.stringify(S.scopes.map((s) => [s.id, !!s.sinCarpeta]).sort());
    const antes = firma(), estaban = quienes();
    const primera = !S.scopesCargados;
    try { S.scopes = await api("/api/scopes"); } catch (e) { reintentarScopes(); throw e; }
    S.scopesCargados = true; S.scopesFallo = false; S.sucioB = true; pintarBarra();
    if (quienes() !== estaban) window.dispatchEvent(new Event("sb-proyectos")); // ajustes-proyecto.js
    // Lo que se pintó sin ellos (o con los de antes) se rehace: si no, queda el id por nombre y el logo gris.
    if (S.bandeja && (primera || firma() !== antes)) { avisarVistas(); pintarSeccionesB(); }
  }
  // La primera lista de proyectos falló: se deja de esperarla (el Feed sale, con ids) y se vuelve a pedir hasta que llegue.
  let reintentoScopes = 0;
  function reintentarScopes() {
    if (S.scopesCargados) return;
    S.scopesFallo = true; avisarVistas();
    clearTimeout(reintentoScopes);
    reintentoScopes = setTimeout(() => {
      if (S.dentro && !S.scopesCargados) cargarScopes().then(() => { revisarFiltro(); pintarListaSesiones(); return repintarTablero(); }).catch(() => null);
    }, 3000);
  }
  // Las vistas de extensión que pintan con los datos de la Bandeja (`alBandeja(ctx)`) los reciben aunque la Bandeja no esté a la vista.
  function avisarVistas() {
    for (const [id, d] of EXT.registro) {
      if (typeof d.alBandeja !== "function") continue;
      try { d.alBandeja(ctxBandeja()); } catch (e) { console.error("bandeja: alBandeja de la vista", id, e); }
    }
  }

  // Un proyecto que solo está en el tablero sale en el selector, pero no puede conversar hasta que se le pone carpeta.
  const conCarpeta = () => S.scopes.filter((s) => !s.sinCarpeta);
  const sinCarpeta = (id) => S.scopes.find((s) => s.id === id && s.sinCarpeta);

  // El filtro guardado puede ser de un proyecto que ya no está: sin esto, la Bandeja sale vacía y sin su chip. Si aún
  // tiene tarjetas, su chip sale y el filtro se respeta. Se mira al entrar y otra vez con lo real, por si se entró con la copia.
  function revisarFiltro() {
    const b = S.bandeja;
    if (!S.filtro || !b || !S.scopesCargados || S.scopes.some((s) => s.id === S.filtro)) return;
    if ([...b.preguntas, ...delChat(b), ...delJuicio(b)].some((i) => i.scope === S.filtro) || extEmpresas(b).includes(S.filtro)) return;
    S.filtro = "";
    try { localStorage.removeItem("sb.scope"); } catch (_) { /* sin almacenamiento */ }
    pintarBandeja();
  }

  // ¿Hay un borrador con el foco en la bandeja o el chat, o un dictado en marcha? Entonces el
  // tablero no repinta (el dictado escribe en su cuadro al acabar: repintar lo dejaría huérfano).
  function escribiendo() {
    if (S.dictando > S.dictandoSuelto) return true; // el del panel del micro vive fuera de lo que se repinta: no frena
    if (S.pulsada) return true; // un botón a medio pulsar: repintar entre bajar y soltar se come el toque
    if (document.querySelector(".dcard.pulsando")) return true; // una tarjeta saca su onda: repintarla la cortaría
    if (S.componiendo) return true; // un acento o un teclado asiático a medias: rehacer el campo lo estropea
    if (seccionesOcupadas("directo")) return true; // un asa o un punto en la mano: repintar se lo quitaría
    if (EXT.escribiendo && EXT.escribiendo()) return true; // p. ej. la opinión de una valoración a medias
    if (EXT.bandeja && EXT.bandeja.ocupado && EXT.bandeja.ocupado()) return true; // arrastrando una tarjeta, con una hoja abierta…
    return !!campoEnUso();
  }
  // El campo con el cursor que frena los repintados, o null. Lo usan `escribiendo()` y `setView` (tablero.js, que lo
  // suelta al cambiar de vista): una sola lista para los dos.
  function campoEnUso() {
    const a = document.activeElement;
    if (!a || a === S.olvidado) return null;
    // El buscador del chat también: repintar le quitaría el foco y cerraría el teclado.
    // Un cuadro de texto largo con el cursor dentro, esté en la vista que esté (el Mazo, una hoja de comentario, la ficha de
    // una tarea…): el sondeo de cada 10 s repintaba el tablero entero, sacaba el cuadro del DOM y el móvil cerraba el teclado.
    // (No el del terminal: tiene el cursor siempre y congelaría el menú.)
    if (a.tagName === "TEXTAREA" && a.isConnected && !a.readOnly && !a.disabled && !a.classList.contains("xterm-helper-textarea")) return a;
    // Y cualquier campo de escribir dentro de lo que se repinta (la «Nota opcional» de una pregunta, «Qué cambiarías»,
    // el título de una conversación, una fecha a medias…).
    const escribe = a.tagName === "INPUT" && !SIN_CURSOR.includes(a.type);
    if (escribe && a.isConnected && !a.disabled && !a.readOnly && (nodoB.contains(a) || nodoC.contains(a) || a.closest("#root, #sheet-host"))) return a;
    // Los desplegables se quedan con el foco después de elegir: solo frenan donde perderían algo a medias.
    if (a.tagName === "SELECT" && a.isConnected && !a.disabled && (a.closest("[data-control-pregunta]") || a.closest("[data-sin-repintar]"))) return a;
    return null;
  }
  const SIN_CURSOR = ["checkbox", "radio", "button", "submit", "reset", "file", "range", "color", "image", "hidden"];
  function soltarPendientes() {
    if (!S.alSoltar.size || escribiendo()) return;
    const fns = [...S.alSoltar]; S.alSoltar.clear(); for (const fn of fns) fn();
  }
  // Para una sección que se rehace sola: con el cursor en un campo de `donde`, `pintar` espera a que se salga. true = aplazado.
  function aplazar(donde, pintar) {
    const a = S.pulsada || campoEnUso();
    if (!a || !donde.contains(a)) return false;
    S.alSoltar.add(pintar);
    return true;
  }
  // La pulsación en marcha dentro de una sección `data-sin-repintar`. Se da por acabada un poco después de soltar: el
  // `click` llega detrás.
  // Sin su final (se suelta fuera, se cambia de ventana o de vista, sale un menú) no puede frenar los repintados: se
  // suelta entonces, y como mucho a los pocos segundos. Solo cuenta el botón principal.
  const PULSADA_MS = 4000;
  let pulsacion = 0, topePulsada = null;
  const soltarPulsacion = () => {
    pulsacion += 1; clearTimeout(topePulsada);
    if (S.pulsada) { S.pulsada = null; soltarPendientes(); }
  };
  const pulsar = (e) => {
    if (e.button > 0) return;
    pulsacion += 1; clearTimeout(topePulsada);
    S.pulsada = (e.target.closest && e.target.closest("[data-sin-repintar]")) || null;
    if (S.pulsada) topePulsada = setTimeout(soltarPulsacion, PULSADA_MS);
  };
  const soltar = () => {
    const esta = pulsacion;
    if (S.pulsada) setTimeout(() => { if (esta === pulsacion) { S.pulsada = null; soltarPendientes(); } }, 50);
  };
  document.addEventListener("pointerdown", pulsar, true);
  document.addEventListener("pointerup", soltar, true);
  document.addEventListener("pointercancel", soltar, true);
  document.addEventListener("contextmenu", soltarPulsacion, true);
  document.addEventListener("visibilitychange", soltarPulsacion);
  window.addEventListener("blur", soltarPulsacion);
  // Un campo olvidado con el cursor dentro dejaría la vista vieja sin límite. Tras un rato sin teclear, el de una sección
  // `data-sin-repintar` se suelta, como al tocar fuera. En los demás solo se repinta si el campo se marcó como borrador
  // (`data-borrador`): sacar de la página uno que guarda en `change` o `blur` (un límite, un título, una fecha) lo
  // guardaría a medias, así que esos, y los que no se conocen, esperan a que se salga.
  const OLVIDO_MS = 30000;
  let olvido = null;
  const vigilarOlvido = () => {
    clearTimeout(olvido);
    const a = campoEnUso();
    if (a) olvido = setTimeout(() => alOlvidar(a), OLVIDO_MS);
  };
  function alOlvidar(a) {
    if (document.activeElement !== a) return;
    if (S.componiendo) { vigilarOlvido(); return; }
    if (a.closest("[data-sin-repintar]")) { a.blur(); return; }
    if (!a.hasAttribute("data-borrador")) return;
    if (S.alSoltar.size) {
      S.olvidado = a;
      try { conservando(a, soltarPendientes); } finally { S.olvidado = null; }
    }
    vigilarOlvido();
  }
  // El repintado puede rehacer el campo: se busca el mismo (por su marco y sus atributos) y se le devuelve lo escrito.
  function conservando(a, repintar) {
    const attr = (n, k) => (n.getAttribute(k) === null ? "" : `[${k}="${CSS.escape(n.getAttribute(k))}"]`);
    const marco = a.parentElement && a.parentElement.closest("[data-pregunta], [data-visual], [data-id], [id]");
    const donde = marco ? ["data-pregunta", "data-visual", "data-id", "id"].map((k) => attr(marco, k)).join("") + " " : "";
    const sel = donde + a.tagName.toLowerCase() + ["id", "type", "name", "class", "aria-label", "placeholder"].map((k) => attr(a, k)).join("");
    const n = [...document.querySelectorAll(sel)].indexOf(a);
    const valor = a.value, tocado = a.value !== a.defaultValue;
    let ini = null, fin = null;
    try { ini = a.selectionStart; fin = a.selectionEnd; } catch (_) { /* sin cursor */ }
    repintar();
    const b = a.isConnected ? a : document.querySelectorAll(sel)[n];
    if (!b || document.activeElement === b) return;
    b.hidden = false;
    if (tocado && b.value !== valor) { b.value = valor; b.dispatchEvent(new Event("input", { bubbles: true })); }
    b.focus({ preventScroll: true });
    if (ini !== null) try { b.setSelectionRange(ini, fin); } catch (_) { /* sin cursor */ }
  }
  document.addEventListener("compositionstart", () => { S.componiendo = true; }, true);
  // Sin su final (el campo se va a media composición) no puede quedarse puesto.
  for (const tipo of ["compositionend", "focusout"]) document.addEventListener(tipo, () => { S.componiendo = false; }, true);
  for (const tipo of ["focusin", "input", "keydown"]) document.addEventListener(tipo, vigilarOlvido);
  // Con retraso: un toque en «Enviar» quita el foco antes del click; repintar en medio lo perdería.
  document.addEventListener("focusout", () => { setTimeout(soltarPendientes, 400); });

  // ¿El nodo persistente de esa vista ya está en la página? Entonces el tablero repinta lo de alrededor sin moverlo: sacar un
  // nodo del documento le quita el scroll y recarga sus marcos (los HTML que Claude enseña parpadeaban en cada repintado).
  function montada(vista) {
    if (vista === "chat") return nodoC.isConnected;
    if (vista === "bandeja") return nodoB.isConnected && nodoSecB.isConnected;
    const d = EXT.registro.get(vista);
    return !!(d && typeof d.montada === "function" && d.montada());
  }
  // `donde`: el hueco nuevo de la vista; null si `montada(vista)`, y entonces solo se pone al día en su sitio.
  function montar(vista, donde) {
    if (!donde && !montada(vista)) return;
    if (window.SBTEL) SBTEL.vista(vista); // Cuenta la vista abierta (solo con la telemetría activada)
    revisarTarjeta();
    if (vista === "bandeja") {
      if (donde) donde.replaceWith(nodoB, nodoSecB); // los bloques de extensión, justo debajo de la Bandeja
      if (!seccionesBMontadas) { seccionesBMontadas = true; montarSecciones("bandeja", nodoSecB, ctxBandeja(), true); pintarSeccionesB(); }
      if (S.sucioB) pintarBandeja();
      if (S.enfocar) enfocarAhora();
    } else if (vista === "ajustes") {
      if (window.SBAJ) SBAJ.montar(donde); // ajustes-modelos.js
      cargarDemanda("ajustes"); // sus secciones de extensión (ci, proyecto, uso) llegan ahora y se montan solas en el host de Ajustes
    } else if (EXT.registro.has(vista)) {
      montarExt(vista, donde);
    } else if (pendienteDeVista(vista)) { // su script se carga ahora; al registrarse se repinta y se monta
      poner(donde, h("div", { class: "loading tarde" }, "Cargando…"));
      cargarDemanda(vista).then(() => { if (!EXT.registro.has(vista) && donde.isConnected) donde.textContent = "Esta vista no se pudo cargar."; });
    } else {
      if (donde) donde.replaceWith(nodoC);
      pintarChat(!donde);
    }
  }

  // Lo que cambió según /api/cambios (lo sondea tablero.js).
  function cambios(lista) {
    const cols = new Set(lista.map(([c]) => c));
    // También las sesiones: la pregunta con botones pendiente se apunta en la suya.
    // Y la configuración: las extensiones pueden añadir a la Bandeja lo que esperan del usuario.
    // Y lo contestado a medias en otro dispositivo: esas preguntas ya no se enseñan.
    // Y una web preparada, o aprobada, en «Publicar»: su carta sale o se va.
    if (["tasks", "runs", "sessions", "config", "respuestas_parciales", "publicaciones"].some((c) => cols.has(c))) {
      cargarBandeja().then((cambio) => { if (cambio) repintarTablero(); }).catch(() => null);
    }
    // Con `tasks` también: cancelar una tarea cierra la pregunta de su conversación.
    if (cols.has("sessions") || cols.has("runs") || cols.has("tasks")) cargarSesiones().then(() => { pintarListaSesiones(); pintarAyuda(); }).catch(() => null);
    // Un proyecto creado en otro sitio (otro dispositivo, Claude, una tarea) sale en el selector sin recargar.
    // Y si cambia lo asignado (el reparto o un límite), el orden también.
    if (cols.has("scopes") || lista.some(([c, id]) => (c === "config" && ["reparto", "automaticas"].includes(id)) || (c === "circulo" && id === "limites"))) {
      const orden = () => JSON.stringify(S.scopes.map((s) => [s.id, s.name, s.color, s.logo])), antes = orden();
      // El tablero y el Feed se pintaron con el orden, los nombres, los colores y los logos de antes: si son otros, se rehacen.
      cargarScopes().then(() => { revisarFiltro(); pintarListaSesiones(); return orden() === antes ? null : repintarTablero(); }).catch(() => null);
    }
    if (window.SBAJ) SBAJ.cambios(lista); // ajustes-modelos.js
    cambiosExt(lista); // las vistas de extensión
    const sid = S.chat.sesion;
    // Con el directo abierto, el SSE ya trae lo nuevo; recargar el hilo plegaría lo desplegado.
    if (sid && !S.chat.vivo && !(S.chat.fuente && S.chat.fuente.readyState === 1)) {
      const runs = lista.filter(([c]) => c === "runs").map(([, id]) => id);
      const pendiente = runs.some((rid) => { const t = S.chat.turnos.get(rid); return !t || !t.acabado; });
      if (runs.length && pendiente) cargarHilo(sid).catch(() => null);
    }
  }

  // --- bandeja -----------------------------------------------------------------------

  const nodoB = h("div", { class: "bandeja" });
  const nodoSecB = h("div", { class: "b-secciones" }); // `BandejaExt.seccion("bandeja", …)`: bajo la Bandeja, en la lista y en la alternativa
  let seccionesBMontadas = false;
  const chipsB = h("div", { class: "filters", role: "group", "aria-label": "Empresa" });
  const listaB = h("div", { class: "b-lista" });
  nodoB.append(chipsB, listaB);

  // Devuelve true si cambió lo que pinta el tablero: el contador del menú o las tareas que
  // esperan al usuario (la pastilla «Esperando tu respuesta»).
  async function cargarBandeja() {
    const antes = S.bandeja ? firmaTablero() : null;
    S.bandeja = await api("/api/bandeja");
    S.sucioB = true;
    for (const it of delChat(S.bandeja)) { const c = it.objetivos && S.chat.tarjetas.get(it.id); if (c && c.ponerObjetivos) c.ponerObjetivos(it.objetivos); }
    if (nodoB.isConnected) {
      if (escribiendo()) S.alSoltar.add(pintarBandeja);
      else pintarBandeja();
    }
    avisarNuevas();
    avisarVistas();
    ponerTitulo(); // con el Feed ya al día
    return firmaTablero() !== antes;
  }
  // Las preguntas de las tareas más las que Claude dejó con botones en una conversación.
  const delChat = (b) => (b && b.preguntas_chat) || [];
  // Las imágenes que Claude enseñó y el usuario aún no juzgó: también reclaman su atención.
  const delJuicio = (b) => (b && b.visuales_por_juzgar) || [];
  // Lo que una extensión pone en la bandeja (`BandejaExt.itemBandeja`): cada clave de `/api/bandeja` con
  // su tarjeta; si trae `contar`, suma a lo pendiente.
  const itemsExt = (b) => (b ? [...EXT.items].filter(([k]) => b[k] != null && b[k] !== false).map(([k, d]) => ({ k, d, datos: b[k] })) : []);
  // Por empresa (los chips y el desplegable del filtro): `contarEn(datos, id)` cuenta lo suyo en esa empresa y `scopes(datos)`
  // dice qué empresas nombra (para que una que solo tiene eso también salga). Sin ellos, el elemento no cuenta por empresa.
  const extPendientesEn = (b, id) => itemsExt(b).reduce((a, it) => a + (typeof it.d.contarEn === "function" ? Number(it.d.contarEn(it.datos, id)) || 0 : 0), 0);
  const extEmpresas = (b) => itemsExt(b).flatMap((it) => (typeof it.d.scopes === "function" ? it.d.scopes(it.datos) || [] : []));
  const extPendientes = (b) => itemsExt(b).reduce((a, it) => a + (typeof it.d.contar === "function" ? Number(it.d.contar(it.datos)) || 0 : 0), 0);
  // Lo que el usuario ya decidió en la Bandeja alternativa y espera sus 6 s de «Deshacer» no cuenta: el
  // contador, los filtros y la pestaña dicen lo mismo que ella (`ocultas()`: el conjunto de claves de tarjeta).
  const vivo = (it) => !(EXT.bandeja && EXT.bandeja.ocultas && EXT.bandeja.ocultas().has(it.key)) && !(window.SBCARTAS && window.SBCARTAS.ocultas && window.SBCARTAS.ocultas().has(it.key));
  const pendientes = () => (S.bandeja ? S.bandeja.preguntas.filter(vivo).length + delChat(S.bandeja).filter(vivo).length + delJuicio(S.bandeja).filter(vivo).length + extPendientes(S.bandeja) : 0);
  // {session, desde, dias} de la tarea que espera al usuario, o null.
  const esperandoDe = (tid) => { const e = S.bandeja && S.bandeja.esperando && S.bandeja.esperando[tid]; return e && e.session ? e : null; };
  const ESPERA_LARGA = 3; // días: desde aquí, la tarjeta y la pastilla dicen cuánto lleva
  const textoEspera = (dias) => (dias >= ESPERA_LARGA ? `esperando desde hace ${dias} días` : "");
  // Tareas en marcha ahora y el objetivo (lo que `/api/bandeja` trae como `en_marcha_n` y `objetivo`, si la
  // extensión los da). `n` es null mientras la bandeja no llegó o si el núcleo no manda el dato: tablero.js cuenta
  // entonces las tareas que ve en marcha.
  const enMarcha = () => {
    const b = S.bandeja;
    return { n: b && Number.isInteger(b.en_marcha_n) ? b.en_marcha_n : null, objetivo: b && Number.isInteger(b.objetivo) ? b.objetivo : 0 };
  };
  // ¿Hay algo que Claude esté haciendo ahora, una tarea o una conversación? Lo dice el Feed vacío.
  const hayEnMarcha = () => (enMarcha().n || 0) > 0 || S.chat.sesiones.some(enCurso);
  const firmaTablero = () => `${pendientes()}|${enElFeed()}|${enMarcha().n}|${JSON.stringify((S.bandeja && S.bandeja.esperando) || {})}`;

  // --- avisos del navegador ---------------------------------------------------
  // Con la bandeja abierta (en otra pestaña o en otra vista), una pregunta nueva sale como
  // notificación y el título de la pestaña lleva cuántas hay. El permiso se pide una vez, en el
  // primer toque dentro de la app, nunca al cargar. Con el móvil bloqueado o la PWA cerrada, el aviso lo da
  // Web Push: el núcleo lo envía y `sw.js` lo enseña. Esto de aquí queda para el título
  // y para los navegadores sin push.
  const NOTIF = typeof window.Notification === "function";
  const PUSH = NOTIF && "serviceWorker" in navigator && "PushManager" in window;
  // iPhone: solo hay push con la Bandeja instalada en la pantalla de inicio (PWA).
  const ES_IOS = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const INSTALADA = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const TITULO = document.title || "Scroll Builder";
  const avisadas = new Set();
  let avisosListos = false;
  let numeroIcono = null;
  const permiso = () => (NOTIF ? Notification.permission : "denied");
  // Cuántas cosas esperan: las cartas del Feed, las mismas que dice su pestaña; sin Feed (o mientras carga), la Bandeja.
  const enElFeed = () => {
    const d = EXT.registro.get("cartas");
    if (!d || typeof d.cuantas !== "function") return pendientes();
    try { const n = d.cuantas(); return Number.isInteger(n) ? n : pendientes(); } catch (e) { console.error("bandeja: cuantas", e); return pendientes(); }
  };
  // De esas, las que la persona aún no ha visto (novedades.js): las que cuentan el título, el icono y los avisos.
  const publicaciones = () => {
    const d = EXT.registro.get("cartas");
    try { return (d && typeof d.publicaciones === "function" && d.publicaciones()) || null; } catch (e) { console.error("bandeja: publicaciones", e); return null; }
  };
  const NOVEDADES = window.SBN_NOVEDADES.crear({
    publicaciones: () => publicaciones() || [],
    visto: () => (S.bandeja && Array.isArray(S.bandeja.feed_visto) ? S.bandeja.feed_visto : []),
    mirando: () => !!(S.dentro && S.listo && !document.hidden && window.SBT && SBT.vista() === "cartas" && publicaciones()),
    enviar: async (claves) => {
      cerrarAvisosFeed();
      const r = await api("/api/feed/visto", { metodo: "POST", cuerpo: { claves } });
      if (S.bandeja && r && Array.isArray(r.visto)) S.bandeja.feed_visto = r.visto;
    },
  });
  // Los avisos del Feed que este dispositivo tiene en pantalla: al verlo, sobran. Los demás dispositivos los cierra el PC.
  const avisosPropios = new Set();
  async function cerrarAvisosFeed() {
    for (const n of avisosPropios) n.close();
    avisosPropios.clear();
    try {
      const reg = PUSH && await navigator.serviceWorker.getRegistration();
      for (const n of reg ? await reg.getNotifications() : []) if (n.data && typeof n.data.mazo === "string") n.close();
    } catch (_) { /* sin service worker no hay avisos que cerrar */ }
  }
  const abrirFeed = () => { if (!S.listo || !window.SBT || SBT.vista() !== "cartas") return; cerrarAvisosFeed(); NOVEDADES.abrir(); ponerTitulo(); };
  let ultimaActividad = 0, revisarLuego = 0;
  // `scroll` no vale: también salta cuando la página se mueve sola. Sí dice que hay que mirar qué ha quedado en pantalla.
  let alParar = 0;
  document.addEventListener("scroll", () => { clearTimeout(alParar); alParar = setTimeout(() => { if (S.listo && window.SBT && SBT.vista() === "cartas") ponerTitulo(); }, 250); }, { capture: true, passive: true });
  for (const ev of ["pointerdown", "pointermove", "touchmove", "keydown", "wheel"]) {
    document.addEventListener(ev, () => {
      if (Date.now() - ultimaActividad < 1000) return;
      ultimaActividad = Date.now();
      setTimeout(() => { if (S.listo && window.SBT && SBT.vista() === "cartas") { NOVEDADES.actividad(); ponerTitulo(); } }, 1000); // al acabar de moverse: lo que quedó en pantalla
    }, { capture: true, passive: true });
  }
  function ponerTitulo() {
    clearTimeout(revisarLuego);
    revisarLuego = setTimeout(() => { NOVEDADES.revisar(); numerar(); }, 0); // con el Feed ya pintado: qué queda en pantalla
    numerar();
  }
  function numerar() {
    const n = !S.dentro ? 0 : publicaciones() ? NOVEDADES.cuantas() : enElFeed();
    const titulo = n ? `(${n}) ${TITULO}` : TITULO;
    if (document.title !== titulo) document.title = titulo;
    // El número del icono de la app instalada (en Android el sistema enseña un punto con el aviso).
    if (n === numeroIcono || !("setAppBadge" in navigator)) return;
    numeroIcono = n;
    (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => null);
  }
  // Con la app en segundo plano, el número lo cambia `sw.js`: al volver se pone otra vez el de aquí.
  document.addEventListener("visibilitychange", () => { if (!document.hidden && S.dentro) { numeroIcono = null; abrirFeed(); ponerTitulo(); quitarAviso(); } });
  // Con la app delante, el aviso ya ha hecho su trabajo.
  async function quitarAviso() {
    if (!PUSH || document.hidden) return;
    try { for (const n of await (await navigator.serviceWorker.ready).getNotifications()) n.close(); } catch (_) { /* sin service worker */ }
  }
  const primeraImagen = (qs) => {
    for (const q of qs || []) for (const o of (q && q.options) || []) if (o && /^[0-9a-f]{32}$/.test(String(o.imagen || ""))) return o.imagen;
    return null;
  };
  function avisarNuevas() {
    const b = S.bandeja;
    if (!b) return;
    const nuevas = [];
    for (const it of delChat(b)) if (!avisadas.has(`c:${it.id}`)) { avisadas.add(`c:${it.id}`); nuevas.push({ it, chat: true }); }
    for (const it of b.preguntas) { const k = `t:${it.id}|${it.text || ""}`; if (!avisadas.has(k)) { avisadas.add(k); nuevas.push({ it, chat: false }); } }
    if (!avisosListos) { avisosListos = true; return; } // lo que ya estaba al abrir no avisa
    if (S.push) return; // el aviso ya lo manda Web Push, también con la pestaña oculta
    if (permiso() !== "granted" || avisosApagados() || (!document.hidden && nodoB.isConnected)) return; // ya la está mirando
    nuevas.sort((a, b2) => Number(!!b2.it.conImagen) - Number(!!a.it.conImagen));
    if (nuevas.length) notificar(nuevas[0].it, nuevas[0].chat);
  }
  // Una sola notificación, que va cambiando: cuántas consultas hay y la última (lo mismo que manda `webpush.py`).
  function notificar(it, chat) {
    const img = chat && it.conImagen ? primeraImagen(it.questions) : null;
    const red = it.redaccion; // la del editor del Feed, como en la carta
    const nombre = (red && red.titulo) || it.title;
    const cual = chat ? (it.bloqueoPc ? `Acción en tu PC: ${nombre}` : it.conImagen ? `Elige concepto: ${nombre}` : `Pregunta en «${nombre}»`) : `Pregunta para ti: ${nombre}`;
    const cuantas = enElFeed();
    const titulo = cuantas === 1 ? "1 consulta en el Feed" : `${cuantas} consultas en el Feed`;
    const opciones = { body: cual.slice(0, 180), tag: "sb-feed", renotify: true, icon: img ? `/api/visuales/${img}` : "/static/icon-192.png" };
    if (img) opciones.image = `/api/visuales/${img}`;
    try {
      const n = new Notification(titulo, opciones);
      avisosPropios.add(n);
      n.addEventListener("click", () => {
        window.focus();
        if (chat) abrirSesion(it.session); else if (window.SBT) SBT.irAPregunta(it.id); else enfocarTarjeta(it.id);
        n.close();
      });
    } catch (_) { /* Android: sin service worker no hay `new Notification`; queda el título */ }
  }
  // Los avisos vienen encendidos en cada dispositivo. El navegador exige que la persona acepte su permiso y que se pida
  // tras un toque suyo: se pide una vez, en el primero que da dentro de la app. Apagarlos en Ajustes se recuerda aquí.
  const CLAVE_AVISOS = "sb-avisos"; // "no": apagados; "pedido": el permiso ya se pidió solo una vez
  const recuerdoAvisos = () => { try { return localStorage.getItem(CLAVE_AVISOS) || ""; } catch (_) { return "pedido"; } }; // sin memoria no se insiste
  const recordarAvisos = (v) => { try { localStorage.setItem(CLAVE_AVISOS, v); } catch (_) { /* sin almacenamiento */ } };
  const avisosApagados = () => recuerdoAvisos() === "no";
  async function encenderAvisos() {
    recordarAvisos("pedido");
    try { await Notification.requestPermission(); } catch (_) { /* nada */ }
    if (PUSH && permiso() === "granted" && !avisosApagados()) {
      try { await suscribirPush(true); } catch (_) { S.push = false; aviso("No se pudieron activar los avisos en este dispositivo"); }
    }
    if (escribiendo()) S.alSoltar.add(pintarBandeja); else pintarBandeja();
    avisosCambio();
  }
  async function apagarAvisos() {
    recordarAvisos("no");
    S.push = false;
    avisosCambio();
    if (!PUSH) return;
    try {
      const sub = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
      if (!sub) return;
      await api("/api/push/baja", { metodo: "POST", cuerpo: { endpoint: sub.endpoint } });
      await sub.unsubscribe();
    } catch (_) { aviso("No se pudieron apagar los avisos: vuelve a intentarlo"); recordarAvisos("pedido"); S.push = true; avisosCambio(); }
  }
  document.addEventListener("click", (ev) => {
    if (!PUSH || !ev.isTrusted || !S.dentro || !S.pushIniciado || permiso() !== "default" || recuerdoAvisos()) return;
    if (window.SBBV && SBBV.activa()) return; // en la bienvenida, no: aún no hay nada de lo que avisar
    if (ev.target.closest && ev.target.closest(".aj-avisos, .b-avisos-caja")) return; // su propio interruptor ya lo pide
    encenderAvisos();
  }, true);
  function botonAvisos() {
    if (ES_IOS && !INSTALADA) {
      return h("div", { class: "b-avisos-caja" }, h("span", { class: "hint" }, "Para recibir avisos en este dispositivo: Compartir → Añadir a pantalla de inicio, y abre Scroll Builder desde ahí."));
    }
    if (!NOTIF || permiso() === "denied" || avisosApagados() || (permiso() === "granted" && (!PUSH || S.push))) return null;
    const titulo = PUSH ? "Recibir avisos en este dispositivo cuando haya algo en el Feed" : "Una notificación cuando llegue una pregunta, aunque estés en otra pestaña";
    const b = h("button", { class: "btn sm b-avisos", type: "button", title: titulo }, PUSH ? "Avisarme en este dispositivo" : "Avisarme en este navegador");
    b.addEventListener("click", () => { b.disabled = true; encenderAvisos(); });
    return h("div", { class: "b-avisos-caja" }, b);
  }
  // Chrome y Edge ofrecen instalar la app con este evento: se guarda para el botón «Instalar la app» de Ajustes.
  let instalar = null;
  const avisosCambio = () => window.dispatchEvent(new Event("sb-avisos"));
  window.addEventListener("beforeinstallprompt", (ev) => { ev.preventDefault(); instalar = ev; avisosCambio(); });
  window.addEventListener("appinstalled", () => { instalar = null; avisosCambio(); });
  function botonInstalar() {
    if (!instalar || INSTALADA) return null;
    const b = h("button", { class: "btn sm", type: "button" }, "Instalar la app");
    b.addEventListener("click", async () => {
      const ev = instalar;
      instalar = null; // el navegador solo deja usarlo una vez
      try { await ev.prompt(); await ev.userChoice; } catch (_) { /* nada */ }
      avisosCambio();
    });
    return b;
  }
  function botonProbar() {
    const b = h("button", { class: "btn sm", type: "button" }, "Enviar una prueba");
    b.addEventListener("click", async () => {
      b.disabled = true;
      try { const r = await api("/api/push/probar", { metodo: "POST" }); aviso(r.enviados ? "Prueba enviada" : "La prueba no ha llegado a ningún dispositivo"); }
      catch (_) { aviso("No se pudo enviar la prueba"); }
      b.disabled = false;
    });
    return b;
  }
  // En Ajustes: con Feed, la vista Bandeja no existe. En un iPhone sin instalar no hay `Notification`: ahí sale cómo instalarla.
  if (NOTIF || (ES_IOS && !INSTALADA)) registrarSeccion("ajustes", { id: "avisos", orden: 5, montar(donde) {
    let ocupado = false;
    const pintar = () => {
      const bloqueados = NOTIF && permiso() === "denied";
      const activos = NOTIF && permiso() === "granted" && !avisosApagados() && (!PUSH || !!S.push);
      const explica = bloqueados ? "Los avisos están bloqueados aquí. Ábrelos en los permisos de esta página, en el candado junto a la dirección."
        : NOTIF && permiso() === "default" && !avisosApagados() ? "Falta tu permiso: enciéndelo y acepta."
        : NOTIF && S.push === false && !avisosApagados() ? "No se han podido activar aquí. Enciéndelo para probar otra vez."
        : "Cuando hay algo en el Feed, también con la app cerrada.";
      const sw = NOTIF && !bloqueados ? h("button", {
        type: "button", role: "switch", class: "au-sw" + (activos ? " on" : ""), "aria-checked": String(activos), "aria-label": "Avisos en este dispositivo",
        onclick: async () => {
          if (ocupado) return;
          ocupado = true;
          try { await (activos ? apagarAvisos() : encenderAvisos()); } finally { ocupado = false; }
        },
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))) : null;
      const botones = [activos && PUSH ? botonProbar() : null, NOTIF ? null : botonAvisos(), botonInstalar()].filter(Boolean);
      poner(donde, h("section", { class: "aj-bloque aj-avisos", "aria-label": "Avisos" },
        h("header", { class: "aj-cab" }, h("h2", {}, "Avisos")),
        NOTIF ? h("div", { class: "au-opcion" }, h("span", { class: "au-txt" }, h("b", {}, "Avisos en este dispositivo"), h("small", {}, explica)), sw) : null,
        botones.length ? h("div", { class: "aj-avisos-b" }, ...botones) : null));
    };
    pintar();
    window.addEventListener("sb-avisos", pintar); // también con Ajustes cerrado: su nodo se guarda y no se vuelve a montar
  } });

  // --- Web Push ------------------------------------------------------------------
  const aBytes = (b64) => Uint8Array.from(atob(b64.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(b64.length / 4) * 4, "=")), (c) => c.charCodeAt(0));
  // Suscribe este dispositivo y se lo cuenta al núcleo (idempotente: se repite en cada arranque).
  // `probar`: la primera vez, una notificación de prueba para que el usuario vea que llega.
  // Si no se llega al PC (un corte al abrir desde un aviso), queda pendiente y `hayConexion` la repite.
  let pushSinPc = false;
  async function suscribirPush(probar) {
    try { await enlazarPush(probar); } catch (e) {
      // Solo un fallo de conexión: con otro (un 500), la propia respuesta cuenta como «hay conexión» y no pararía.
      pushSinPc = !!e && (e.status === 0 || COLA.sinPc(e.status));
      throw e;
    }
  }
  async function reenlazarPush() {
    pushSinPc = false;
    if (!S.dentro || permiso() !== "granted" || avisosApagados()) return;
    try { await suscribirPush(false); } catch (_) { return; } // sigue sin verse el PC: la próxima vez que conteste
    pushCambiado();
  }
  // Sin pisar a quien ya está escribiendo.
  function pushCambiado() {
    avisosCambio();
    if (escribiendo()) S.alSoltar.add(pintarBandeja);
    else pintarBandeja();
  }
  async function enlazarPush(probar) {
    // `ready` no falla nunca: si el service worker no se registró, se quedaría esperando para siempre.
    const reg = await Promise.race([navigator.serviceWorker.ready, new Promise((_, mal) => setTimeout(mal, 10000))]);
    let sub = await reg.pushManager.getSubscription();
    if (!sub) {
      const { clave } = await api("/api/push/clave");
      sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: aBytes(clave) });
    }
    await api("/api/push/suscribir", { metodo: "POST", cuerpo: sub.toJSON() });
    S.push = true;
    if (probar) await api("/api/push/probar", { metodo: "POST" }).catch(() => null); // ya está suscrito: sin la prueba, siguen encendidos
  }
  // `mazo`: la clave de la tarjeta que abre el aviso en la Bandeja alternativa, o "" si eran varias.
  // `vista`: el id de una vista de extensión (su `alAbrir("aviso")` corre antes de abrirla).
  function abrirDeAviso(sesion, tarea, mazo, vista) {
    if (window.SBCARTAS && window.SBCARTAS.despejar) window.SBCARTAS.despejar();
    if (typeof vista === "string" && EXT.alias.has(vista)) { const vieja = vista; vista = EXT.alias.get(vista); if (EXT.registro.get(vista)?.alAbrir) { try { EXT.registro.get(vista).alAbrir("alias", vieja); } catch (e) { console.error("bandeja: alAbrir", vista, e); } } }
    if (typeof vista === "string" && vista && EXT.registro.has(vista) && window.SBT) {
      const d = EXT.registro.get(vista);
      if (typeof d.alAbrir === "function") { try { d.alAbrir("aviso"); } catch (e) { console.error("bandeja: alAbrir", vista, e); } }
      SBT.setView(vista, { origen: "aviso" });
    } else if (typeof mazo === "string" && !EXT.bandeja && window.SBT && EXT.registro.has("cartas")) {
      // El aviso de una carta abre el Feed en su publicación (nunca la carta a pantalla completa); con varias, solo el Feed.
      SBT.setView("cartas", { origen: "aviso" });
      if (mazo) { const abrir = (n) => { if (!(window.SBCARTAS && window.SBCARTAS.ver(mazo)) && n < 10) setTimeout(() => abrir(n + 1), 400); }; setTimeout(() => abrir(0), 150); }
    } else if (typeof mazo === "string" && EXT.bandeja) {
      S.vistaB = "alterna";
      if (EXT.bandeja.enfocar) { try { EXT.bandeja.enfocar(mazo); } catch (e) { console.error("bandeja: enfocar", e); } }
      if (window.SBT) SBT.setView("bandeja");
      pintarBandeja();
    } else if (sesion) abrirSesion(sesion);
    else if (tarea) { if (window.SBT) SBT.irAPregunta(tarea); else enfocarTarjeta(tarea); pintarBandeja(); }
  }
  // Con la app ya abierta: el Feed sale con lo que tenía y se pone al día, con su señal en la barra de arriba.
  async function refrescarFeed() {
    refrescando++; aviso("");
    entranHasta = Date.now() + AVISO_ENTRA_MS;
    try { await cargarBandeja(); repintarTablero(); } catch (_) { /* el corte ya se avisa */ }
    finally { refrescando--; aviso(""); }
  }
  // La app estaba cerrada: `?abrir=` dice qué abrir.
  function atenderAbrir() {
    const abrir = new URLSearchParams(location.search).get("abrir");
    if (!abrir) return;
    const [tipo, ...resto] = abrir.split(":");
    const id = resto.join(":"); // las claves de las tarjetas llevan «:»
    history.replaceState(null, "", location.pathname);
    abrirDeAviso(tipo === "sesion" ? id : null, tipo === "tarea" ? id : null, tipo === "mazo" ? id : undefined, tipo === "vista" ? id : null);
  }
  async function iniciarPush() {
    if (!PUSH) return;
    try {
      await navigator.serviceWorker.register("/sw.js");
      navigator.serviceWorker.addEventListener("message", (ev) => { if (!ev.data || ev.data.tipo !== "abrir") return; abrirDeAviso(ev.data.sesion, ev.data.tarea, ev.data.mazo, ev.data.vista); if (typeof ev.data.mazo === "string") refrescarFeed(); });
      quitarAviso();
      if (permiso() === "granted" && !avisosApagados()) await suscribirPush(false); // el permiso ya estaba: se vuelve a enlazar sin avisar
    } catch (_) { if (!S.push) { S.push = false; avisosCambio(); } } // sin push: queda el aviso con Scroll Builder abierto
    if (S.push) pushCambiado(); // solo si quedó suscrito (sale el botón «Avisarme»)
  }
  // Con la pestaña oculta, tablero.js no sondea: la bandeja se mira cada 30 s para el «(2)» del título y los avisos
  // (el navegador puede espaciarlo hasta 1 min en segundo plano).
  RELOJ.cada("fondo", 30000, () => {
    if (!S.dentro) return;
    cargarBandeja().then((c) => { if (c) repintarTablero(); }).catch(() => null);
  }, { oculta: true });
  const delFiltro = (lista) => lista.filter((it) => !S.filtro || it.scope === S.filtro);

  // Los chips de empresa (con su recuento): fijos arriba en el PC y, en el móvil, dentro de «Opciones» de la Bandeja
  // alternativa. `tras`: lo que corre al elegir uno, antes de repintar.
  function chipsEmpresa(tras) {
    const b = S.bandeja || { preguntas: [] };
    const todas = [...b.preguntas, ...delChat(b), ...delJuicio(b)].filter(vivo);
    const ids = [...new Set([...S.scopes.map((s) => s.id), ...todas.map((i) => i.scope), ...extEmpresas(b)])].filter(Boolean);
    const n = (id) => todas.filter((i) => i.scope === id).length + extPendientesEn(b, id);
    const chip = (id, texto, num) => h("button", {
      class: `chip${S.filtro === id ? " on" : ""}`, type: "button", "aria-pressed": String(S.filtro === id),
      onclick: () => { S.filtro = id; try { localStorage.setItem("sb.scope", id); } catch (_) { /* nada */ } if (tras) tras(); pintarBandeja(); },
    }, id ? punto(colorScope(id)) : null, texto, h("span", { class: "n" }, String(num)));
    return [chip("", "Todas", todas.length + extPendientes(b)), ...ids.map((id) => chip(id, nombreScope(id), n(id)))];
  }
  function pintarChips() { chipsB.replaceChildren(...chipsEmpresa()); }

  // El mismo filtro de empresa en un desplegable, para la fila del contador de la Bandeja alternativa de una
  // extensión en el PC (sin la fila de chips). `clase`: la clase CSS que le pone la extensión.
  function desplegableEmpresa(clase) {
    const sel = h("select", { class: clase || "", "aria-label": "Empresa", onchange: () => {
      S.filtro = sel.value; try { localStorage.setItem("sb.scope", S.filtro); } catch (_) { /* nada */ } pintarBandeja();
    } });
    sel.actualizar = () => {
      const b = S.bandeja || { preguntas: [] };
      const todas = [...b.preguntas, ...delChat(b), ...delJuicio(b)].filter(vivo);
      const ids = [...new Set([...S.scopes.map((x) => x.id), ...todas.map((i) => i.scope), ...extEmpresas(b)])].filter(Boolean);
      const ops = [["", "Todas", todas.length + extPendientes(b)], ...ids.map((id) => [id, nombreScope(id), todas.filter((i) => i.scope === id).length + extPendientesEn(b, id)])];
      ops.forEach(([id, texto, num], i) => {
        const t = `${texto} · ${num}`;
        let o = sel.options[i];
        if (!o) { o = h("option", {}); sel.append(o); }
        if (o.value !== id) o.value = id;
        if (o.textContent !== t) o.textContent = t;
      });
      while (sel.options.length > ops.length) sel.remove(sel.options.length - 1);
      sel.value = S.filtro || "";
    };
    sel.actualizar();
    return sel;
  }

  // Cada bloque de «bandeja» pinta con los datos de ahora; un fallo suyo no rompe la Bandeja.
  function pintarSeccionesB(solo) {
    if (!S.bandeja) return;
    for (const d of solo ? [solo] : EXT.secciones.bandeja.values()) {
      if (typeof d.pintar !== "function") continue;
      try { d.pintar(ctxBandeja()); } catch (e) { console.error("bandeja: pintar la sección", d.id, e); }
    }
  }
  function pintarBandeja() { pintarLista(); pintarSeccionesB(); }
  function pintarLista() {
    S.sucioB = false;
    pintarChips();
    const b = S.bandeja;
    if (!b) { listaB.replaceChildren(h("div", { class: "loading" }, "Cargando Scroll Builder…")); return; }
    // La Bandeja alternativa de una extensión (p. ej. un mazo de tarjetas) es la vista principal; la lista de siempre, a un toque.
    const alterna = S.vistaB === "alterna" && !!EXT.bandeja;
    const clases = ["es-alterna", ...(EXT.bandeja && typeof EXT.bandeja.clase === "string" ? EXT.bandeja.clase.split(/\s+/).filter(Boolean) : [])];
    for (const c of clases) nodoB.classList.toggle(c, alterna);
    if (alterna) {
      try { EXT.bandeja.pintar(listaB, ctxBandeja()); return; }
      catch (e) { console.error("bandeja: falló la Bandeja alternativa", e); for (const c of clases) nodoB.classList.remove(c); } // sin ella, la lista de siempre
    }
    // Lo contestado en el Mazo (o en la Bandeja en mazo) con la petición aún en vuelo no se enseña: `vivo` lo quita.
    const chat = delFiltro(delChat(b)).filter(vivo);
    const preguntas = delFiltro(b.preguntas).filter(vivo);
    const imagenes = delFiltro(delJuicio(b)).filter((it) => !S.juzgadas[it.id] && vivo(it));
    const hijos = [];
    const extra = itemsExt(b);
    for (const it of extra) {
      try { const n = it.d.tarjeta(it.datos, b); if (n) hijos.push(n); }
      catch (e) { console.error("bandeja: falló el elemento", it.k, e); }
    }
    for (const [id, e] of Object.entries(S.enviadas)) {
      if (Date.now() - e.at > 15 * 60000) { delete S.enviadas[id]; continue; }
      hijos.push(h("div", { class: "infobox enviada" },
        h("span", { class: "tt" }, e.cancelada ? /*tr*/`${e.titulo || id} cancelada` : /*tr*/`${e.titulo || id} enviada. `, e.cancelada ? "" : e.fallo ? `No se pudo lanzar: ${e.fallo}` : "El equipo ya está con ella."),
        e.session ? h("button", { class: "btn sm", type: "button", onclick: () => abrirSesion(e.session) }, "Ver en el chat") : null,
        // El veredicto de una imagen no es una pregunta que escalar: sin control. El mismo nodo, para que un repintado no borre lo escrito.
        e.sinRegla || e.cancelada ? null : (e.npq ||= controlPregunta(e.chat ? { id, chat: e.chat } : { id })).caja,
        h("button", { class: "btn sm", type: "button", "aria-label": "Quitar aviso", onclick: () => { delete S.enviadas[id]; pintarBandeja(); } }, "×")));
    }
    const avisos = botonAvisos();
    if (EXT.bandeja) hijos.unshift(h("div", { class: "b-vista" }, h("button", { class: "btn sm", type: "button", onclick: () => ponerVistaB("alterna") }, `Ver como ${EXT.bandeja.nombre}`)));
    if (avisos) hijos.push(avisos);
    if (!preguntas.length && !chat.length && !imagenes.length && !extra.length) hijos.push(h("div", { class: "empty box" }, "Nada pendiente. El equipo sigue trabajando."));
    else if (preguntas.length || chat.length) hijos.push(h("div", { class: "grp" }, "Por decidir", h("span", { class: "n" }, String(preguntas.length + chat.length)), h("span", { class: "hint" }, chat.some((it) => it.conImagen) ? "· primero, elegir concepto" : "· la más antigua, primero")));
    // Las de las tareas y las de las conversaciones, juntas y por antigüedad; las de elegir
    // concepto (con imágenes), antes: frenan el trabajo del equipo.
    const juntas = [...preguntas.map((it) => ({ since: it.since, img: false, nodo: () => tarjeta(it) })), ...chat.map((it) => ({ since: it.since, img: !!it.conImagen, nodo: () => tarjetaChat(it) }))];
    juntas.sort((a, b2) => Number(b2.img) - Number(a.img) || String(a.since).localeCompare(String(b2.since)));
    for (const j of juntas) hijos.push(j.nodo());
    if (imagenes.length) {
      hijos.push(h("div", { class: "grp" }, "Por juzgar", h("span", { class: "n" }, String(imagenes.length)), h("span", { class: "hint" }, "· imágenes que Claude te enseñó: dile si va por ahí")));
      for (const it of imagenes) hijos.push(tarjetaImagen(it));
    }
    hijos.push(grupo("b-marcha", "En marcha", delFiltro(b.en_marcha), "el equipo trabaja en ellas ahora", (it) =>
      h("button", { class: "btn sm", type: "button", onclick: parar(() => abrirChatDeTarea(it.id, it.scope, it.title)) }, "Ver en el chat")));
    hijos.push(grupo("b-acciones", "Acciones tuyas", delFiltro(b.acciones_tuyas), "cosas que solo puedes hacer tú", (it) => botonesAplazar(it, true)));
    hijos.push(grupo("b-pospuestas", "Pospuestas", delFiltro(b.pospuestas), "vuelven solas en su fecha", null));
    listaB.replaceChildren(...hijos.filter(Boolean));
  }

  function ponerVistaB(v) {
    S.vistaB = v;
    try { localStorage.setItem("sb.bandeja.vista", v); } catch (_) { /* nada */ }
    pintarBandeja();
  }

  // Lo que la Bandeja alternativa de una extensión necesita de este módulo: datos y las acciones que ya existían
  // (responder, juzgar, posponer). Cada una escribe en el núcleo y no repinta: quien decide (la extensión) recarga
  // la bandeja cuando acaba. `seguir`: la página se cierra con algo sin enviar y la petición tiene que salir igualmente.
  // Lo propio de la extensión (descartar, devolver…) lo llama ella misma con `api`.
  // Además: `desplegableEmpresa(clase?)` (el filtro de empresa como <select> con su recuento; el nodo trae `actualizar()`),
  // `controlAdjuntos({adj, pintar, soloImagenes?})` + `liberarPrevias(lista)` (el control de imágenes del chat, para «Otra…»
  // de una tarjeta propia) y el último argumento `adjuntos` (ids o {id}) de `responderTarea` / `responderChat`.
  const conVersion = (it, extra) => ({ if_version: it.version, ...extra });
  function ctxBandeja() {
    const post = (ruta, cuerpo, seguir) => enviarAccion({ ruta, cuerpo, etiqueta: "Respuesta", texto: cuerpo && cuerpo.texto, seguir });
    return {
      get b() { return S.bandeja; }, get sinNombres() { return !S.scopesCargados && !S.scopesFallo; }, get filtro() { return S.filtro; }, h, poner, hace, punto, colorCss, nombreScope, colorScope, logoScope, dictado, vozPosible, api,
      aviso: avisoBreve, escribiendo, abrirSesion, pendientes,
      iconoVoz, soltar: soltarPendientes, botonAvisos,
      // Con la lista de siempre, la Bandeja se repinta al volver a ella: lo decidido en otra vista (el Mazo) ya no sale.
      repintar: () => { if (!(S.vistaB === "alterna" && EXT.bandeja)) S.sucioB = true; pintarChips(); ponerTitulo(); repintarTablero(); pintarSeccionesB(); }, usoNodo: nodoU,
      lista: () => ponerVistaB(/*id*/"lista"),
      quitarFiltro: () => { S.filtro = ""; try { localStorage.setItem("sb.scope", ""); } catch (_) { /* nada */ } pintarBandeja(); },
      desplegableEmpresa,
      filtros: (tras, clase) => h("div", { class: `filters${clase ? ` ${clase}` : ""}`, role: "group", "aria-label": "Empresa" }, ...chipsEmpresa(tras)),
      recargar: async () => { await cargarBandeja().catch(() => null); repintarTablero(); },
      controlAdjuntos, liberarPrevias,
      responderTarea: async (it, opcion, texto, seguir, adjuntos) => {
        const cuerpo = conVersion(it, {});
        if (opcion !== null && opcion !== undefined) cuerpo.option = opcion;
        if (texto) cuerpo.texto = texto;
        if (adjuntos && adjuntos.length) cuerpo.adjuntos = adjuntos;
        return post(`/api/tareas/${encodeURIComponent(it.id)}/responder`, cuerpo, seguir);
      },
      tuDecides: (it, seguir) => post(`/api/tareas/${encodeURIComponent(it.id)}/tu-decides`, conVersion(it, {}), seguir),
      posponerTarea: (it, hasta, seguir) => post(`/api/tareas/${encodeURIComponent(it.id)}/posponer`, conVersion(it, { hasta: hasta ? hasta.toISOString() : null }), seguir), // null: que vuelva ya
      responderChat: async (it, texto, respuestas, seguir, adjuntos) => { await responderPregunta(it.session, it.id, texto, respuestas, seguir, adjuntos); },
      // un grupo de preguntas seguidas de una conversación se contesta con UN mensaje que cierra todas (`respondeA` con la lista de ids).
      responderGrupo: async (its, texto, respuestas, seguir, adjuntos) => { await responderPregunta(its[0].session, its.map((i) => i.id), texto, respuestas, seguir, adjuntos); },
      devolverChat: async (it, texto, seguir) => { await responderPregunta(it.session, it.id, texto, [], seguir); },
      veredicto: (it, tipo, comentario, seguir) => juzgarVisual(it.session, { id: it.id }, tipo, comentario, seguir),
      textoRespuestas: window.SBP ? window.SBP.textoRespuestas : null,
    };
  }

  const abiertos = new Set();
  function grupo(clave, titulo, lista, pista, extra) {
    if (!lista.length) return null;
    const d = h("details", { class: "fold", open: abiertos.has(clave) },
      h("summary", { class: "grp" }, h("span", { class: "chev" }, "›"), titulo, h("span", { class: "n" }, String(lista.length)), h("span", { class: "hint" }, `· ${pista}`)),
      ...lista.map((it) => h("div", { class: "row", "data-open": it.id, role: "button", tabindex: "0", "aria-label": `${it.id} ${it.title}` },
        h("span", { class: "id" }, it.id),
        h("span", { class: "tt" }, it.title),
        h("span", { class: "meta" }, h("span", { class: "tag" }, punto(colorScope(it.scope)), nombreScope(it.scope)), extra ? extra(it) : null))));
    d.addEventListener("toggle", () => { if (d.open) abiertos.add(clave); else abiertos.delete(clave); });
    return d;
  }

  // Borrador por pregunta: si la tarea cambia de pregunta, no arrastra la respuesta de la anterior.
  const claveBorrador = (it) => `${it.id}|${it.text || it.title}`;

  // Un control que una extensión cuelga de cada pregunta (`BandejaExt.controlPregunta`, p. ej. «esto no me
  // lo preguntes»). `it` es {id} o {id, chat: {sesion, pregunta, respuesta?}} (una pregunta con
  // botones de una conversación, que no es una tarea). Devuelve {caja, it, pendiente(), guardar()}:
  // `pendiente()` dice si hay algo sin guardar y `guardar()` lo guarda antes de enviar la respuesta (false
  // si falla: entonces no se envía). Sin extensión no hay control y todo sigue igual.
  function controlPregunta(it) {
    let c = null;
    if (EXT.control) { try { c = EXT.control(it); } catch (e) { console.error("bandeja: control de la pregunta", e); } }
    if (c && c.caja) c.caja.setAttribute("data-control-pregunta", ""); // lo mira `escribiendo()`
    return { caja: null, pendiente: () => false, guardar: async () => true, it, ...(c || {}) };
  }

  // `ficha`: dentro de la ficha de la tarea (que ya enseña proyecto, título y pregunta): solo lo
  // que hace falta para contestar. `alEnviar` avisa de que la respuesta ya salió.
  function tarjeta(it, { ficha = false, alEnviar } = {}) {
    const clave = claveBorrador(it);
    const nombre = `${ficha ? "opf" : "op"}-${it.id}`;
    const estado = h("p", { class: "dc-estado", role: "status" });
    const otra = h("textarea", { class: "dc-otra", "data-borrador": "", placeholder: "Escribe o dicta tu respuesta", "aria-label": "Tu respuesta", rows: "3" });
    const voz = dictado(otra, it.session);
    voz.caja.hidden = true;
    const borrador = S.borradores[clave] || {};
    const elegida = () => (fs.querySelector("input:checked") || {}).value || null;
    const guardar = () => { S.borradores[clave] = { v: elegida(), texto: otra.value }; };

    const opcion = (valor, texto, extra, cls) => h("label", { class: `dc-op${cls ? ` ${cls}` : ""}` },
      h("input", { type: "radio", name: nombre, value: valor }),
      h("span", { class: "dc-txt" }, texto), extra);
    const opciones = it.options.map((texto, i) => opcion(String(i), texto,
      i === it.recommended ? window.SBPIEZAS.estrella() : null, i === it.recommended ? "rec" : ""));
    // El micro de «Otra…» elige la opción y empieza a grabar: responder hablando es un solo toque.
    const microOtra = vozPosible() ? h("button", {
      type: "button", class: "voz-mini", "aria-label": "Responder dictando", title: "Responder dictando",
      onclick: (ev) => {
        ev.preventDefault();
        fs.querySelector('input[value="otra"]').checked = true;
        mostrarOtra(); guardar(); voz.empezar();
      },
    }, iconoVoz("mic")) : null;
    opciones.push(opcion("otra", it.options.length ? "Otra…" : "Responder", microOtra));
    opciones.push(opcion("tu", "Tú decides", h("span", { class: "dc-nota" }, "lo decide el equipo")));
    const fs = h("fieldset", { class: "dc-ops" }, h("legend", { class: "sr" }, "Opciones"), ...opciones);
    // Las imágenes de «Otra…», con el mismo control que el chat (galería o cámara en el móvil).
    // Viven entre repintados en S.adjTarjetas, como el borrador del texto.
    const adjT = (S.adjTarjetas[clave] ||= []);
    const chipsT = h("div", { class: "c-adj dc-adj-chips" });
    const pintarAdjT = () => { poner(chipsT, ctlT.chips()); chipsT.hidden = !adjT.length; mostrarOtra(); };
    const ctlT = controlAdjuntos({ adj: adjT, pintar: pintarAdjT, soloImagenes: true });
    const cajaAdj = h("div", { class: "dc-adj", "data-adjuntos": "" },
      h("button", { class: "btn sm dc-adjuntar", type: "button", "aria-label": "Adjuntar imágenes a tu respuesta", onclick: ctlT.abrir }, /*tr*/"＋ Imagen"),
      ctlT.entrada, chipsT);
    otra.addEventListener("paste", (ev) => { // pegar una captura, como en el chat
      const fs2 = [...((ev.clipboardData && ev.clipboardData.files) || [])];
      if (fs2.length) { ev.preventDefault(); ctlT.anadir(fs2); }
    });
    const mostrarOtra = () => {
      const v = elegida();
      voz.caja.hidden = v !== "otra" && !(v && v !== "tu" && otra.value);
      cajaAdj.hidden = v !== "otra" && !adjT.length; // sale con «Otra…» o si ya hay imágenes puestas
      return v;
    };
    fs.addEventListener("change", () => { if (mostrarOtra() === "otra") otra.focus(); guardar(); });
    otra.addEventListener("input", guardar);
    if (borrador.v) { const r = fs.querySelector(`input[value="${CSS.escape(borrador.v)}"]`); if (r) r.checked = true; }
    if (borrador.texto) otra.value = borrador.texto;
    mostrarOtra();
    pintarAdjT();

    const npq = (S.npqs[ficha ? `ficha|${clave}` : clave] ||= controlPregunta(it)); // el mismo nodo entre repintados: no se pierde lo elegido
    const enviar = h("button", { class: "btn pri", type: "button", onclick: async () => {
      if (voz.activo()) {
        enviar.disabled = true;
        let completo = true;
        try { completo = await voz.acabar(); } finally { enviar.disabled = false; }
        if (!completo) { estado.textContent = "Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces."; return; }
      }
      const v = elegida();
      if (!v) { estado.textContent = "Elige una opción."; return; }
      const cuerpo = { if_version: it.version };
      let ruta;
      if (v === "tu") ruta = `/api/tareas/${encodeURIComponent(it.id)}/tu-decides`;
      else {
        ruta = `/api/tareas/${encodeURIComponent(it.id)}/responder`;
        const texto = otra.value.trim();
        if (ctlT.esperando()) { estado.textContent = "Espera a que acaben de subirse las imágenes."; return; }
        const listosT = ctlT.listos();
        if (v === "otra") { if (!texto && !listosT.length) { estado.textContent = "Escribe tu respuesta o adjunta una imagen."; return; } if (texto) cuerpo.texto = texto; }
        else { cuerpo.option = Number(v); if (texto) cuerpo.texto = texto; }
        if (listosT.length) cuerpo.adjuntos = listosT.map((a) => a.id);
      }
      enviar.disabled = true;
      estado.className = "dc-estado";
      if (npq.pendiente()) { // la regla se guarda con la pregunta aún abierta; si falla, no se envía
        estado.textContent = "Guardando la regla…";
        if (!(await npq.guardar())) { enviar.disabled = false; estado.className = "dc-estado mal"; estado.textContent = "No se guardó la regla; revísala o ábrela otra vez."; return; }
      }
      estado.textContent = "Enviando…";
      try {
        const r = await enviarAccion({ ruta, cuerpo, etiqueta: "Respuesta", texto: cuerpo.texto });
        delete S.borradores[clave];
        liberarPrevias(adjT); // enviada: las vistas previas locales ya no hacen falta
        delete S.adjTarjetas[clave];
        const run = (r && r.run && r.run.data) || {};
        // Contestada sin conversación (`run: null`): la respuesta era cancelarla y ya lo está.
        S.enviadas[it.id] = { at: Date.now(), session: run.session || null, fallo: run.status === "failed" ? run.error || "error" : null, cancelada: !!r && r.run === null };
        if (alEnviar) alEnviar(!!r); // false: guardada en la cola, sin conexión
        await cargarBandeja();
        repintarTablero();
      } catch (e) {
        enviar.disabled = false;
        estado.className = "dc-estado mal";
        if (e.status === 409) { estado.textContent = "La tarea cambió mientras la mirabas. Recargo Scroll Builder; tu respuesta sigue ahí."; setTimeout(() => { cargarBandeja().catch(() => null); if (ficha && window.SBT) SBT.recargar(); }, 1500); }
        else estado.textContent = e.message || "No se pudo enviar.";
      }
    } }, "Enviar");

    // Lo que Claude enseñó para esta pregunta (`question.visuales`). El usuario contesta aquí, no en el
    // hilo donde lo enseñó. Miniaturas en una tira de una altura (no empuja las opciones fuera de la pantalla);
    // al tocar una se abre el visor, donde se pasa de una a otra y se amplía para leer.
    const lista = window.SBV ? (it.visuales || []) : [];
    // Títulos de una misma galería suelen empezar igual («ABC-51 · Portada… (1/3)»): en la miniatura solo lo que los distingue.
    const comun = (() => {
      if (lista.length < 2) return 0;
      const ts = lista.map((v) => String(v.titulo || ""));
      let n = 0;
      while (n < ts[0].length && ts.every((t) => t[n] === ts[0][n])) n++;
      const corte = ts[0].slice(0, n).search(/\S*$/); // hasta el último espacio: no parte una palabra
      return corte > 0 ? corte : 0;
    })();
    const miniaturas = lista.map((v, i) => {
      const resto = String(v.titulo || "").slice(comun).trim();
      const c = window.SBV.tarjeta(v, { compacta: true, lista, i, corto: lista.length > 1 && !window.SBC ? (resto || String(i + 1)) : null }); // en el carrusel, el título entero
      c.listo(v);
      return c.el;
    });
    const soloImagenes = lista.every((v) => v.clase === "imagen");
    const una = lista.length === 1;
    const pista = soloImagenes ? `${lista.length} ${una ? "imagen" : /*tr*/"imágenes"} · toca ${una ? "para verla" : "una para verla"} en grande`
      : `${lista.length} ${una ? "visual" : "visuales"} · toca ${una ? "para verlo" : "uno para verlo"} en grande`;
    // Con varios, un carrusel (una a la vista, de izquierda a derecha); con uno, la tira de siempre.
    const carrusel = miniaturas.length > 1 && window.SBC ? window.SBC.carrusel({ diapositivas: miniaturas, nombre: "Lo que Claude te enseña" }) : null;
    const visuales = lista.length ? h("div", { class: "dc-vis" },
      h("p", { class: "dc-vis-cab" }, pista),
      carrusel ? carrusel.el : h("div", { class: "dc-visuales", role: "group", "aria-label": "Lo que Claude te enseña" }, ...miniaturas)) : null;
    const acciones = [fs, voz.caja, cajaAdj,
      h("div", { class: "dc-acts" }, enviar, ficha ? null : botonesAplazar(it, false)),
      npq.caja,
      estado];
    if (ficha) return h("article", { class: "dcard dc-ficha" }, visuales, ...acciones);
    return h("article", { class: "dcard", id: `card-${it.id}`, "data-id": it.id, style: `--sc:${colorCss(colorScope(it.scope), "var(--accent)")}` },
      h("div", { class: "dc-meta" }, punto(colorScope(it.scope)), nombreScope(it.scope), " · ",
        h("button", { class: "tlink", type: "button", "data-open": it.id, title: "Abrir la tarea" }, it.id),
        h("span", { class: "spacer" }), h("span", {}, hace(it.since))),
      h("h3", { class: `dc-q${(it.text || it.title).length > 180 ? " larga" : ""}` }, it.text || it.title),
      it.text ? h("p", { class: "dc-t" }, it.title) : null,
      visuales,
      ...acciones);
  }

  // La respuesta dentro de la ficha de una tarea. El mismo nodo entre repintados (no se pierde lo
  // elegido ni lo escrito); `firma` es la pregunta: si cambia, se rehace.
  const FICHAS = new Map();
  function preguntaFicha(id, version, pregunta) {
    const firma = JSON.stringify(pregunta);
    let f = FICHAS.get(id);
    if (!f || f.firma !== firma) {
      f = { firma, version, it: null, enviada: false, caja: h("div", { class: "preg-ficha" }) };
      FICHAS.set(id, f);
      cargarFicha(id, f);
    } else if (f.version !== version) {
      f.version = version;
      if (f.enviada) { f.enviada = false; f.it = null; } // cambió y sigue sin respuesta: se vuelve a ofrecer
      cargarFicha(id, f);
    }
    return f.caja;
  }
  async function cargarFicha(id, f) {
    try {
      const it = await api(`/api/tareas/${encodeURIComponent(id)}/pregunta`);
      if (f.it) { f.it.version = it.version; return; } // la misma pregunta: solo la versión con la que se envía
      f.it = it;
      poner(f.caja, [tarjeta(it, { ficha: true, alEnviar: (llego) => {
        f.enviada = true;
        poner(f.caja, [h("p", { class: "infobox", role: "status" }, llego ? /*tr*/"Respuesta enviada." : /*tr*/"Respuesta guardada: se enviará al volver la conexión.")]);
        if (window.SBT) SBT.recargar();
      } })]);
    } catch (e) {
      if (f.it) return;
      poner(f.caja, [h("p", { class: "dc-estado mal", role: "alert" }, /*tr*/"No se pudo cargar la pregunta."),
        h("button", { class: "btn sm", type: "button", onclick: () => cargarFicha(id, f) }, /*tr*/"Reintentar")]);
    }
  }

  // Estilo: contestar una pregunta o validar algo es la acción principal de su
  // tarjeta, así que sale una onda fina por el suelo de la tarjeta, desde el botón. La onda vive dentro de
  // su tarjeta y la tarjeta no se quita ni se repinta hasta que acaba (`fin`: 650 ms, o 400 ms con menos
  // movimiento, en los que solo se marca el suelo): si no, la onda saldría sobre la tarjeta siguiente. La onda
  // se ancla al suelo con `top:100%` (no con una medida: «Guardando…» hace crecer la tarjeta después).
  // `escribiendo()` es cierto mientras haya una `.dcard.pulsando`: ni el sondeo ni el tablero repintan. Quien
  // envía espera lo mayor entre su respuesta y `fin`; si falla, llama a `quitar`.
  function pulsoBandeja(carta, boton) {
    if (!carta || !carta.isConnected) return { fin: Promise.resolve(), quitar() {} };
    const quieto = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
    let capa = null;
    // `soltar`: tras un fallo, la tarjeta vuelve a estar libre y se repinta lo que el sondeo dejó esperando.
    const quitar = (soltar) => {
      carta.classList.remove("suelo-marcado", "pulsando"); if (capa) capa.remove(); capa = null;
      if (soltar === true) setTimeout(soltarPendientes, 0);
    };
    carta.classList.add("pulsando");
    if (quieto) {
      carta.classList.add("suelo-marcado");
    } else {
      const c = carta.getBoundingClientRect(), b = (boton || carta).getBoundingClientRect();
      const onda = h("span", { class: "c-onda", style: `left:${b.left + b.width / 2 - c.left - carta.clientLeft}px;top:100%` });
      capa = h("span", { class: "c-ondas", "aria-hidden": "true" }, onda);
      carta.append(capa);
    }
    const fin = new Promise((ok) => setTimeout(() => { quitar(); ok(); }, quieto ? 400 : 650));
    return { fin, quitar: () => quitar(true) };
  }

  // Una pregunta con botones que Claude dejó en una conversación: las mismas opciones que
  // en el chat, aquí donde el usuario decide, con el enlace a la conversación.
  const chatDe = (it) => ({ sesion: it.session, pregunta: (it.questions || []).map((q) => q.question).filter(Boolean).join(" / ") || it.title });
  function tarjetaChat(it) {
    const chat = chatDe(it);
    const npq = (S.npqs[it.id] ||= controlPregunta({ id: it.id, chat }));
    npq.it.chat = chat; // el control vive entre repintados; su pregunta y respuesta, las de esta tarjeta
    // En el móvil, una pregunta con contexto es una fila corta; la tarjeta entera vive en la hoja.
    if (MOVIL.matches && !it.conImagen && window.SBP.conContexto(it.questions)) return filaCorta(it, npq);
    const c = window.SBP.tarjeta({
      id: it.id, sesion: it.session, preguntas: it.questions, colgadas: it.colgadas, total: it.colgadasTotal, dias: it.diasEsperando, objetivos: it.objetivos,
      conAdjuntos: true,
      enviar: enviarChat(it, npq, chat, () => c.el),
    });
    // Con contexto para decidir manda la pregunta, que lleva su propio título: el de la conversación
    // pasa a la fila de meta, y los días parados ya van en el contador de «Lo que cuelga».
    const conCtx = c.el.classList.contains("con-ctx");
    const espera = conCtx && (it.colgadas || []).length ? "" : textoEspera(it.diasEsperando);
    return h("article", { class: `dcard pq-b${it.conImagen ? " pq-concepto" : ""}`, "data-pregunta": it.id, style: `--sc:${colorCss(colorScope(it.scope), "var(--accent)")}` },
      h("div", { class: `dc-meta${conCtx ? " con-conv" : ""}` }, punto(colorScope(it.scope)), nombreScope(it.scope), " · ",
        h("button", { class: `tlink${conCtx ? " pq-conv" : ""}`, type: "button", title: conCtx ? `Abrir la conversación: ${it.title}` : "Abrir la conversación", onclick: () => abrirSesion(it.session) }, conCtx ? it.title : "Conversación"),
        it.task ? [" · ", h("button", { class: "tlink", type: "button", "data-open": it.task, title: "Abrir la tarea" }, it.task)] : null,
        h("span", { class: "spacer" }), h("span", {}, hace(it.since))),
      it.conImagen || it.bloqueoPc || espera ? h("div", { class: "pq-marcas" },
        it.conImagen ? h("span", { class: "pill esp" }, "Elige concepto") : null,
        it.bloqueoPc ? h("span", { class: "pill pc" }, "Acción en tu PC") : null,
        espera ? h("span", { class: "pill larga" }, espera) : null) : null,
      conCtx ? null : h("h3", { class: "dc-q" }, it.title),
      c.el,
      npq.caja);
  }

  // Lo que pasa al enviar la respuesta de una pregunta de conversación (la tarjeta de la lista y la hoja móvil).
  // `elTarjeta` da la tarjeta de la pregunta: en la lista la onda vive en su `.dcard`; la hoja no lo pasa y su botón saca la suya.
  const enviarChat = (it, npq, chat, elTarjeta) => async (texto, respuestas, adjuntos) => {
    if (npq.pendiente() && !(await npq.guardar())) throw new Error("No se guardó la regla; revísala o ábrela otra vez."); // con la pregunta aún abierta; si falla, no se envía
    chat.respuesta = texto;
    const el = elTarjeta && elTarjeta();
    const carta = el && el.closest(".dcard");
    const pulso = carta ? pulsoBandeja(carta, el.querySelector(".pq-acts .btn.pri")) : { fin: Promise.resolve(), quitar() {} }; // la hoja saca la onda de su propio botón
    try { await responderPregunta(it.session, it.id, texto, respuestas, undefined, adjuntos); } catch (e) { pulso.quitar(); throw e; }
    await pulso.fin; // la tarjeta sigue ahí hasta que acaba la onda
    S.enviadas[it.id] = { at: Date.now(), session: it.session, fallo: null, titulo: `Respuesta en «${it.title}»`, chat };
    await cargarBandeja().catch(() => null);
    repintarTablero();
  };

  // En el móvil la pregunta con contexto es una fila corta, con lo justo para
  // decidir si abrirla (meta, título, lo que desbloquea y lo recomendado). Al tocarla, la hoja a pantalla completa.
  const MOVIL = window.matchMedia("(max-width: 760px)");
  MOVIL.addEventListener("change", () => { if (!S.bandeja) return; if (HOJA.abierta) S.sucioB = true; else pintarBandeja(); }); // con la hoja abierta, se repinta al cerrarla
  const HOJA = { abierta: null };
  const diasTxt = (d) => (d > 0 ? `${d} ${d === 1 ? "día" : "días"}` : "desde hoy");
  function filaCorta(it, npq) {
    const preguntas = it.questions || [];
    const q0 = preguntas[0] || {};
    const total = Math.max(Number(it.colgadasTotal || 0), (it.colgadas || []).length);
    const rec = (q0.options || []).find((o) => window.SBP.esRec(o.label));
    const desbloquea = total ? `Desbloquea ${total} ${total === 1 ? "tarea" : "tareas"} · ${diasTxt(Number(it.diasEsperando || 0))}` : q0.desbloquea ? `Desbloquea: ${q0.desbloquea}` : "";
    const meta = h("span", { class: "pq-cm" }, punto(colorScope(it.scope)), nombreScope(it.scope), it.task ? ` · ${it.task}` : "", ` · ${hace(it.since)}`, preguntas.length > 1 ? /*tr*/` · ${preguntas.length} preguntas` : "");
    const abrir = h("button", { class: "pq-abrir", type: "button", "aria-haspopup": "dialog", "aria-label": `Abrir la pregunta: ${q0.question || it.title}` },
      meta,
      h("span", { class: "pq-ct" }, q0.question || it.title),
      desbloquea ? h("span", { class: "pq-cd" }, desbloquea) : null,
      rec ? h("span", { class: "pq-cr" }, h("b", {}, "Recomendada:"), ` ${window.SBP.limpia(rec.label)}`) : null,
      h("span", { class: "pq-cf", "aria-hidden": "true" }, "›"));
    abrir.addEventListener("click", () => abrirHoja(it, npq, abrir));
    return h("article", { class: "dcard pq-b pq-corta", "data-pregunta": it.id, style: `--sc:${colorCss(colorScope(it.scope), "var(--accent)")}` }, abrir, npq.caja);
  }
  function abrirHoja(it, npq, disparador) {
    if (HOJA.abierta) return;
    const chat = npq.it.chat;
    const meta = [nombreScope(it.scope), it.task].filter(Boolean).join(" · "); // la antigüedad ya va en la fila de la lista y en los días del contador
    HOJA.abierta = window.SBP.hoja({
      id: it.id, preguntas: it.questions, colgadas: it.colgadas, total: it.colgadasTotal, dias: it.diasEsperando, meta,
      enviar: enviarChat(it, npq, chat),
      alCerrar: () => { HOJA.abierta = null; if (S.sucioB) pintarBandeja(); },
    });
    if (disparador) HOJA.abierta.el.dataset.desde = it.id;
  }

  // Una imagen que Claude enseñó en una conversación y el usuario aún no juzgó: su miniatura con
  // de dónde sale, los tres botones del veredicto y el enlace a la conversación. Juzgar la reactiva.
  function tarjetaImagen(it) {
    const clase = it.clase || "imagen";
    const v = { id: it.id, clase, titulo: it.titulo, nota: it.nota, origen: it.origen, modelo: it.modelo, url: it.url, vista: it.vista, nombre: it.nombre };
    const ver = h("button", { class: "vj-img", type: "button", "aria-label": `Ver en grande: ${it.titulo}`, onclick: () => window.SBV.abrir(v) },
      h("img", { src: `/api/visuales/${it.id}`, alt: it.titulo, loading: "lazy", decoding: "async" }));
    // Lo que no es una imagen se ve con la tarjeta del chat en miniatura.
    let pieza = ver;
    if (clase !== "imagen") {
      if (clase === "url") pieza = window.SBV.portada(v);
      else { const c = window.SBV.tarjeta(v, { compacta: true }); c.listo(v); pieza = c.el; }
    }
    const j = window.SBV.juicio(v, {
      cualquiera: true,
      juzgar: async (vis, tipo, comentario) => {
        await juzgarVisual(it.session, vis, tipo, comentario);
        S.enviadas[it.id] = { at: Date.now(), session: it.session, fallo: null, titulo: `Veredicto sobre «${it.title}»`, sinRegla: true };
        await cargarBandeja().catch(() => null);
        repintarTablero();
      },
      ya: (id) => S.juzgadas[id] || null,
    });
    return h("article", { class: "dcard vj", "data-visual": it.id, style: `--sc:${colorCss(colorScope(it.scope), "var(--accent)")}` },
      h("div", { class: "vj-cuerpo" },
        pieza,
        h("div", { class: "vj-datos" },
          window.SBV.sello(v),
          h("h3", { class: "dc-q" }, it.titulo),
          h("p", { class: "vj-meta" }, h("span", { class: "tag" }, punto(colorScope(it.scope)), nombreScope(it.scope)), ` · ${it.title} · ${hace(it.since)}`),
          it.nota ? h("p", { class: "vj-nota" }, it.nota) : null)),
      j,
      h("div", { class: "vj-pie" }, h("button", { class: "btn sm", type: "button", onclick: () => abrirSesion(it.session) }, "Abrir conversación")));
  }

  // El veredicto sobre una imagen: `ajustar` es un mensaje a su conversación (la reactiva); `esta` y `descartar` solo se registran. `esta`, `ajustar` (con
  // qué cambiar) o `descartar`. El servidor lo apunta una vez por imagen (409 si ya lo hay).
  async function juzgarVisual(sid, v, tipo, comentario, seguir) {
    let r;
    try { r = await enviarAccion({ ruta: `/api/visuales/${encodeURIComponent(v.id)}/veredicto`, cuerpo: { sesion: sid, tipo, comentario }, etiqueta: "Veredicto", texto: comentario, seguir }); }
    catch (e) { if (e && e.status === 409) { S.juzgadas[v.id] = "ya"; cargarBandeja().then(repintarTablero).catch(() => null); } throw e; }
    S.juzgadas[v.id] = tipo;
    if (r && S.chat.sesion === sid) {
      if (r.run && !S.chat.turnos.has(r.run.id)) anadirTurno({ run: r.run.id, status: r.run.data.status, texto: r.run.data.prompt, steps: [], error: r.run.data.error, prompt: r.run.data.prompt, createdAt: r.run.data.createdAt, adjuntos: [], inyectado: !!r.run.data.inyectado, sola: !!r.run.data.dejaPendientes });
      escuchar(sid);
      abajo(true);
    }
    return r;
  }
  const opcionesVisual = (guardado) => ({
    entra: !guardado,
    comentar: comentarVisual,
    juzgar: (v, tipo, comentario) => juzgarVisual(S.chat.sesion, v, tipo, comentario),
    ya: (id) => S.juzgadas[id] || (S.bandeja && S.bandeja.veredictos && S.bandeja.veredictos[id]) || null,
  });

  // Contesta a una pregunta con botones: un mensaje normal a la conversación que lleva a cuál
  // contesta (`respondeA`) y lo elegido, para que la tarjeta salga respondida al recargar.
  async function responderPregunta(sid, tool, texto, respuestas, seguir, adjuntos) {
    const ids = (adjuntos || []).map((a) => (typeof a === "string" ? a : a.id));
    const varias = Array.isArray(tool); // un grupo de preguntas, una sola respuesta
    const primera = varias ? tool[0] : tool;
    // Por la cola de reintento (como el chat): si el PC se reinicia o no contesta, la respuesta queda guardada y sale
    // sola al volver, sin un 409 «ya tiene respuesta» (lleva su `cid`). `r` es null si quedó guardada.
    const r = await enviarSeguro({ ruta: `/api/sesiones/${encodeURIComponent(sid)}/mensajes`, cuerpo: { texto, respondeA: tool, respuestas, ...(ids.length ? { adjuntos: ids } : {}) }, texto, sesion: sid, seguir });
    for (const t of varias ? tool : [tool]) S.chat.respuestas.set(t, { texto, respuestas });
    if (r && r.proyectos) window.SBN.proyectosCambiados(); // se quitó o recuperó uno desde su tarjeta
    if (r && S.chat.sesion === sid) {
      if (r.run && !S.chat.turnos.has(r.run.id)) anadirTurno({ run: r.run.id, status: r.run.data.status, texto, steps: [], error: r.run.data.error, prompt: r.run.data.prompt, createdAt: r.run.data.createdAt, adjuntos: r.run.data.adjuntos || [], respondeA: primera, ...(varias ? { tambienRespondeA: tool.slice(1) } : {}), respuestas, inyectado: !!r.run.data.inyectado });
      escuchar(sid);
      abajo(true);
    }
    return r;
  }

  function mananaA9() {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d;
  }

  // Los campos de fecha, los tres igual. Lo tecleado espera a salir o a Intro (el año ya «vale» con la primera cifra,
  // 0002); lo elegido en el calendario se guarda al elegirlo; y lo que quede pendiente sale al ocultarse o cerrarse la
  // página. `guardar(alIrse, salida)` comprueba la fecha y no repite la que ya envió.
  const TECLA_DE_FECHA = /^(\d|Backspace|Delete|Arrow(Up|Down)|Page(Up|Down)|Home|End|Unidentified)$/;
  function campoFecha(campo, guardar) {
    if (campo.guardarAlIrse) return;
    let tecleando = false;
    campo.guardarAlIrse = () => guardar(true);
    const delRaton = () => { tecleando = false; };
    campo.addEventListener("focus", delRaton);
    campo.addEventListener("pointerdown", delRaton);
    campo.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { tecleando = false; guardar(false); } // sin preventDefault: Intro abre el calendario desde su icono
      else if (TECLA_DE_FECHA.test(ev.key) && !ev.altKey && !ev.ctrlKey && !ev.metaKey) tecleando = true;
      else if (ev.key === " " || ev.key === "F4" || ev.altKey) tecleando = false; // abren el calendario
    });
    campo.addEventListener("change", () => { if (!tecleando) guardar(false); });
    campo.addEventListener("blur", (ev) => guardar(false, ev));
  }
  const fechaAlIrse = () => { const a = document.activeElement; if (a && a.guardarAlIrse) a.guardarAlIrse(); };
  window.addEventListener("pagehide", fechaAlIrse);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") fechaAlIrse(); });

  function botonesAplazar(it, corto) {
    const fecha = h("input", { type: "date", class: "dc-fecha", "aria-label": "Posponer hasta", hidden: true, onclick: (ev) => ev.stopPropagation() });
    const hecho = async (promesa) => {
      try { await promesa; } catch (e) { enviada = ""; aviso(e.status === 409 ? "La tarea cambió; recargo." : e.message); setTimeout(() => aviso(""), 4000); }
      if (document.activeElement === fecha) fecha.blur(); // ya está dicha: que no frene el repintado
      await cargarBandeja().catch(() => null);
      repintarTablero();
    };
    // `alIrse`: la página se oculta o se cierra. Sale ya (`seguir`) y queda apuntada: si el PC la rechaza cuando la
    // página ya no está, la siguiente la enseña en «sin enviar» con su fecha.
    const posponer = (cuando, alIrse) => {
      const ruta = `/api/tareas/${encodeURIComponent(it.id)}/posponer`, cuerpo = { if_version: it.version, hasta: cuando.toISOString() };
      return hecho(enviarAccion({ ruta, cuerpo, etiqueta: "Posponer", texto: `${it.id} → ${cuando.toLocaleDateString("es-ES")}`, seguir: alIrse }));
    };
    let enviada = "";
    fecha.addEventListener("keydown", (ev) => ev.stopPropagation()); // que las teclas no muevan la lista
    campoFecha(fecha, (alIrse, salida) => {
      // Si se sale hacia «Mañana» o «Algún día», manda ese botón.
      if (salida && salida.relatedTarget && salida.relatedTarget.parentElement === fecha.parentElement) return;
      if (fecha.hidden || (!fecha.value && !fecha.validity.badInput) || (fecha.value && fecha.value === enviada)) return;
      const cuando = new Date(`${fecha.value}T09:00:00`), dias = (cuando - Date.now()) / 86400000;
      if (!(dias > 0 && dias <= 366)) { if (!alIrse) avisoBreve("Esa fecha no vale: tiene que ser futura y dentro de un año."); return; }
      enviada = fecha.value;
      posponer(cuando, alIrse);
    });
    return h("span", { class: "dc-aplazar" },
      h("button", { class: "btn sm", type: "button", onclick: parar(() => posponer(mananaA9())) }, corto ? "Mañana" : "Posponer a mañana"),
      h("button", { class: "btn sm", type: "button", onclick: parar(() => { fecha.hidden = false; fecha.focus(); if (fecha.showPicker) { try { fecha.showPicker(); } catch (_) { /* nada */ } } }) }, "Otra fecha"),
      fecha,
      h("button", { class: "btn sm", type: "button", onclick: parar(() => hecho(enviarAccion({ ruta: `/api/tareas/${encodeURIComponent(it.id)}/algun-dia`, cuerpo: { if_version: it.version }, etiqueta: "Algún día" }))) }, "Algún día"));
  }

  function enfocarTarjeta(id) { if (S.vistaB === "alterna" && EXT.bandeja && EXT.bandeja.enfocar) EXT.bandeja.enfocar(id); S.enfocar = id; if (S.bandeja && !S.bandeja.preguntas.some((i) => i.id === id && (!S.filtro || i.scope === S.filtro))) { S.filtro = ""; S.sucioB = true; } }
  function enfocarAhora() {
    const id = S.enfocar; S.enfocar = null;
    const card = document.getElementById(`card-${id}`);
    if (!card) return;
    card.scrollIntoView({ block: "start" });
    card.classList.remove("foco"); void card.offsetWidth; card.classList.add("foco");
  }

  // --- chat ------------------------------------------------------------------------

  const nodoC = h("div", { class: `chat${S.detalle ? "" : " sin-detalle"}` });
  const listaSes = h("div", { class: "c-sesiones" });
  // Buscador: título, empresa y tarea al momento; lo que se dijo, en el servidor.
  const buscadorEl = h("input", { class: "c-buscar", "data-borrador": "", type: "search", placeholder: "Buscar en las conversaciones", "aria-label": "Buscar en las conversaciones", enterkeyhint: "search", autocomplete: "off" });
  buscadorEl.addEventListener("input", alEscribirBusqueda);
  buscadorEl.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && buscadorEl.value) { ev.preventDefault(); ev.stopPropagation(); buscadorEl.value = ""; alEscribirBusqueda(); } });
  const cabHilo = h("div", { class: "c-cab" });
  const turnosC = h("div", { class: "c-turnos", "aria-live": "polite" });
  const zonaComponer = h("div", { class: "c-componer" });
  const huecoTarjeta = h("div", { class: "c-hueco-datos" }); // telemetria.js: en el flujo, no tapa nada
  // Al repintar, el tablero saca el nodo del documento y el scroll se pierde: se recuerda aquí.
  turnosC.addEventListener("scroll", () => {
    if (!turnosC.isConnected) return;
    // Al volver a montar el hilo el navegador lo deja arriba un instante: no es que el usuario haya subido.
    if (turnosC.scrollTop === 0 && S.chat.scroll > 200 && performance.now() < S.chat.restauraHasta) return;
    // Subir suelta el final aunque el gesto fuera dentro de un HTML incrustado (sus eventos no llegan aquí) o por código.
    if (turnosC.scrollTop < S.chat.ultimoAlto - 2 && turnosC.scrollHeight - turnosC.scrollTop - turnosC.clientHeight > 4) soltarFondo();
    S.chat.scroll = S.chat.ultimoAlto = turnosC.scrollTop;
    S.chat.alFondo = enElFondo();
    refrescarBajar();
  });
  const enElFondo = () => turnosC.scrollHeight - turnosC.scrollTop - turnosC.clientHeight < 120;
  // «Bajar al final»: sale cuando no se está abajo del todo.
  const btnBajar = h("button", { class: "c-bajar", type: "button", hidden: true, title: "Bajar al final", "aria-label": "Bajar al final de la conversación" });
  btnBajar.addEventListener("click", () => {
    const quieto = window.matchMedia && matchMedia("(prefers-reduced-motion:reduce)").matches;
    turnosC.scrollTo({ top: turnosC.scrollHeight, behavior: quieto ? "auto" : "smooth" });
  });
  function refrescarBajar() {
    btnBajar.hidden = !S.chat.sesion || !S.chat.turnos.size || enElFondo();
    if (!btnBajar.hidden && !btnBajar.firstChild) btnBajar.append(iconoVoz("bajar"));
  }
  // El hilo crece sin que nadie haga scroll (imágenes y HTML que acaban de cargar, texto en directo). Recién abierto o recién
  // enviado sigue pegado al final hasta que el usuario toque algo; después solo se actualiza la flecha.
  const soltarFondo = () => { S.chat.pegadoHasta = 0; };
  for (const ev of ["wheel", "pointerdown", "touchstart", "keydown"]) turnosC.addEventListener(ev, soltarFondo, { passive: true });
  const miraHilo = window.ResizeObserver ? new ResizeObserver(() => {
    if (!turnosC.isConnected) return;
    if (performance.now() < S.chat.pegadoHasta) turnosC.scrollTop = turnosC.scrollHeight;
    refrescarBajar();
  }) : null;
  if (miraHilo) miraHilo.observe(turnosC);
  const hiloC = h("section", { class: "c-hilo", "aria-label": "Conversación" }, cabHilo, huecoTarjeta, turnosC, h("div", { class: "c-bajar-caja" }, btnBajar), zonaComponer);
  nodoC.append(
    h("aside", { class: "c-lista", "aria-label": "Conversaciones" },
      h("div", { class: "c-lista-cab" }, h("b", {}, "Conversaciones"), h("span", { class: "spacer" }),
        h("button", { class: "btn pri sm", type: "button", onclick: () => nuevaDelFiltro(null) }, "Nueva")),
      h("div", { class: "c-buscar-caja" }, buscadorEl),
      listaSes),
    hiloC);

  // Con la conversación a toda la pantalla (móvil), deslizar a la derecha vuelve a la lista: el hilo sigue al dedo con la
  // lista debajo, y al soltar se va (como la «‹») o regresa. Lo vertical, lo que se desliza por dentro (código, tablas),
  // el cuadro de escribir y el borde de la pantalla (ahí manda volver.js) no se tocan.
  const BORDE_SISTEMA = (window.SBVolver && SBVolver.BORDE) || 28, FUERA_DE_GESTO = ".c-componer, input, textarea, select, [contenteditable], [role=slider]";
  let gesto = null; // {x, y, t, dx, ancho, fijo}; `fijo`: ya se sabe que es horizontal
  let cierraGesto = 0;
  function limpiarGesto() {
    cierraGesto++;
    nodoC.classList.remove("deslizando");
    hiloC.style.transform = hiloC.style.transition = "";
  }
  function deslizadoPorDentro(el) {
    for (; el && el !== nodoC; el = el.parentElement) {
      if (el.scrollLeft > 0) return true;
      if (el.scrollWidth > el.clientWidth && /^x/.test(getComputedStyle(el).scrollSnapType)) return true; // un carrusel, también en su primera imagen
    }
    return false;
  }
  function soltarGesto(volver) {
    const g = gesto;
    gesto = null;
    if (!g || !g.fijo) return;
    const turno = ++cierraGesto;
    const ms = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 180;
    hiloC.style.transition = ms ? `transform ${ms}ms ease-out` : "";
    hiloC.style.transform = `translateX(${volver ? g.ancho : 0}px)`;
    setTimeout(() => {
      if (turno !== cierraGesto) return;
      if (!volver || !conversacion()) { limpiarGesto(); return; }
      salirDelHilo();
      // «Atrás» del historial llega un instante después: hasta entonces el hilo sigue fuera, sin parpadeo.
      const hasta = performance.now() + 600;
      (function espera() {
        if (turno !== cierraGesto) return;
        if (!nodoC.isConnected || !nodoC.classList.contains("con-hilo") || performance.now() > hasta) limpiarGesto();
        else requestAnimationFrame(espera);
      })();
    }, ms);
  }
  hiloC.addEventListener("touchstart", (ev) => {
    if (ev.touches.length > 1) { soltarGesto(false); return; } // un segundo dedo: es un pellizco
    gesto = null;
    const t = ev.touches[0], sel = window.getSelection && getSelection();
    if (ANCHO.matches || !conversacion() || nodoC.classList.contains("deslizando")) return;
    if (t.clientX <= BORDE_SISTEMA || (window.visualViewport && visualViewport.scale > 1.01) || (sel && !sel.isCollapsed)) return;
    if (ev.target.closest(FUERA_DE_GESTO) || deslizadoPorDentro(ev.target)) return;
    gesto = { x: t.clientX, y: t.clientY, t: ev.timeStamp, dx: 0, ancho: hiloC.clientWidth, fijo: false };
    // Los toques van siempre al nodo donde empezaron. Si Claude está escribiendo, ese nodo se repinta y sale del
    // documento: sus eventos ya no llegan al hilo, así que se escuchan en él.
    const en = ev.target;
    const fin = (e) => {
      en.removeEventListener("touchmove", moverGesto);
      en.removeEventListener("touchend", fin);
      en.removeEventListener("touchcancel", fin);
      if (e.type === "touchend") acabarGesto(e); else soltarGesto(false);
    };
    en.addEventListener("touchmove", moverGesto, { passive: false });
    en.addEventListener("touchend", fin);
    en.addEventListener("touchcancel", fin);
  }, { passive: true });
  function moverGesto(ev) {
    if (!gesto) return;
    const t = ev.touches[0], dx = t.clientX - gesto.x, dy = t.clientY - gesto.y;
    if (!gesto.fijo) {
      if (Math.hypot(dx, dy) < 10) return;
      if (dx < Math.abs(dy) * 1.5 || !ev.cancelable) { gesto = null; return; }
      gesto.fijo = true;
      nodoC.classList.add("deslizando");
    }
    if (ev.cancelable) ev.preventDefault(); // ni scroll ni toque en lo que haya debajo
    gesto.dx = Math.max(0, dx);
    hiloC.style.transform = `translateX(${gesto.dx}px)`;
  }
  function acabarGesto(ev) {
    if (!gesto) return;
    const { dx, ancho, t } = gesto;
    // Un tercio de la pantalla, o un gesto rápido.
    soltarGesto(dx > ancho / 3 || (dx > 50 && dx / Math.max(1, ev.timeStamp - t) > 0.5));
  }

  async function cargarSesiones() {
    const trabajaba = hayEnMarcha();
    S.chat.sesiones = await api("/api/sesiones");
    S.chat.cargadas = true;
    subirVistosDeAntes();
    pintarBarra();
    pintarLimites(); // el envío programado puede haber cambiado (otro dispositivo, ya enviado)
    if (S.bandeja && hayEnMarcha() !== trabajaba) avisarVistas();
    if (S.listo && terminadas() !== S.chat.enMenu) repintarTablero(); // el contador del menú
  }
  const sesion = (id) => S.chat.sesiones.find((s) => s.id === id) || null;

  // --- avisos: conversaciones que terminaron sin que el usuario las viera ---------------------
  // Lo visto va en el núcleo (`seenAt` de la sesión, el `endedAt` del último run visto):
  // el PC y el móvil ven lo mismo sin leer. Todo con la hora del núcleo, no la del dispositivo.
  // `vistosYa` guarda lo marcado aquí mientras el núcleo lo apunta (y si falla, esta visita).
  const vistosYa = {};
  const vistoDe = (s) => Math.max(Date.parse(s.data.seenAt || "") || 0, vistosYa[s.id] || 0);
  const finDe = (s) => { const u = s && s.data.lastRun; return u && (u.status === "done" || u.status === "failed") ? Date.parse(u.endedAt) || 0 : 0; };
  // La arrancó el sistema (tareas programadas, revisiones) y el usuario no ha escrito en ella:
  // no avisa y, salvo que pida verlas, no sale en la lista.
  const esAuto = (s) => !!(s.data.auto && !s.data.usuarioAt);
  // La que está abierta en el chat, a la vista, no avisa: ya la está viendo.
  const mirando = (id) => S.chat.sesion === id && nodoC.isConnected;
  const sinVer = (s) => !esAuto(s) && finDe(s) > vistoDe(s) && !mirando(s.id);
  // Una oculta no suma en el contador del menú: el usuario la quitó de delante.
  const terminadas = () => S.chat.sesiones.filter((s) => !s.data.hiddenAt && sinVer(s)).length;
  function marcarVista(id) {
    const s = sesion(id), fin = finDe(s);
    if (!fin || fin <= vistoDe(s)) return;
    vistosYa[id] = fin;
    api("/api/sesiones/vistas", { metodo: "POST", cuerpo: { vistas: { [id]: s.data.lastRun.endedAt } } }).catch(() => null);
  }
  // «Marcar todas como vistas»: las que terminaron sin que el usuario las viera (también las ocultas) y que no tiene que revisar.
  function marcarTodasVistas() {
    const vistas = {};
    for (const s of S.chat.sesiones) if (sinVer(s)) { vistas[s.id] = s.data.lastRun.endedAt; vistosYa[s.id] = finDe(s); }
    const ids = Object.keys(vistas);
    if (!ids.length) return;
    pintarListaSesiones();
    repintarTablero(); // el contador del menú
    const tandas = [];
    for (let i = 0; i < ids.length; i += 500) tandas.push(Object.fromEntries(ids.slice(i, i + 500).map((k) => [k, vistas[k]])));
    Promise.all(tandas.map((v) => api("/api/sesiones/vistas", { metodo: "POST", cuerpo: { vistas: v } })))
      .catch(() => avisoBreve("No se pudo guardar que las viste; seguirán así solo en esta visita."));
  }
  // Una vez por dispositivo: lo que este dispositivo tenía visto antes sube al núcleo
  // (solo avanza: lo de otro dispositivo no se pisa) y el almacenamiento local se borra.
  let vistosSubidos = false;
  function subirVistosDeAntes() {
    if (vistosSubidos) return;
    vistosSubidos = true;
    let antes = null;
    try { antes = JSON.parse(localStorage.getItem("sb.chat.vistos") || "null"); } catch (_) { return; }
    if (!antes || typeof antes !== "object") return;
    const vistas = {};
    for (const s of S.chat.sesiones) {
      const ms = +antes[s.id] || 0;
      if (ms > (Date.parse(s.data.seenAt || "") || 0)) { vistas[s.id] = new Date(ms).toISOString(); vistosYa[s.id] = ms; }
    }
    const borrar = () => { try { localStorage.removeItem("sb.chat.vistos"); } catch (_) { /* nada */ } };
    const ids = Object.keys(vistas);
    if (!ids.length) { borrar(); return; }
    const tandas = [];
    for (let i = 0; i < ids.length; i += 500) tandas.push(Object.fromEntries(ids.slice(i, i + 500).map((k) => [k, vistas[k]])));
    Promise.all(tandas.map((v) => api("/api/sesiones/vistas", { metodo: "POST", cuerpo: { vistas: v } })))
      .then(borrar, () => { vistosSubidos = false; }); // si falla, se reintenta en la próxima carga
  }

  // `enSitio`: el hilo no ha salido de la página, así que su scroll sigue donde estaba.
  function pintarChat(enSitio) {
    if (enSitio !== true && proy.movil === false) proy.movil = null; // quizá acaba de activar el acceso en Ajustes
    pintarListaSesiones();
    for (const t of S.chat.turnos.values()) t.pintarCarriles(); // fuera del Chat su reloj se para
    if (S.chat.sesion) {
      if (!S.chat.turnos.size && !turnosC.childElementCount) {
        cargarHilo(S.chat.sesion).catch((e) => {
          if (e.status === 404) { S.chat.sesion = null; recordarSesion(null); pintarChat(); } // ya no existe
        });
      }
      else if (enSitio !== true) {
        S.chat.restauraHasta = performance.now() + 800;
        const poner = () => { turnosC.scrollTop = S.chat.alFondo ? turnosC.scrollHeight : S.chat.scroll; };
        poner(); // antes de que se pinte: si no, se ve un instante arriba
        requestAnimationFrame(poner);
        setTimeout(() => { if (turnosC.isConnected && turnosC.scrollTop === 0 && (S.chat.alFondo || S.chat.scroll > 200)) poner(); }, 300); // las imágenes aún cargan
      }
    } else pintarNueva(enSitio === true);
    refrescarBajar();
  }

  // Lista limpia: arriba las fijadas (recordatorio de lo que tiene pendiente),
  // después el resto y, plegadas al final, las ocultas. Escribir en una oculta la devuelve sola.
  function pintarListaSesiones() {
    nodoC.classList.toggle("con-hilo", !!(S.chat.sesion || S.chat.nueva));
    revisarTarjeta();
    // Al volver al chat con la conversación abierta, deja de avisar. Si el menú la contaba, se
    // repinta después (aquí puede estar a medias de pintarse).
    if (S.chat.sesion && mirando(S.chat.sesion)) {
      marcarVista(S.chat.sesion);
      if (terminadas() !== S.chat.enMenu) setTimeout(repintarTablero, 0);
    }
    // La guía se vuelve a pintar entera (p. ej. al acabar la búsqueda de carpetas): el foco que
    // estuviera en uno de sus botones pasa al mismo botón nuevo, no a `body`. Se coloca antes de mirar el
    // buscador: en el panel ancho sigue a la vista, y tiene que responder, mientras la lista enseña resultados.
    const rotulo = (b) => `${b.getAttribute("aria-label") || ""}|${b.textContent}`;
    const enfocado = document.activeElement && document.activeElement.closest(".pu button");
    const guia = conPrimeros() ? cajaPrimeros() : null;
    const enPanel = !!(guia && ANCHO.matches && !S.chat.sesion && !S.chat.nueva);
    const reenfocar = () => {
      if (!enfocado || enfocado.isConnected) return;
      const igual = [...nodoC.querySelectorAll(".pu button")].find((b) => rotulo(b) === rotulo(enfocado));
      if (igual) igual.focus();
    };
    guiaEnPanel(enPanel ? guia : null);
    // Sin ninguna conversación no hay nada que buscar: en el móvil ese alto es para la guía.
    nodoC.classList.toggle("solo-guia", !!guia && !S.chat.sesiones.length && !S.chat.busqueda.q.trim());
    if (S.chat.busqueda.q.trim()) { pintarResultados(); reenfocar(); return; }
    // Las automáticas, fuera salvo que el usuario pida verlas; la abierta se ve siempre.
    const nAuto = S.chat.sesiones.filter((s) => esAuto(s) && !s.data.pinnedAt && s.id !== S.chat.sesion).length;
    const ss = S.chat.verAuto ? S.chat.sesiones : S.chat.sesiones.filter((s) => !esAuto(s) || s.data.pinnedAt || s.id === S.chat.sesion);
    const ocultas = ss.filter((s) => s.data.hiddenAt).sort(porActividad);
    // Arriba, lo que pide atención. Una fijada solo sube si pregunta o trabaja; terminada, sigue en Fijadas.
    const enGrupo = new Map([["necesita", []], [/*id*/"trabajando", []], ["terminado", []]]);
    const agrupadas = new Set();
    for (const s of ss.filter((x) => !x.data.hiddenAt).sort(porActividad)) {
      const g = grupoDe(s);
      if (g && (g !== "terminado" || enGrupo.get(g).length < PAGINA)) { enGrupo.get(g).push(s); agrupadas.add(s.id); } // con muchas sin leer, las demás van por día
    }
    // Las fijadas, la más reciente primero.
    const fijadas = ss.filter((s) => s.data.pinnedAt && !s.data.hiddenAt && !agrupadas.has(s.id))
      .sort((a, b) => String(b.data.pinnedAt).localeCompare(String(a.data.pinnedAt)));
    // Por día y, dentro de cada día, por la hora del último mensaje; de 30 en 30 al bajar.
    const resto = ss.filter((s) => !s.data.pinnedAt && !s.data.hiddenAt && !agrupadas.has(s.id)).sort(porActividad);
    const visibles = resto.slice(0, S.chat.mostradas);
    const quedan = resto.length - visibles.length;
    // La que está abierta se ve aunque esté oculta: si no, no habría dónde tocar para mostrarla.
    const verOcultas = S.chat.verOcultas || ocultas.some((s) => s.id === S.chat.sesion);
    const mas = quedan ? h("button", { class: "c-mas", type: "button", onclick: verMas }, `Cargando más… (quedan ${quedan})`) : null;
    const nSinVer = terminadas();
    poner(listaSes,
      guiaPedida && !enPanel ? guia : null,
      nSinVer ? h("button", {
        class: "c-marcar-vistas", type: "button", title: "Quita el aviso de las conversaciones que terminaron sin que las vieras",
        onclick: marcarTodasVistas,
      }, `Marcar todas como vistas (${nSinVer})`) : null,
      nAuto ? h("button", {
        class: `c-filtro-auto${S.chat.verAuto ? " on" : ""}`, type: "button", "aria-pressed": String(S.chat.verAuto),
        title: "Las que arranca el sistema solo (tareas programadas y revisiones)",
        onclick: () => { S.chat.verAuto = !S.chat.verAuto; try { localStorage.setItem("sb.chat.verAuto", S.chat.verAuto ? "1" : "0"); } catch (_) { /* nada */ } pintarListaSesiones(); },
      }, S.chat.verAuto ? `Ocultar las automáticas (${nAuto})` : `Ver también las automáticas (${nAuto})`) : null,
      ss.length || (guia && !enPanel && !S.chat.sesiones.length) ? null : h("div", { class: "empty" }, S.chat.sesiones.length ? "Nada tuyo por aquí: solo hay automáticas." : "Aún no hay conversaciones. Empieza una con «Nueva»."),
      [["necesita", "Te necesita"], [/*id*/"trabajando", "Trabajando"], ["terminado", "Terminado"]].flatMap(([g, titulo]) => {
        const l = enGrupo.get(g);
        return l.length ? [h("div", { class: "c-grp", "data-grupo": g }, titulo, h("span", { class: "n" }, String(l.length))), ...l.map((s) => filaSesion(s, { conDia: true }))] : [];
      }),
      fijadas.length ? h("div", { class: "c-grp" }, "Fijadas", h("span", { class: "n" }, String(fijadas.length))) : null,
      fijadas.map((s) => filaSesion(s, { conDia: true })),
      porDia(visibles, (s) => filaSesion(s)),
      mas,
      ss.length && !agrupadas.size && !fijadas.length && !resto.length ? h("div", { class: "empty" }, "Lista limpia: todo está oculto.") : null,
      // Las ocultas, al final de todo: cuando ya no queda nada por cargar.
      !quedan && ocultas.length ? h("button", {
        class: "c-grp c-grp-ocultas", type: "button", "aria-expanded": String(verOcultas),
        onclick: () => { S.chat.verOcultas = !verOcultas; pintarListaSesiones(); },
      }, h("span", { class: "c-grp-flecha", "aria-hidden": "true" }, "›"), "Ocultas", h("span", { class: "n" }, String(ocultas.length))) : null,
      !quedan && verOcultas ? ocultas.map((s) => filaSesion(s, { conDia: true })) : null,
      quedan ? ocultas.filter((s) => s.id === S.chat.sesion).map((s) => filaSesion(s, { conDia: true })) : null,
      enPanel || guiaPedida ? null : guia);
    reenfocar();
    observarMas(mas);
  }

  // --- primer uso: «Empieza por aquí» y «Añadir proyecto» ------------------------------------
  // La caja sale en la lista del Chat mientras falten conversaciones o proyectos; «Ahora no» la
  // esconde en este dispositivo. El diálogo de añadir vale también después, desde «Nueva conversación».
  const CLAVE_PRIMEROS = "sb.primeros.oculto";
  const misSesiones = () => S.chat.sesiones.filter((s) => !esAuto(s));
  const primerosOculto = () => { try { return localStorage.getItem(CLAVE_PRIMEROS) === "1"; } catch (_) { return false; } };
  // Pasos que añade una extensión (`BandejaExt.primerPaso`). Se pueden saltar uno a uno y no traen de vuelta la guía a
  // quien ya la había terminado: solo la mantienen si en este dispositivo se estaba viendo.
  const CLAVE_VISTA = "sb.primeros.vista";
  const leerLocal = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
  const guardarLocal = (k) => { try { localStorage.setItem(k, "1"); } catch (_) { /* sin almacenamiento: vuelve al recargar */ } };
  const pasosExt = [];
  const pasosVisibles = () => pasosExt.filter((d) => d.listo() && !leerLocal(`sb.primeros.saltado.${d.id}`));
  const faltaBasico = () => !(misSesiones().length && (conCarpeta().length || !S.puedeAnadir));
  // `?guia` en la dirección la abre aunque ya esté todo puesto, hasta «Ahora no» o la siguiente carga.
  // Un enlace a una tarea o a un aviso (`#…`, `?abrir=`) manda sobre ella.
  let guiaPedida = !location.hash && /[?&]guia\b/.test(location.search) && !/[?&]abrir=/.test(location.search);
  // En el espacio de un plugin no: quien lo usa ha venido a su herramienta, no a configurar la app.
  const conPrimeros = () => !!(!(window.SBESP && SBESP.activo) && !(window.SBBV && SBBV.activa()) && S.chat.cargadas && S.scopesCargados && (guiaPedida || (!primerosOculto()
    && (faltaBasico() || (leerLocal(CLAVE_VISTA) && pasosVisibles().some((d) => !d.hecho()))))));
  const EN_LETRA = { 2: "Dos", 3: "Tres", 4: "Cuatro", 5: "Cinco", 6: "Seis" };
  const esteEquipo = () => ["localhost", "127.0.0.1", "[::1]", "::1"].includes(location.hostname);
  const proy = { lista: null, incompleto: false, error: "", pidiendo: false, movil: null };
  // Un solo paso abierto: `null`, el primero sin hacer; "", ninguno (lo cerró la persona).
  let pasoAbierto = null, abiertoHecho = false;
  // En el escritorio, con la lista y el hilo a la vez (ver `.chat` en styles.css), la guía va en el panel ancho.
  const ANCHO = window.matchMedia("(min-width: 1001px)");
  const SIN_TIEMPO = "No me ha dado tiempo a mirar todo: explora tus carpetas.";

  // La tarjeta de datos de uso espera a la primera respuesta de una conversación y nunca se pone
  // encima de «Empieza por aquí».
  let huboRespuesta = false;
  const momentoTarjeta = () => {
    huboRespuesta = huboRespuesta || misSesiones().some((s) => (s.data.lastRun || {}).status === "done");
    const guia = document.querySelector(".pu");
    return huboRespuesta && !(guia && guia.getClientRects().length);
  };
  // Después de pintar: hasta entonces no se sabe si la guía está en pantalla.
  function revisarTarjeta() { setTimeout(() => { if (window.SBTEL) SBTEL.revisar(); if (window.SBACT) SBACT.revisar(); }, 0); }

  function pedirCandidatos() {
    if (proy.pidiendo) return proy.pidiendo;
    proy.error = "";
    proy.pidiendo = api("/api/proyectos/candidatos")
      .then((r) => { proy.lista = r.candidatos; proy.incompleto = r.incompleto; }, (e) => { proy.error = e.status === 0 ? "Sin conexión con tu ordenador. Comprueba que Scroll Builder sigue encendido." : "No pude buscar carpetas. Vuelve a intentarlo o explora las tuyas."; })
      .then(() => { proy.pidiendo = false; pintarListaSesiones(); });
    return proy.pidiendo;
  }
  // Paso «Conecta GitHub»: qué falta en el ordenador y la orden para cada cosa. La Bandeja solo mira;
  // instalar o iniciar sesión lo hace la persona en su terminal.
  const gh = { estado: null, pidiendo: false, pedido: false, error: "" };
  function mirarGithub() {
    if (gh.pidiendo) return;
    gh.pidiendo = true; gh.pedido = true; gh.error = "";
    pintarListaSesiones();
    api("/api/github")
      .then((r) => { gh.estado = r; }, () => { gh.error = "No pude comprobarlo. Mira que Scroll Builder siga encendido."; })
      .then(() => { gh.pidiendo = false; pintarListaSesiones(); });
  }
  function ordenGithub(orden) {
    const copiar = h("button", { class: "tlink pu-enlace", type: "button", "aria-label": `Copiar: ${orden}`, onclick: () => {
      Promise.resolve(navigator.clipboard && navigator.clipboard.writeText(orden))
        .then(() => { copiar.textContent = navigator.clipboard ? "Copiado" : "Cópiala a mano"; }, () => { copiar.textContent = "Cópiala a mano"; });
    } }, "Copiar");
    return h("div", { class: "pu-orden" }, h("code", {}, orden), copiar);
  }
  const DESCARGA = { git: "git-scm.com/downloads", gh: "cli.github.com" };
  function cuerpoGithub() {
    const pasos = (gh.estado && gh.estado.pasos) || [];
    const listo = !!(gh.estado && gh.estado.listo);
    if (listo) return [h("p", {}, `${pasos.find((p) => p.id === "sesion").titulo}.`)];
    // Solo el requisito que toca, con su sitio en la cuenta: la guía tiene que caber en un móvil.
    const i = pasos.findIndex((p) => !p.ok), toca = pasos[i];
    return [h("p", {}, "Opcional: para publicar plugins y código."),
      toca ? h("div", { class: "pu-req" },
        h("span", {}, h("small", {}, `${i + 1} de ${pasos.length}`), ` ${toca.titulo.replaceAll("`", "")}`),
        DESCARGA[toca.id] ? h("a", { class: "pu-enlace", href: `https://${DESCARGA[toca.id]}`, target: "_blank", rel: "noopener noreferrer" }, `Instalarlo desde ${DESCARGA[toca.id]}`) : null,
        toca.ordenes.length ? h("small", {}, "En la terminal de tu ordenador:") : null,
        ...toca.ordenes.map(ordenGithub)) : null,
      gh.error ? h("p", { role: "alert" }, gh.error) : null,
      h("div", { class: "pu-acciones" }, h("button", { class: "btn", type: "button", disabled: gh.pidiendo, onclick: mirarGithub }, gh.pidiendo ? "Comprobando…" : "Comprobar otra vez"))].filter(Boolean);
  }
  pasosExt.push({
    id: "github", titulo: "Conecta GitHub",
    listo: () => { if (!gh.pedido) setTimeout(mirarGithub, 0); gh.pedido = true; return !!(gh.estado || gh.error); },
    hecho: () => !!(gh.estado && gh.estado.listo),
    cuerpo: cuerpoGithub,
  });

  // ¿Ya se entra desde fuera? Entonces el móvil está conectado (o puede estarlo).
  function mirarMovil() {
    if (proy.movil !== null) return;
    proy.movil = !esteEquipo();
    if (proy.movil) return;
    api("/api/acceso").then((a) => {
      proy.movil = a.modo === "tailscale" || (a.modo === "cloudflare" && !!a.comprobacion && a.comprobacion.estado === "ok");
      if (proy.movil) pintarListaSesiones();
    }).catch(() => null);
  }

  // Una carpeta se enseña como lo que va a ser: un proyecto con su cara y su nombre, sin rutas ni guiones.
  const nombreBonito = (n) => {
    if (!/[-_]/.test(n) && !(n.length > 3 && n === n.toLowerCase())) return n;
    const plano = n.replace(/[-_]+/g, " ").trim();
    return plano ? plano.charAt(0).toUpperCase() + plano.slice(1) : n;
  };
  function dondeEsta(corta) {
    const partes = corta.split("/");
    return partes.length > 2 ? partes[partes.length - 2] : /*tr*/"Carpeta personal";
  }
  function cambiada(segundos) {
    const dia = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const d = new Date(segundos * 1000), dias = Math.round((dia(new Date()) - dia(d)) / 864e5);
    if (dias <= 0) return /*tr*/"cambiada hoy";
    if (dias === 1) return /*tr*/"cambiada ayer";
    if (dias < 30) return /*tr*/`cambiada hace ${dias} días`;
    return d.toLocaleDateString("es-ES", { month: "short", year: "numeric" });
  }
  function caraCarpeta(c) {
    let n = 0;
    for (const letra of c.ruta) n = (n * 31 + letra.charCodeAt(0)) % 9973;
    const cara = h("span", { class: `proy-cara proy-c${(n % 5) + 1}`, "aria-hidden": "true" }, nombreBonito(c.nombre).charAt(0).toUpperCase());
    if (c.logo) {
      const img = h("img", { src: `/api/proyectos/candidatos/logo?ruta=${encodeURIComponent(c.ruta)}`, alt: "", loading: "lazy" });
      // Hasta que carga (o si no vale) se ve la inicial: nunca un hueco ni una imagen rota.
      img.addEventListener("load", () => cara.classList.add("con-logo"));
      img.addEventListener("error", () => img.remove());
      cara.append(img);
    }
    return cara;
  }
  const TRAZO_LUPA = /*id*/"M10.5 4a6.5 6.5 0 1 0 0 13a6.5 6.5 0 1 0 0-13zM15.5 15.5L20 20";
  const TRAZO_CARPETA = /*id*/"M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z";
  function trazo(d) {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    for (const [k, v] of [["viewBox", "0 0 24 24"], ["width", "18"], ["height", "18"], ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "1.6"], ["aria-hidden", "true"]]) svg.setAttribute(k, v);
    const linea = document.createElementNS(NS, "path");
    linea.setAttribute("d", d);
    svg.append(linea);
    return svg;
  }
  // La fila entera se toca. La misma en la guía, en el buscador y al explorar.
  const filaCandidato = (c, alTocar, { elegida, apagada, sub } = {}) => h("li", { class: "proy-fila" },
    h("button", { class: "proy-op", type: "button", "data-ruta": c.ruta, disabled: !!apagada, "aria-pressed": elegida === undefined ? null : String(elegida),
      "aria-label": apagada ? null : /*tr*/`Elegir ${nombreBonito(c.nombre)}`, onclick: alTocar },
      caraCarpeta(c),
      h("span", { class: "proy-t" }, h("b", {}, nombreBonito(c.nombre)),
        h("small", {}, sub || `${dondeEsta(c.corta)}${c.cambiado ? ` · ${cambiada(c.cambiado)}` : ""}`)),
      h("span", { class: "proy-marca", "aria-hidden": "true" }, elegida ? "✓" : "›")));

  function pasoPrimeros(n, { id, hecho, titulo, cuerpo }, abierto) {
    const alternar = () => { pasoAbierto = abierto ? "" : id; abiertoHecho = hecho; pintarListaSesiones(); };
    return h("li", { class: `pu-paso${hecho ? " hecho" : ""}${abierto ? /*id*/" abierto" : ""}` },
      h("h3", {}, h("button", { class: "pu-cab", type: "button", "aria-expanded": String(abierto), "aria-controls": `pu-${id}`, onclick: alternar },
        h("span", { class: "pu-n", role: "img", "aria-label": hecho ? `Paso ${n}, hecho` : `Paso ${n}` }, hecho ? "✓" : String(n)),
        h("span", { class: "pu-t" }, titulo),
        h("span", { class: "pu-f", "aria-hidden": "true" }, "›"))),
      h("div", { class: "pu-cuerpo", id: `pu-${id}`, hidden: !abierto }, ...cuerpo));
  }

  // Un paso dado por bueno o saltado: se abre el siguiente y el foco va a su cabecera, no a `body`.
  function seguirPrimeros() {
    pasoAbierto = null;
    if (!S.listo) return;
    pintarListaSesiones();
    const cab = [...document.querySelectorAll('.pu .pu-cab[aria-expanded="true"]')].find((n) => n.getClientRects().length);
    if (cab) cab.focus();
  }

  // «Saltar este paso» va en la fila de acciones del paso si la trae (así no gasta otra línea).
  function cuerpoConSalto(d) {
    const cuerpo = d.cuerpo().filter(Boolean);
    if (d.hecho()) return cuerpo;
    const saltar = h("button", { class: "tlink pu-enlace pu-no", type: "button", "aria-label": `Saltar: ${d.titulo}`, onclick: () => { guardarLocal(`sb.primeros.saltado.${d.id}`); seguirPrimeros(); } }, "Saltar este paso");
    const fila = cuerpo.find((n) => n.classList && n.classList.contains("pu-acciones"));
    if (fila) fila.append(saltar); else cuerpo.push(saltar);
    return cuerpo;
  }

  function cajaPrimeros() {
    if (!guiaPedida) guardarLocal(CLAVE_VISTA); // verla a petición no la trae de vuelta en las siguientes cargas
    mirarMovil();
    const preguntado = !!misSesiones().length, conProyecto = !!conCarpeta().length;
    if (!conProyecto && S.puedeAnadir && proy.lista === null && !proy.error) pedirCandidatos();
    const otra = h("button", { class: "tlink pu-enlace", type: "button", onclick: () => dialogoProyecto({ escribir: true }) }, "Otra carpeta…");
    let dos = [];
    if (conProyecto) {
      dos = [h("p", {}, conCarpeta().length === 1 ? `Ya tienes «${conCarpeta()[0].name}».` : `Ya tienes ${conCarpeta().length} proyectos.`), otra];
    } else if (proy.error) {
      dos = [h("p", { role: "alert" }, proy.error), h("button", { class: "btn", type: "button", onclick: () => { pedirCandidatos(); pintarListaSesiones(); } }, "Reintentar"), otra];
    } else if (proy.lista === null) {
      dos = [h("p", { role: "status" }, "Buscando carpetas en tu ordenador… (unos segundos)"), otra];
    } else if (!proy.lista.length) {
      dos = [h("p", {}, proy.incompleto ? SIN_TIEMPO : "No veo proyectos todavía. Elige la carpeta que quieras."), otra];
    } else {
      dos = [h("p", {}, "Estos parecen proyectos tuyos:"),
        h("ul", { class: "proy-lista" }, ...proy.lista.slice(0, 3).map((c) => filaCandidato(c, () => dialogoProyecto({ elegida: c })))),
        proy.incompleto ? h("p", {}, SIN_TIEMPO) : null, otra];
    }
    // El móvil solo promete un código cuando ya se puede entrar desde fuera.
    const movil = proy.movil
      ? [h("p", {}, "Escanea un código y sigue desde el sofá."), h("button", { class: "btn", type: "button", onclick: irAlAcceso }, "Ver el código")]
      : [h("p", {}, "Primero hay que activar un acceso desde fuera (lo más fácil es Tailscale, en el ordenador y en el móvil). Después sale el código QR."),
        h("button", { class: "btn", type: "button", onclick: irAlAcceso }, "Preparar el acceso")];
    const pasos = [
      { id: "preguntar", hecho: preguntado, titulo: "Pregunta algo", cuerpo: [h("p", {}, "No hace falta ningún proyecto."),
        h("button", { class: `btn${preguntado ? "" : " pri"}`, type: "button", onclick: () => conversarEn("") }, "Nueva conversación")] },
      S.puedeAnadir ? { id: "proyecto", hecho: conProyecto, titulo: "Añade un proyecto", cuerpo: dos } : null,
      { id: "movil", hecho: !!proy.movil, titulo: "Conecta tu móvil", cuerpo: movil },
      ...pasosVisibles().map((d) => ({ id: d.id, hecho: d.hecho(), titulo: d.titulo, cuerpo: cuerpoConSalto(d) })),
    ].filter(Boolean);
    if (!abiertoHecho && pasos.some((x) => x.id === pasoAbierto && x.hecho)) pasoAbierto = null; // se completó: al siguiente
    const abierto = pasoAbierto === null ? (pasos.find((x) => !x.hecho) || {}).id : pasoAbierto;
    return h("section", { class: "pu", "aria-label": "Empieza por aquí", "aria-live": "off" },
      h("header", {}, h("h2", {}, "Empieza por aquí"), h("p", {}, `${EN_LETRA[pasos.length] || pasos.length} pasos, en el orden que quieras.`)),
      h("ol", {}, ...pasos.map((x, i) => pasoPrimeros(i + 1, x, x.id === abierto))),
      h("footer", {}, h("button", { class: "tlink pu-enlace pu-no", type: "button", onclick: () => {
        try { localStorage.setItem(CLAVE_PRIMEROS, "1"); } catch (_) { /* sin almacenamiento: vuelve al recargar */ }
        guiaPedida = false;
        pintarListaSesiones();
      } }, "Ahora no")));
  }

  function conversarEn(scope) {
    nuevaConversacion(null);
    S.chat.nueva.scope = scope;
    pintarNueva();
    if (window.SBT) SBT.setView("chat", { reemplazar: SBT.vista() === "chat" });
  }

  // Las entradas «Modelos» y «Permisos» de «Más»: Ajustes, ya en ese sitio. Los dos van en la sección de modelos y lo de
  // encima llega del PC a ratos, así que se vuelve a colocar hasta que la persona toque algo.
  function irAAjustes(sitio, como) {
    if (window.SBAJ) SBAJ.ir("modelos");
    if (window.SBT) SBT.setView("ajustes", como);
    const buscado = () => sitio === "permisos" ? document.getElementById("aj-permisos")
      : sitio === /*id*/"versiones" ? document.querySelector('.pp [data-bloque="versiones"]') : window.SBAJ && SBAJ.nodo;
    let suyo = false;
    for (const ev of ["pointerdown", "wheel", "keydown"]) window.addEventListener(ev, () => { suyo = true; }, { once: true, capture: true, passive: true });
    const hasta = Date.now() + 4000;
    const colocar = () => {
      if (suyo || Date.now() > hasta) return;
      const n = buscado();
      if (n && n.getClientRects().length) n.scrollIntoView({ block: "start" });
      setTimeout(colocar, 100);
    };
    colocar();
  }

  // Ajustes, en su sección de acceso. Lo de encima carga después: se vuelve a colocar un par de veces.
  function irAlAcceso() {
    if (window.SBAJ) SBAJ.ir("modelos");
    if (window.SBT) SBT.setView("ajustes");
    for (const ms of [50, 500, 1500]) setTimeout(() => { const n = document.getElementById("aj-acceso"); if (n) n.scrollIntoView({ block: "start" }); }, ms);
  }

  // Las carpetas que se llaman como el proyecto, las primeras; las demás siguen por fecha.
  function parecidas(lista, para) {
    if (!para) return lista;
    const palabras = sinTildes(para.name).split(/[^a-z0-9]+/).filter((x) => x.length > 2);
    const puntos = (c) => palabras.filter((x) => sinTildes(c.nombre).includes(x)).length;
    return [...lista].sort((a, b) => puntos(b) - puntos(a));
  }

  // El buscador de carpetas (SB-867): se escribe o se toca una, abajo sale qué va a pasar y un botón.
  // `elegida`: la carpeta ya marcada al abrirse. `escribir`: va directo al campo.
  // `alConversar(id)`: a dónde se sigue al añadirla (de serie, una conversación nueva en ese proyecto).
  // `para`: un proyecto que ya existe sin carpeta: se elige la suya.
  function dialogoProyecto({ elegida, escribir, alConversar, para } = {}) {
    const titulo = para ? `¿Dónde trabaja «${para.name}»?` : "Añadir proyecto";
    const dlg = h("dialog", { class: "proy-dlg", "aria-label": titulo });
    const cuerpo = h("div", { class: "proy-cuerpo" });
    const pie = h("div", { class: "proy-pie" });
    const cerrar = () => { dlg.close(); };
    const abridor = document.activeElement;
    dlg.addEventListener("close", () => {
      dlg.remove();
      // El foco vuelve a quien lo abrió; si la lista se repintó, a su sitio en la pantalla.
      setTimeout(() => {
        if (document.activeElement && document.activeElement !== document.body) return;
        const destino = [abridor, ...[".c-proy-nuevo", ".pu .pu-enlace", ".c-lista-cab .btn"].map((q) => nodoC.querySelector(q))]
          .find((n) => n && n.isConnected && n.getClientRects().length);
        if (destino) destino.focus();
      }, 0);
    });
    let ocupado = false, sel = elegida || null;
    // Explorando: `carpetas` es lo que contestó el equipo sobre la carpeta abierta.
    let explorando = false, carpetas = null, falloExplorar = "";
    const error = h("p", { class: "proy-error", role: "alert" });
    const campo = h("input", { class: "proy-ruta", type: "search", enterkeyhint: "go", placeholder: "Nombre de tu proyecto", "aria-label": "Buscar un proyecto", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
    const esRuta = (x) => /^(~|\/|[A-Za-z]:\\)/.test(x);
    const deRuta = (ruta, corta) => ({ ruta, corta: corta || ruta, nombre: ruta.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || ruta });

    async function guardar(ruta) {
      if (ocupado) return;
      ocupado = true;
      error.classList.add("espera");
      error.textContent = para && !ruta ? "Creando la carpeta…" : "Añadiendo…";
      pintarPie();
      // El nombre del proyecto, el que se ha visto. Una ruta escrita a mano se llama como su carpeta.
      const nombre = !para && sel && sel.ruta === ruta && !sel.escrita ? nombreBonito(sel.nombre) : null;
      let r;
      try {
        r = await api(para ? `/api/proyectos/${encodeURIComponent(para.id)}/carpeta` : "/api/proyectos", { metodo: "POST", cuerpo: ruta ? { ruta, ...(nombre ? { nombre } : {}) } : {} });
      } catch (e) {
        ocupado = false;
        error.classList.remove("espera");
        error.textContent = e.status === 0 ? "Sin conexión con tu ordenador. Comprueba que Scroll Builder sigue encendido y vuelve a intentarlo." : e.message;
        pintarPie();
        return;
      }
      ocupado = false;
      if (proy.lista) proy.lista = proy.lista.filter((c) => c.ruta !== ruta);
      await cargarScopes().catch(() => null);
      if (!conCarpeta().some((s) => s.id === r.id)) S.scopes = [...S.scopes.filter((s) => s.id !== r.id), { id: r.id, name: r.name, pendientes: 0, modelo: "" }];
      pintarListaSesiones();
      repintarTablero();
      pintarBarra();
      if (!dlg.open) return;
      cerrar();
      if (!para) avisoBreve(/*tr*/`«${r.name}» añadido.`, true);
      (alConversar || conversarEn)(r.id);
    }

    function elegir(c) {
      sel = c;
      error.textContent = "";
      pintar();
      const boton = pie.querySelector(".btn.pri");
      if (boton) boton.focus();
    }
    const fila = (c, extra) => filaCandidato(c, () => elegir(c), { elegida: !!sel && sel.ruta === c.ruta, ...extra });

    async function mirar(ruta) {
      explorando = true; carpetas = null; falloExplorar = ""; sel = null;
      pintar();
      try {
        carpetas = await api("/api/bienvenida/carpetas", { metodo: "POST", cuerpo: ruta ? { ruta } : {} });
      } catch (e) {
        falloExplorar = e.status === 0 ? "Sin conexión con tu ordenador. Comprueba que Scroll Builder sigue encendido y vuelve a intentarlo." : e.message;
      }
      if (dlg.open) pintar();
    }

    const enlace = (texto, alTocar) => h("button", { class: "proy-enlace", type: "button", onclick: alTocar }, texto);

    function lasCarpetas() {
      const c = carpetas;
      if (falloExplorar) return [h("p", { role: "alert" }, falloExplorar), enlace("Reintentar", () => mirar(null))];
      if (!c) return [h("p", { role: "status" }, "Mirando tus carpetas…")];
      const subir = c.arriba !== null ? enlace(/*tr*/"‹ Subir", () => mirar(c.arriba)) : null;
      return [
        h("div", { class: "proy-lugar" }, subir, h("span", {}, c.arriba === null ? "Tus carpetas" : c.corta)),
        c.carpetas.length ? h("ul", { class: "proy-lista" }, ...c.carpetas.map((x) => {
          const carpeta = { ruta: x.ruta, nombre: x.nombre, corta: x.corta };
          const li = fila(carpeta, { apagada: !x.elegible || !!x.scope, sub: x.scope ? "Ya es un proyecto" : x.corta });
          if (x.dentro) li.append(h("button", { class: "proy-dentro", type: "button", "aria-label": /*tr*/`Ver dentro de ${x.nombre}`, onclick: () => mirar(x.ruta) }, "Ver dentro"));
          return li;
        })) : h("p", {}, "Aquí no hay más carpetas."),
      ];
    }

    function losCandidatos() {
      const texto = campo.value.trim();
      if (esRuta(texto)) return [h("ul", { class: "proy-lista" }, fila({ ...deRuta(texto), escrita: true }, { sub: texto }))];
      if (proy.error) return [h("p", { role: "alert" }, proy.error)];
      if (proy.lista === null) return [h("p", { role: "status" }, "Buscando carpetas en tu ordenador… (unos segundos)")];
      const palabras = sinTildes(texto).split(/\s+/).filter(Boolean);
      const hay = parecidas(proy.lista, para).filter((c) => {
        const donde = sinTildes(`${c.nombre} ${nombreBonito(c.nombre)}`);
        return palabras.every((x) => donde.includes(x));
      });
      const resto = proy.incompleto ? h("p", {}, SIN_TIEMPO) : null;
      if (!hay.length) return [h("p", {}, texto ? "No hay ninguna con ese nombre." : proy.incompleto ? SIN_TIEMPO : "No veo carpetas nuevas. Explora las tuyas."), texto ? resto : null];
      return [h("ul", { class: "proy-lista" }, ...hay.map((c) => fila(c))), resto];
    }

    function pintarCuerpo() {
      const arriba = cuerpo.scrollTop;
      const crear = para && !explorando && !campo.value.trim()
        ? [h("p", {}, "Aún no tiene carpeta."), h("button", { class: `btn${sel ? "" : " pri"}`, type: "button", onclick: () => guardar() }, "Crear una carpeta nueva"), h("h3", {}, "O usa una que ya tienes")]
        : [];
      poner(cuerpo, ...crear, ...(explorando ? lasCarpetas() : losCandidatos()));
      cuerpo.scrollTop = arriba;
    }

    function pintarPie() {
      const cambiar = enlace(explorando ? /*tr*/"‹ Volver al buscador" : "Explorar mis carpetas", () => {
        if (!explorando) return mirar(null);
        explorando = false; sel = null; pintar(); campo.focus();
      });
      if (!explorando) cambiar.prepend(trazo(TRAZO_CARPETA));
      poner(pie, error,
        sel ? h("p", { class: "proy-aviso", title: sel.corta }, "Claude podrá leer y cambiar lo que haya en esta carpeta.") : null,
        sel ? h("button", { class: "btn pri proy-anadir", type: "button", disabled: ocupado, onclick: () => guardar(sel.ruta) }, /*tr*/`Añadir ${nombreBonito(sel.nombre)}`)
          : cambiar);
    }
    function pintar() { pintarCuerpo(); pintarPie(); }

    campo.addEventListener("input", () => { explorando = false; sel = null; error.textContent = ""; pintar(); cuerpo.scrollTop = 0; });
    const forma = h("form", { class: "proy-busca", role: "search", onsubmit: (ev) => {
      ev.preventDefault();
      const filas = cuerpo.querySelectorAll(".proy-op:not(:disabled)");
      if (sel) guardar(sel.ruta);
      else if (campo.value.trim() && filas.length === 1) filas[0].click();
    } }, trazo(TRAZO_LUPA), campo);
    dlg.append(h("header", {}, h("h2", {}, titulo), h("span", { class: "spacer" }),
      h("button", { class: "c-ico", type: "button", "aria-label": "Cerrar", onclick: cerrar }, "✕")), forma, cuerpo, pie);

    document.body.append(dlg);
    if (!elegida) proy.lista = null; // se busca de nuevo: puede haber carpetas nuevas
    pintar();
    pedirCandidatos().then(() => { if (dlg.open && !explorando) pintar(); });
    dlg.showModal();
    // En el móvil el teclado taparía las carpetas: solo se abre si se pidió escribir.
    if (escribir || window.matchMedia("(pointer: fine)").matches) campo.focus();
  }

  // Qué pide cada conversación, por orden: una respuesta, paciencia o que la leas. `null`: nada.
  // `estado` lo calcula el núcleo en /api/sesiones: pregunta viva y mensaje en cola por el tope.
  const esperaPlaza = (s) => !!(s.estado || {}).enCola;
  const enCurso = (s) => esperaPlaza(s) || (s.data.lastRun || {}).status === "running";
  const tePregunta = (s) => !!(s.estado || {}).pregunta && !enCurso(s);
  const grupoDe = (s) => (tePregunta(s) ? "necesita" : enCurso(s) ? /*id*/"trabajando" : sinVer(s) && !s.data.pinnedAt ? "terminado" : null);

  const PAGINA = 30;
  const actividadDe = (s) => String(s.data.lastMessageAt || s.data.createdAt || "");
  const porActividad = (a, b) => actividadDe(b).localeCompare(actividadDe(a));
  const sinTildes = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  // «Hoy», «Ayer», «Martes 17» (esta semana) o «12 nov» (y el año si no es este).
  function etiquetaDia(iso) {
    const d = new Date(iso);
    if (!isFinite(d)) return "Sin fecha";
    const hoy = new Date();
    const dias = Math.round((new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5);
    if (dias === 0) return "Hoy";
    if (dias === 1) return "Ayer";
    const t = dias > 1 && dias < 7
      ? d.toLocaleDateString("es-ES", { weekday: "long", day: "numeric" })
      : d.toLocaleDateString("es-ES", { day: "numeric", month: "short", ...(d.getFullYear() !== hoy.getFullYear() ? { year: "numeric" } : {}) });
    return t.charAt(0).toUpperCase() + t.slice(1);
  }
  const horaDe = (iso) => { const d = new Date(iso); return isFinite(d) ? d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }) : ""; };
  // Fuera de los grupos por día (fijadas, ocultas, resultados): con su día delante.
  const cuandoDe = (iso) => { const dia = etiquetaDia(iso); return dia === /*tr*/"Hoy" ? horaDe(iso) : `${dia}, ${horaDe(iso)}`; };

  function porDia(lista, fila) {
    const out = [];
    let dia = null;
    for (const s of lista) {
      const d = etiquetaDia(actividadDe(s));
      if (d !== dia) { dia = d; out.push(h("div", { class: "c-grp c-dia" }, d)); }
      out.push(fila(s));
    }
    return out;
  }

  // Carga al bajar: cuando «Cargando más…» entra en pantalla, se pintan 30 más (también al tocarlo).
  function verMas() { S.chat.mostradas += PAGINA; pintarListaSesiones(); }
  const vigiaMas = "IntersectionObserver" in window
    ? new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) verMas(); }, { root: listaSes, rootMargin: "300px 0px" })
    : null;
  function observarMas(el) {
    if (!vigiaMas) return;
    vigiaMas.disconnect();
    if (el) vigiaMas.observe(el);
  }

  let tBuscar = null, nBusqueda = 0;
  function alEscribirBusqueda() {
    const b = S.chat.busqueda;
    b.q = buscadorEl.value;
    clearTimeout(tBuscar);
    const n = ++nBusqueda; // al teclear: una respuesta de antes ya no vale
    listaSes.scrollTop = 0;
    if (!b.q.trim()) { b.resultados = null; b.cargando = false; pintarListaSesiones(); return; }
    b.cargando = true;
    pintarListaSesiones();
    tBuscar = setTimeout(async () => {
      let r = null;
      try { r = await api(`/api/sesiones/buscar?q=${encodeURIComponent(b.q)}`); } catch (_) { r = []; }
      if (n !== nBusqueda) return; // llegó tarde: ya se escribió otra cosa
      b.resultados = Array.isArray(r) ? r : [];
      b.cargando = false;
      pintarListaSesiones();
    }, 250);
  }

  function pintarResultados() {
    const b = S.chat.busqueda;
    const palabras = sinTildes(b.q).split(/\s+/).filter(Boolean);
    const locales = S.chat.sesiones.filter((s) => {
      const t = sinTildes([s.data.title, nombreScope(s.data.scope), s.data.task].join(" "));
      return palabras.every((p) => t.includes(p));
    });
    const delServidor = new Map((b.resultados || []).map((r) => [r.id, r]));
    const ids = new Set([...locales.map((s) => s.id), ...delServidor.keys()]);
    const lista = [...ids].map(sesion).filter(Boolean).sort(porActividad);
    const n = lista.length;
    poner(listaSes,
      h("div", { class: "c-grp" }, b.cargando ? (n ? `${n} por ahora · buscando en los mensajes…` : "Buscando…") : `${n} ${n === 1 ? "resultado" : "resultados"}`),
      n ? lista.map((s) => filaSesion(s, { conDia: true, snippet: (delServidor.get(s.id) || {}).snippet })) : null,
      !n && !b.cargando ? h("div", { class: "empty" }, "Ninguna conversación con esas palabras.") : null);
    observarMas(null);
  }

  function filaSesion(s, { conDia = false, snippet = "" } = {}) {
    const d = s.data, fijada = !!d.pinnedAt, oculta = !!d.hiddenAt;
    const nueva = sinVer(s), fallo = d.lastRun && d.lastRun.status === "failed";
    const curso = d.lastRun && d.lastRun.status === "running";
    const nAg = curso ? subagentesActivos(s) : 0;
    return h("div", { class: `c-ses-fila${s.id === S.chat.sesion ? " on" : ""}${fijada ? " fijada" : ""}${oculta ? " oculta" : ""}` },
      h("button", { class: `c-ses${nueva ? " nueva" : ""}`, type: "button", onclick: () => abrirSesion(s.id) },
        h("span", { class: "c-ses-t" }, h("span", { class: "c-ses-tt" }, d.title || "Conversación"),
          tePregunta(s) ? h("span", { class: "c-ses-fin pregunta" }, "Te pregunta")
            : nueva ? h("span", { class: `c-ses-fin${fallo ? " mal" : ""}` }, fallo ? "Falló" : "Terminó") : null,
          esAuto(s) ? h("span", { class: "c-auto-tag", title: "La arrancó el sistema, no tú" }, "Auto") : null,
          esperaPlaza(s) ? h("span", { class: "c-ses-cola" }, "En cola") : null,
          curso && !nAg ? h("span", { class: "pulse", title: "Trabajando…", "aria-label": "Trabajando" }) : null,
          nAg ? h("span", { class: "c-ag-cuenta", title: textoActivos(nAg), "aria-label": textoActivos(nAg) }, h("span", { class: "c-ag-punto", "aria-hidden": "true" }), String(nAg)) : null),
        h("span", { class: "c-ses-m" }, punto(colorScope(d.scope)), nombreScope(d.scope), d.task ? ` · ${d.task}` : "", ` · ${conDia ? cuandoDe(actividadDe(s)) : horaDe(actividadDe(s))}`, ctxLista(d.contexto)),
        snippet ? h("span", { class: "c-ses-snip" }, snippet) : null),
      h("span", { class: "c-ses-acc" }, accionesSesion(s)));
  }

  // Fijar y ocultar, en la fila de la lista y en la cabecera de la conversación.
  function accionesSesion(s) {
    const d = s.data;
    const renombrar = botonIcono("editar", "Cambiar el título", (ev) => editarTitulo(s.id, tituloDe(ev.currentTarget)));
    if (d.hiddenAt) return [renombrar, botonIcono("mostrar", "Volver a la lista", () => cambiarSesion(s.id, { hidden: false }))];
    return [
      renombrar,
      botonIcono("pin", d.pinnedAt ? "Quitar de fijadas" : "Fijar arriba como pendiente", () => cambiarSesion(s.id, { pinned: !d.pinnedAt }), !!d.pinnedAt),
      botonIcono("ocultar", "Ocultar de la lista", () => cambiarSesion(s.id, { hidden: true })),
    ];
  }

  function botonIcono(icono, titulo, alPulsar, activo) {
    return h("button", {
      class: `c-ico${activo ? " on" : ""}`, type: "button", title: titulo, "aria-label": titulo,
      "aria-pressed": activo === undefined ? null : String(!!activo),
      onclick: parar((ev) => alPulsar(ev)),
    }, iconoVoz(icono));
  }

  // El elemento del título que toca editar: el de la fila de la lista o el de la cabecera.
  function tituloDe(boton) {
    const fila = boton.closest(".c-ses-fila");
    return fila ? fila.querySelector(".c-ses") : cabHilo.querySelector("h2");
  }

  // Cambiar el título: un campo de texto en lugar del título; Intro guarda, Esc cancela.
  function editarTitulo(id, ref) {
    const s = sesion(id);
    if (!s || !ref || ref.style.display === "none") return;
    const actual = s.data.title || "";
    const entrada = h("input", { class: "c-titulo-ed", type: "text", value: actual, maxlength: "120", "aria-label": "Título de la conversación" });
    let hecho = false;
    const cab = ref.closest(".c-cab");
    const cerrar = () => { entrada.remove(); ref.style.display = ""; if (cab) cab.classList.remove("editando"); };
    const guardar = async () => {
      if (hecho) return;
      hecho = true;
      const nuevo = entrada.value.trim();
      if (nuevo && nuevo !== actual) await cambiarSesion(id, { title: nuevo });
      cerrar();
    };
    entrada.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Enter") { ev.preventDefault(); guardar(); }
      else if (ev.key === "Escape") { hecho = true; cerrar(); }
    });
    entrada.addEventListener("blur", guardar);
    ref.style.display = "none";
    if (cab) cab.classList.add("editando");
    ref.before(entrada);
    entrada.focus(); entrada.select();
  }

  async function cambiarSesion(id, cambios) {
    let doc;
    try { doc = await api(`/api/sesiones/${encodeURIComponent(id)}`, { metodo: "PATCH", cuerpo: cambios }); }
    catch (e) { if (e.status !== 0 && e.status !== 401) { aviso(e.message || "No se pudo guardar."); setTimeout(() => aviso(""), 5000); } return null; }
    const i = S.chat.sesiones.findIndex((s) => s.id === id);
    if (i >= 0) S.chat.sesiones[i] = { ...doc, estado: S.chat.sesiones[i].estado }; // `estado` solo viene en la lista
    if (cambios.hidden === true && S.chat.sesion === id) volverALista(); // limpiar es quitarla de delante
    else if (S.chat.sesion === id) cabeceraSesion();
    pintarListaSesiones();
    return doc;
  }

  function cerrarConversacion() {
    S.chat.sesion = null; S.chat.nueva = null; recordarSesion(null); cerrarFuente(); pintarListaSesiones(); pintarNueva();
  }
  // «‹» del móvil: como el botón atrás si la conversación dejó su entrada en el historial.
  const volverALista = () => {
    if (!window.SBT) cerrarConversacion();
    else if (hojaChat()) soltarHoja().then(() => SBT.atras("c", cerrarConversacion));
    else SBT.atras("c", cerrarConversacion);
  };
  // «‹» y el gesto: a donde se estaba (la lista, el Feed, «En directo»…), no siempre a la lista.
  const salirDelHilo = () => {
    if (!window.SBT) cerrarConversacion();
    else if (hojaChat()) soltarHoja().then(() => SBT.volver(cerrarConversacion));
    else SBT.volver(cerrarConversacion);
  };
  // Pulsar «Chat» (la pestaña o «ve a chat» por voz) lleva siempre a la lista de conversaciones, nunca a la
  // última abierta (si no, no había forma de llegar al historial). Estando ya en Chat con una abierta, «atrás» como la «‹»;
  // llegando desde otra vista, la conversación no dejó entrada en el historial: se cierra sin más. Recargar la página
  // sigue reabriendo la de `sb-sesion`: eso no pasa por aquí.
  function alPulsarChat() {
    if (!conversacion()) return;
    if (window.SBT && SBT.vista() === "chat") volverALista(); else cerrarConversacion();
  }
  // Lo abierto en el chat, para el historial: una conversación, «+» (una nueva) o nada (la lista).
  const conversacion = () => S.chat.sesion || (S.chat.nueva ? "+" : null);
  // Atrás o adelante del navegador: pone esa conversación sin dejar otra entrada (tablero.js repinta).
  // Una nueva sin enviar vuelve con su tarea (la última que se abrió).
  let ultimaNueva = null;
  function irAConversacion(c) {
    if (c === conversacion()) return;
    if (!c) cerrarConversacion();
    else if (c === "+") nuevaDelFiltro(ultimaNueva);
    else ponerSesion(c);
  }

  function cabecera(titulo, extra) {
    poner(cabHilo,
      h("button", { class: "btn sm c-volver sb-volver", type: "button", "aria-label": "Volver", onclick: salirDelHilo }, "‹"),
      h("h2", { title: "Doble clic para cambiar el título", ondblclick: (ev) => { if (S.chat.sesion) editarTitulo(S.chat.sesion, ev.currentTarget); } }, titulo),
      h("span", { class: "spacer" }), extra || null);
  }

  // Proveedores de fuera de Claude (`proveedor/modelo`): nombre entero y corto.
  const PROVEEDORES = { "opencode-go": ["OpenCode Go", "Go"], opencode: ["OpenCode Zen", "Zen"], atomic: ["Atomic Chat", "Atomic"], ollama: ["Ollama", "Ollama"], codex: ["Codex", "Codex"] };
  function proveedorDe(m) {
    const p = String(m || "").split("/");
    return p.length > 1 && Object.prototype.hasOwnProperty.call(PROVEEDORES, p[0]) ? p[0] : "";
  }
  // El motor que corre un modelo: "codex", "opencode" o "" (Claude).
  const motorDe = (m) => (/^codex\//.test(m || "") ? "codex" : proveedorDe(m) ? "opencode" : "");
  // El símbolo de quien sirve el modelo, a una tinta. Go y Zen comparten el de OpenCode: el nombre entero va en su etiqueta.
  const LOGO_PROVEEDOR = { claude: "claude-c", codex: "codex", "opencode-go": "opencode", opencode: "opencode", atomic: "atomic", ollama: "ollama" };
  function logoProveedor(id, adorno) { // `adorno`: el nombre ya está escrito al lado
    if (!LOGO_PROVEEDOR[id]) return null;
    return h("i", { class: "nv-logo", "data-prov": id, ...(adorno ? { "aria-hidden": "true" } : { role: "img", "aria-label": id === "claude" ? "Claude" : PROVEEDORES[id][0] }), style: `--logo:url(/static/logos/${LOGO_PROVEEDOR[id]}.svg)` });
  }
  // Al lado de su símbolo, el modelo va sin el nombre del proveedor: «kimi-k3.2-flash».
  const modeloSolo = (m) => (proveedorDe(m) && m !== "codex/default" ? m.slice(m.indexOf("/") + 1) : nombreModelo(m));
  // Con palabras, el modelo y de dónde viene: «Sonnet · Claude», «qwen3:8b · Ollama».
  function modeloYProveedor(m) {
    const de = proveedorDe(m), t = String(m || "");
    if (!t) return "";
    if (de === "codex") return t === "codex/default" ? "Codex" : `${t.slice(6)} · Codex`;
    return de ? `${t.slice(t.indexOf("/") + 1)} · ${PROVEEDORES[de][0]}` : `${nombreModelo(t)} · Claude`;
  }
  // «opus» → «Opus»; «claude-haiku-5-5» → «Haiku 5.5».
  function nombreModelo(m) {
    const t = String(m || "");
    if (t === "codex/default") return "Codex";
    const de = proveedorDe(t); // un modelo de fuera de Claude: «glm-5.3-flash (Go)»
    if (de) return `${t.slice(t.indexOf("/") + 1)} (${PROVEEDORES[de][1]})`;
    const x = /^claude-([a-z]+)-(\d+)-(\d+)/.exec(t);
    const base = x ? x[1] : t;
    const nombre = base ? base[0].toUpperCase() + base.slice(1) : "";
    return x ? `${nombre} ${x[2]}.${x[3]}` : nombre;
  }
  const modeloDeEmpresa = (scope) => (scope ? (S.scopes.find((s) => s.id === scope) || {}).modelo : S.modeloSinProyecto) || "";

  function ponerSesion(id) {
    marcarVista(id);
    S.chat.nueva = null;
    if (S.chat.sesion !== id) { S.chat.sesion = id; cerrarFuente(); ultimoActivos = -1; }
    recordarSesion(id);
    S.chat.turnos.clear();
    refrescarParar();
    turnosC.replaceChildren(); // pintarChat, al montar la vista, carga el hilo
  }
  // reemplazar: tras un cambio a Chat que ya dejó su entrada (Hablar de una tarea).
  function abrirSesion(id, reemplazar) {
    ponerSesion(id);
    if (window.SBT) SBT.setView("chat", { reemplazar });
  }

  // «Nueva» con la lista filtrada por un proyecto sin carpeta: se le pide antes de escribir.
  function nuevaDelFiltro(tarea) {
    nuevaConversacion(tarea);
    if (!tarea && !(window.SBESP && SBESP.activo) && sinCarpeta(S.filtro)) elegirProyecto(S.filtro);
  }
  function nuevaConversacion(tarea, reemplazar, borrador) {
    S.chat.sesion = null;
    recordarSesion(null);
    cerrarFuente();
    S.chat.turnos.clear();
    refrescarParar();
    // En el espacio de un plugin se habla de lo suyo, no de un proyecto: sin él, Claude ve sus datos y no toca código.
    // Un borrador propuesto («Crear uno», una investigación) sí es un encargo y necesita dónde trabajar.
    const enEspacio = !tarea && !borrador && window.SBESP && SBESP.activo;
    S.chat.nueva = { scope: enEspacio ? "" : (tarea && tarea.scope) || (!sinCarpeta(S.filtro) && S.filtro) || (conCarpeta()[0] || {}).id || "", tarea };
    ultimaNueva = tarea || null;
    pintarListaSesiones();
    pintarNueva();
    if (window.SBT) SBT.nav(reemplazar);
  }

  async function abrirChatDeTarea(taskId, scope, titulo) {
    await cargarSesiones().catch(() => null);
    const propias = S.chat.sesiones.filter((s) => s.data.task === taskId);
    // Solo se sustituye la entrada si ya se está en el chat (desde la ficha): desde el Feed se apila, y atrás vuelve a él.
    const ya = !window.SBT || SBT.vista() === "chat";
    if (propias.length) abrirSesion(propias[0].id, ya); // vienen ordenadas: la más reciente, primero
    else { nuevaConversacion({ id: taskId, scope, titulo }, ya); if (window.SBT) SBT.setView("chat", { reemplazar: ya }); }
  }
  // Desde la ficha del tablero (justo después, tablero.js cambia a la vista Chat).
  function hablarDeTarea(taskId, scope, titulo) { abrirChatDeTarea(taskId, scope, titulo); }
  // Una conversación ligada a algo de una extensión (`BandejaExt.hablarDe`): {campo, id, scope, titulo, cabecera,
  // vacio}. Reabre la que ya tenga `data[campo] === id`; si no, empieza una nueva cuyo primer mensaje lleva
  // `{[campo]: id}` en el cuerpo (la ruta de la extensión sabe qué hacer con él).
  const CAMPOS_PROPIOS = new Set(["texto", "adjuntos", "scope", "task", "model"]);
  async function hablarDeExt(o) {
    if (!o || !/^[a-z][A-Za-z0-9_]*$/.test(String(o.campo || "")) || CAMPOS_PROPIOS.has(o.campo) || !o.id) { console.error("bandeja: hablarDe necesita campo e id"); return; }
    await cargarSesiones().catch(() => null);
    const propias = S.chat.sesiones.filter((s) => s.data[o.campo] === o.id);
    camposLigados.add(o.campo);
    const ya = !window.SBT || SBT.vista() === "chat"; // como `abrirChatDeTarea`
    if (propias.length) abrirSesion(propias[0].id, ya);
    else {
      nuevaConversacion({ id: o.id, scope: o.scope, titulo: o.titulo, ext: { campo: o.campo, ruta: o.ruta, cabecera: o.cabecera || "Conversación", vacio: o.vacio || "" } }, ya);
      if (window.SBT) SBT.setView("chat", { reemplazar: ya });
    }
  }
  const LIMITES_CODEX = "Puede leer y cambiar ficheros; no puede hacer commits, usar internet ni preguntarte con botones.";
  // Un chat nuevo con el mensaje ya escrito, sin enviarlo: lo envía la persona. Va en su propio borrador («propuesta»):
  // lo que hubiera a medias en «Nueva conversación» no se toca.
  function proponerBorrador(texto, scope) {
    if (typeof texto !== "string" || !texto.trim()) return;
    S.chat.borradores.propuesta = texto;
    delete S.chat.adjuntos.propuesta;
    // Otra propuesta es otro mensaje: el cuadro de la anterior se retira, aunque su dictado siga esperando al PC.
    const anterior = compositores.get("propuesta");
    if (anterior) { anterior.retirado = true; compositores.delete("propuesta"); }
    nuevaConversacion(null, true, true);
    S.chat.nueva.clave = "propuesta";
    if (typeof scope === "string" && scope) S.chat.nueva.scope = scope;
    pintarNueva();
    if (window.SBT) SBT.setView("chat");
  }
  // «Crear uno» (Plugins): sin ningún proyecto el chat no podría escribir, así que antes se añade el de los plugins.
  let abriendoPlugin = false;
  async function borradorPlugin(texto) {
    if (abriendoPlugin) return;
    if (!conCarpeta().length && S.puedeAnadir) {
      abriendoPlugin = true;
      try {
        await api("/api/proyectos/plugins", { metodo: "POST", cuerpo: {} });
        await cargarScopes();
      } catch (e) {
        avisoBreve(e.status === 0 ? "Sin conexión con tu ordenador. Comprueba que Scroll Builder sigue encendido y vuelve a intentarlo." : e.message);
        return;
      } finally { abriendoPlugin = false; }
      pintarListaSesiones();
      repintarTablero();
    }
    proponerBorrador(texto);
  }
  // La guía en el panel ancho, en el sitio del «Elige una conversación…».
  function guiaEnPanel(guia) {
    const antes = turnosC.querySelector(":scope>.pu"), vacio = turnosC.querySelector(":scope>.empty.box");
    if (antes) antes.remove();
    if (vacio) vacio.hidden = !!guia;
    if (guia) turnosC.append(guia);
  }
  ANCHO.addEventListener("change", () => { if (nodoC.isConnected) pintarListaSesiones(); });
  const textoNueva = (scope, modelo) => (scope && (motorDe(modelo) === "codex" || (!modelo && S.codexPorDefecto))
    ? `Codex trabajará en ${nombreScope(scope)}. ${LIMITES_CODEX}`
    : !scope && (motorDe(modelo) === "codex" || (!modelo && S.codexPorDefecto))
    ? "Codex contestará sin cargar ningún proyecto: solo lee lo que adjuntes; no cambia ficheros ni usa internet."
    : scope && motorDe(modelo) === "opencode"
    ? /*tr*/`${modeloYProveedor(modelo)} trabajará en ${nombreScope(scope)}, con su contexto y sus reglas.`
    : scope
    ? `Claude trabajará en ${nombreScope(scope)}, con su contexto y sus reglas.`
    : "Para preguntar algo suelto. Claude no carga ningún proyecto ni reglas: busca en la web y lee lo que adjuntes, y gasta mucho menos.");
  function pintarNueva(enSitio) { // `enSitio`: el chat no ha salido de la página
    const n = S.chat.nueva;
    if (n && enSitio && mantenerRecien(n)) return;
    turnosC.replaceChildren();
    if (!n) {
      cabecera("Chat");
      turnosC.append(h("div", { class: "empty box" }, "Elige una conversación o empieza una nueva. Claude Code trabaja en este ordenador, en la carpeta del proyecto que elijas."));
      zonaComponer.replaceChildren();
      nodoC.classList.remove("con-hilo");
      if (ANCHO.matches && conPrimeros()) pintarListaSesiones(); // la guía vuelve al panel
      return;
    }
    const ext = n.tarea && n.tarea.ext ? n.tarea : null, tarea = ext ? null : n.tarea; // `ext`: BandejaExt.hablarDe
    cabecera(ext ? ext.ext.cabecera : tarea ? `Sobre ${tarea.id}` : "Nueva conversación",
      tarea ? h("button", { class: "tlink", type: "button", "data-open": tarea.id }, "Ver tarea") : null);
    turnosC.append(h("div", { class: "empty" }, ext ? ext.ext.vacio : tarea
      ? `Lo que escribas lo recibe quien lleva ${tarea.id} (${tarea.titulo || ""}), con el contexto de la tarea.`
      : textoNueva(n.scope, n.model || deNivel(n))));
    const enviar = async (texto, adjuntos, m) => { // `m`: la conversación nueva tal como estaba al pulsar Enviar
      const ids = adjuntos.map((a) => a.id);
      if (!ext && !tarea) await Promise.race([cuotasAlDia(m), dormir(2500)]); // sin red, sale con lo último sabido
      const cuerpo = ext ? { texto, [ext.ext.campo]: ext.id, adjuntos: ids } : tarea ? { texto, task: tarea.id, adjuntos: ids } : { texto, scope: m.scope, adjuntos: ids, ...(m.model || deNivel(m) ? { model: m.model || deNivel(m) } : {}), ...esfuerzoDeNueva(m), ...(window.SBESP && SBESP.activo ? { espacio: SBESP.activo.id, espacio_origen: SBESP.activo.de } : {}) };
      const r = await enviarSeguro({ ruta: (ext && ext.ext.ruta) || "/api/sesiones", propia: !!(ext && ext.ext.ruta), cuerpo, texto });
      if (!r) return; // guardado en el móvil: se envía al volver la conexión
      await cargarSesiones().catch(() => null);
      if (S.chat.nueva === n) await soltarHoja();
      // Enviar espera al dictado: si mientras tanto se abrió otra conversación, la nueva se crea y sale en
      // la lista, pero la pantalla no salta a ella.
      if (S.chat.nueva !== n) { pintarListaSesiones(); return; }
      S.chat.nueva = null;
      S.chat.sesion = r.session.id;
      recordarSesion(r.session.id);
      if (window.SBT) SBT.nav(true); // la entrada «nueva» pasa a ser esta conversación
      S.chat.turnos.clear();
      turnosC.replaceChildren();
      pintarListaSesiones();
      cabeceraSesion();
      pintarComponerSesion();
      if (r.run) anadirTurno({ run: r.run.id, status: r.run.data.status, texto, steps: [], error: r.run.data.error, prompt: r.run.data.prompt, createdAt: r.run.data.createdAt, adjuntos });
      escuchar(r.session.id);
      abajo(true);
    };
    enviar.fijar = () => ({ ...n });
    componer(ext ? `${ext.ext.campo}:${ext.id}` : tarea ? `tarea:${tarea.id}` : n.clave || "nueva", enviar, null, undefined, () => ({ scope: n.scope }));
    pintarBarra();
    pintarRecien(n);
  }

  // La app se repinta sola cada poco: con la tarjeta ya puesta se deja donde está (su página no se recarga, el foco no se
  // pierde y un envío en marcha sigue siendo uno) y solo se pone al día lo de alrededor. Al volver de otra vista se pide otra vez.
  const conConversacion = (scope) => misSesiones().some((s) => s.data.scope === scope);
  let recien = null; // {n, scope, nodo}
  const empezados = new Set(); // proyectos cuyo primer mensaje ya llegó y aún no está en la lista
  // ¿Ya hay un primer mensaje de `scope` saliendo, guardado en el móvil o confirmado? «Empezar por aquí» no lo repite.
  const primerMensajeEnCamino = (scope) => empezados.has(scope) || conConversacion(scope) || saliendo("nueva", scope)
    || (!!cola && cola.lista().some((i) => i.tipo === "mensaje" && i.ruta === "/api/sesiones" && i.estado !== "fallido" && i.cuerpo.scope === scope));
  function ajustarRecien() {
    const b = recien && recien.nodo.querySelector(".pn-crear");
    if (b) b.disabled = primerMensajeEnCamino(recien.scope);
  }
  window.addEventListener("sb-cola", ajustarRecien); // lo guardado salió, falló o se descartó
  function mantenerRecien(n) {
    if (!recien || recien.n !== n || recien.scope !== n.scope || !turnosC.contains(recien.nodo) || zonaComponer.dataset.clave !== "nueva" || conConversacion(n.scope)) return false;
    const op = zonaComponer.querySelector(".c-opciones");
    if (op && !op.open && !op.contains(document.activeElement)) op.replaceWith(opcionesChat());
    pintarAyuda();
    pintarBarra();
    return true;
  }

  // Cambia el modelo en el mismo proyecto: cambia el texto; la tarjeta, si está, se queda.
  function retocarTexto(n, vacio) {
    if (!vacio || vacio.querySelector(".pn-tarjeta")) return;
    vacio.textContent = textoNueva(n.scope, n.model || deNivel(n));
    pintarRecien(n);
  }

  // Un proyecto creado hablando y aún sin conversaciones: su tarjeta (proyecto-nuevo.js) en el sitio del texto.
  async function pintarRecien(n) {
    const vacio = turnosC.querySelector(":scope>.empty"), scope = n.scope;
    if (!vacio || n.tarea || n.clave || !scope || !window.SBPN || conConversacion(scope)) return;
    vacio.textContent = ""; // que el texto no asome antes que la tarjeta
    const tarjeta = await window.SBPN.tarjeta(scope, {
      async alEmpezar(mensaje) {
        const clave = zonaComponer.dataset.clave, c = compositores.get(clave);
        if (c.btn.disabled || primerMensajeEnCamino(scope)) return ajustarRecien();
        const fijado = c.alEnviar.fijar(), fin = apuntarEnvio(clave, fijado.scope, mensaje);
        c.btn.disabled = true;
        try { await c.alEnviar(mensaje, [], fijado); }
        catch (e) { avisoBreve(e.message || "No se pudo enviar."); }
        finally { c.btn.disabled = false; fin(); }
      },
      alContar() { const ta = zonaComponer.querySelector("textarea"); if (ta) ta.focus(); },
    }).catch(() => null);
    if (S.chat.nueva !== n || n.scope !== scope || !vacio.isConnected || vacio.textContent) return;
    if (tarjeta) { vacio.replaceChildren(tarjeta); recien = { n, scope, nodo: tarjeta }; ajustarRecien(); } else vacio.textContent = textoNueva(scope, n.model || deNivel(n));
  }

  // La barra de proyectos, justo encima de la caja (DESIGN.md §5): los que más tokens tienen asignados, «Ver más» y «+».
  const A_LA_VISTA = 3;
  // A igual asignación (o sin ninguna), por la última conversación de la persona; uno sin ninguna cuenta desde que se creó.
  function proyectosEnOrden() {
    const ultima = new Map();
    for (const s of misSesiones()) if (s.data.scope && actividadDe(s) > (ultima.get(s.data.scope) || "")) ultima.set(s.data.scope, actividadDe(s));
    const uso = (s) => ultima.get(s.id) || s.creado || "";
    return [...S.scopes].sort((a, b) => (b.asignado || 0) - (a.asignado || 0) || uso(b).localeCompare(uso(a)));
  }
  // El proyecto que marca la barra; `null`: aquí no va. No va en lo ligado a una tarea, a un informe o a algo de una
  // extensión (`hablarDe`), ni en el espacio de un plugin.
  const camposLigados = new Set(["task", "informe"]);
  function proyectoDeBarra() {
    const id = S.chat.sesion, n = S.chat.nueva;
    const enEspacio = !!(window.SBESP && SBESP.activo);
    if (!id) return n && !n.tarea && (!enEspacio || n.clave === "propuesta") ? n.scope : null;
    const d = (sesion(id) || {}).data;
    if (!d || enEspacio || d.espacio || [...camposLigados].some((c) => d[c])) return null;
    return d.scope || "";
  }
  function pintarBarra() {
    if (S.chat.sesion && zonaComponer.dataset.clave !== S.chat.sesion) return; // el cuadro aún es de otra
    const actual = zonaComponer.querySelector(".c-empresas");
    const elegido = proyectoDeBarra();
    if (elegido === null) { if (actual) actual.remove(); return; }
    const barra = barraProyectos(elegido);
    if (!actual) { const form = zonaComponer.querySelector(".c-form"); if (form) form.before(barra); }
    else if (actual.dataset.firma !== barra.dataset.firma) cambiarBarra(actual, barra); // igual: no se toca
  }
  // Llegan proyectos o conversaciones con la barra en uso: «Ver más» sigue abierto y el foco, donde estaba.
  function cambiarBarra(vieja, barra) {
    const menu = vieja.querySelector(".c-proy-menu"), abierto = !!menu && !menu.hidden, alto = abierto ? menu.scrollTop : 0;
    const foco = vieja.contains(document.activeElement) ? document.activeElement.dataset.p : null;
    if (abierto) vieja.abrir(false);
    vieja.replaceWith(barra);
    if (abierto && barra.abrir) { barra.abrir(true); barra.querySelector(".c-proy-menu").scrollTop = alto; }
    if (!foco) return;
    const el = [...barra.querySelectorAll("[data-p]")].find((x) => x.dataset.p === foco && x.getClientRects().length);
    const destino = el || barra.querySelector(".c-proy-mas");
    if (destino) destino.focus({ preventScroll: true });
  }

  // Desplaza solo la tira (`scrollIntoView` movería también la página). El margen deja ver el aro del foco.
  function traerALaVista(tira, chip) {
    if (!chip || !tira.clientWidth) return;
    const margen = 4, desde = chip.offsetLeft - margen, hasta = chip.offsetLeft + chip.offsetWidth + margen;
    if (desde < tira.scrollLeft) tira.scrollLeft = desde;
    else if (hasta > tira.scrollLeft + tira.clientWidth) tira.scrollLeft = hasta - tira.clientWidth;
  }

  function barraProyectos(elegido) {
    const orden = proyectosEnOrden();
    const aLaVista = orden.slice(0, A_LA_VISTA);
    // El elegido siempre se ve: si no está entre ellos, ocupa el sitio del último.
    if (!aLaVista.some((s) => s.id === elegido)) aLaVista.splice(A_LA_VISTA - 1, 1, orden.find((s) => s.id === elegido) || { id: elegido, name: nombreScope(elegido) });
    const resto = [...orden, { id: "", name: SIN_PROYECTO }].filter((s) => !aLaVista.some((v) => v.id === s.id));
    const caja = h("div", { class: "c-empresas", role: "group", "aria-label": "Proyecto" });
    caja.dataset.firma = JSON.stringify([!!S.chat.sesion, S.puedeAnadir, elegido, ...[aLaVista, resto].map((l) => l.map((s) => [s.id, s.name, colorScope(s.id)]))]);
    const enMarcha = S.chat.sesion ? "Abre una conversación nueva en este proyecto" : null;
    const nombre = (s) => [s.id ? punto(colorScope(s.id)) : null, h("span", { class: "c-proy-n" }, s.name)];
    const chips = aLaVista.map((s) => h("button", {
      class: `chip${s.id === elegido ? " on" : ""}`, type: "button", "aria-pressed": String(s.id === elegido),
      title: s.id === elegido ? s.name : enMarcha || s.name, "data-p": `p:${s.id}`, onclick: () => { if (s.id !== proyectoDeBarra()) elegirProyecto(s.id); },
    }, ...nombre(s)));

    let mas = null, menu = null;
    if (resto.length || S.puedeAnadir) {
      const fuera = (ev) => { if (!caja.isConnected || !caja.contains(ev.target)) cerrar(); };
      const esc = (ev) => {
        if (!caja.isConnected) { cerrar(); return; }
        if (ev.key !== "Escape") return;
        ev.preventDefault(); ev.stopPropagation(); // que no pare la respuesta en marcha
        cerrar(); mas.focus();
      };
      const abrir = (si) => {
        menu.hidden = !si;
        mas.setAttribute("aria-expanded", String(si));
        const accion = si ? "addEventListener" : "removeEventListener";
        document[accion]("pointerdown", fuera);
        document[accion]("keydown", esc, true);
        if (si) menu.style.left = `${Math.max(0, Math.min(mas.offsetLeft, caja.clientWidth - menu.offsetWidth))}px`;
      };
      const cerrar = () => abrir(false);
      caja.abrir = abrir;
      mas = h("button", { class: "chip c-proy-mas", type: "button", "data-p": "mas", "aria-expanded": "false", onclick: () => abrir(menu.hidden) }, "Ver más");
      // Antes de actuar, el foco vuelve a «Ver más»: lo que se abra lo devuelve ahí.
      const fila = (p, al, hijos, titulo) => h("button", { type: "button", title: titulo, "data-p": p, onclick: () => { cerrar(); mas.focus(); al(); } }, ...hijos);
      menu = h("div", { class: "c-proy-menu", hidden: true },
        ...resto.map((s) => fila(`p:${s.id}`, () => elegirProyecto(s.id), nombre(s), enMarcha || s.name)),
        S.puedeAnadir ? fila("carpeta", anadirCarpeta, ["Añadir una carpeta"]) : null);
      caja.addEventListener("focusout", (ev) => { if (ev.relatedTarget && !caja.contains(ev.relatedTarget)) cerrar(); });
    }
    // Los chips se desplazan en su línea; «Ver más» y «+» no se mueven.
    const tira = h("div", { class: "c-proy-tira" }, ...chips);
    tira.addEventListener("focusin", (ev) => traerALaVista(tira, ev.target));
    // Al ponerse en pantalla o cambiar de ancho, el elegido queda a la vista.
    if (window.ResizeObserver) new ResizeObserver(() => traerALaVista(tira, tira.querySelector('[aria-pressed="true"]'))).observe(tira);
    poner(caja, tira, mas, menu,
      S.puedeAnadir ? h("button", { class: "chip c-proy-nuevo", type: "button", "data-p": /*id*/"nuevo", "aria-label": "Nuevo proyecto", title: "Nuevo proyecto", onclick: nuevoProyecto }, iconoVoz("mas")) : null);
    return caja;
  }

  const anadirCarpeta = () => dialogoProyecto({ alConversar: elegirProyecto });
  // Lo que hace «+»: crear un proyecto hablando. Si esa pantalla no cargó, el diálogo de siempre.
  const nuevoProyecto = () => (window.SBPN ? window.SBPN.abrir() : anadirCarpeta());

  // En una conversación nueva cambia su proyecto; en una empezada (que no cambia de carpeta) abre otra en el elegido.
  function elegirProyecto(id) {
    const falta = sinCarpeta(id);
    if (falta) { dialogoProyecto({ para: falta, alConversar: elegirProyecto }); return; }
    const n = S.chat.nueva;
    if (!S.chat.sesion && n && !n.tarea) elegirEnNueva(n, id);
    else { llevarAlBorradorNuevo(S.chat.sesion); conversarEn(id); }
    const chip = zonaComponer.querySelector('.c-empresas [aria-pressed="true"]');
    if (chip) chip.focus({ preventScroll: true });
  }

  // Lo que se estaba escribiendo se va con quien cambia de proyecto: la caja no se vacía al tocar un chip. Se queda en
  // su conversación si se está enviando o dictando, o si es el resumen que dejó «Llevar a un proyecto».
  function llevarAlBorradorNuevo(id) {
    const cuadro = id && compositores.get(id), destino = compositores.get("nueva");
    if (!cuadro || cuadro.btn.disabled || cuadro.voz.vivo() || (destino && (destino.btn.disabled || destino.voz.vivo()))) return;
    if (saliendo(id) || saliendo("nueva")) return; // al acabar, el envío borra su borrador y se llevaría lo juntado
    if (window.SBLLEVAR && window.SBLLEVAR.texto(id, (sesion(id) || {}).data) !== null) return;
    const texto = S.chat.borradores[id] || "";
    if (texto.trim()) {
      S.chat.borradores.nueva = [S.chat.borradores.nueva, texto].filter((t) => t && t.trim()).join("\n\n");
      delete S.chat.borradores[id];
    }
    const suyos = S.chat.adjuntos[id] || [];
    const nuevos = S.chat.adjuntos.nueva || (S.chat.adjuntos.nueva = []);
    nuevos.push(...suyos.splice(0, Math.max(0, ADJ_MAX - nuevos.length))); // lo que no quepa se queda donde estaba
  }

  function elegirEnNueva(n, id) {
    n.scope = id;
    if (!id && motorDe(n.model) === "opencode") n.model = null;
    pintarBarra();
    const vacio = turnosC.querySelector(".empty");
    if (vacio) vacio.textContent = textoNueva(id, n.model || deNivel(n));
    pintarRecien(n);
    pintarAyuda();
    const op = zonaComponer.querySelector(".c-opciones"); // los modelos que valen dependen del proyecto
    if (op) op.replaceWith(opcionesChat());
  }

  // La conversación deja de llevar las instrucciones del espacio donde se abrió, desde el siguiente mensaje.
  async function quitarEspacio(id) {
    try { await api(`/api/sesiones/${id}`, { metodo: "PATCH", cuerpo: { espacio: null } }); await cargarSesiones(); }
    catch (_) { avisoBreve("No se pudo quitar. Vuelve a intentarlo."); return; }
    if (S.chat.sesion === id) cabeceraSesion();
  }
  function cabeceraSesion() {
    const id = S.chat.sesion;
    const s = sesion(id);
    const d = (s && s.data) || {};
    const compactar = h("button", { class: "btn sm c-compactar", type: "button", title: "Resume la conversación para liberar contexto (/compact)", onclick: () => compactarSesion(id, compactar) }, "Compactar");
    cabecera(d.title || "Conversación", [
      d.model ? h("span", { class: "c-modelo-tag", title: modeloYProveedor(modeloEfectivo(d)) + "\n" + "Modelo de esta conversación (se cambia en ⋯, junto a Enviar)" }, logoProveedor(proveedorDe(modeloEfectivo(d)) || "claude"), h("span", {}, modeloSolo(modeloEfectivo(d)))) : null,
      botonAg, ctxCaja, compactar,
      d.task ? h("button", { class: "tlink", type: "button", "data-open": d.task }, `Ver ${d.task}`) : null,
      d.espacio && EXT.etiquetaEspacio ? EXT.etiquetaEspacio(d.espacio, () => quitarEspacio(id), d.espacio_origen) : null,
      s ? accionesSesion(s) : null,
    ].flat());
    pintarContexto();
    pintarBotonAg();
    pintarAyuda();
    pintarBarra();
  }

  // --- subagentes activos y su mapa, como el «Agent map» de Claude Code ----------
  // En la lista, el número sale de la sesión (lo escribe el núcleo); en la conversación abierta,
  // de lo que llega en directo, que va por delante.
  function textoActivos(n) { return `${n} ${n === 1 ? "subagente trabajando" : "subagentes trabajando"}`; }
  const vivosDe = (t) => [...t.herramientas.values()].filter((x) => x.agente && EN_MARCHA.has(x.agente.status)).length;
  function activosEnVivo() {
    let n = 0;
    for (const t of S.chat.turnos.values()) n += vivosDe(t);
    return n;
  }
  // El directo va por delante, pero solo si está conectado y trae el run entero: si se cayó o
  // la repetición venía recortada, vale lo que guardó el núcleo.
  function subagentesActivos(s) {
    const f = S.chat.fuente;
    const directo = s.id === S.chat.sesion && S.chat.fuenteDe === s.id && f && f.readyState === 1 && !S.chat.recortado;
    if (directo && S.chat.turnos.size) return activosEnVivo();
    return Math.max(0, +s.data.subagentes || 0);
  }
  // La última respuesta con subagentes o tareas en segundo plano: la que enseña el mapa.
  function turnoDelMapa() {
    const ts = [...S.chat.turnos.values()];
    for (let i = ts.length - 1; i >= 0; i--) {
      const t = ts[i];
      if (t.fondos.size || [...t.herramientas.values()].some((x) => x.agente)) return t;
    }
    return null;
  }

  const botonAg = h("button", { class: "c-ico c-ag-btn", type: "button", hidden: true, "aria-haspopup": "dialog", onclick: () => abrirMapa() });
  const mapaEl = h("dialog", { class: "c-mapa", "aria-labelledby": "c-mapa-t" });
  mapaEl.addEventListener("click", (ev) => { if (ev.target === mapaEl) mapaEl.close(); }); // tocar fuera cierra
  mapaEl.addEventListener("close", () => { if (carrilesMapa) carrilesMapa.parar(); });
  let ultimoActivos = -1;

  // Un repintado por fotograma: al cargar un hilo o con muchos avisos de progreso seguidos,
  // el botón, la lista y el mapa se rehacen una sola vez (y ya con el turno en S.chat.turnos).
  let refrescoAg = 0;
  function refrescarSubagentes() {
    if (refrescoAg) return;
    refrescoAg = requestAnimationFrame(() => {
      refrescoAg = 0;
      if (!nodoC.isConnected) return;
      pintarBotonAg();
      const s = sesion(S.chat.sesion);
      const n = s ? subagentesActivos(s) : 0;
      if (n !== ultimoActivos) { ultimoActivos = n; pintarListaSesiones(); }
      if (mapaEl.open) pintarMapa();
    });
  }

  function pintarBotonAg() {
    const s = sesion(S.chat.sesion);
    const n = s ? subagentesActivos(s) : 0;
    botonAg.hidden = !turnoDelMapa() && !n;
    const titulo = n ? `${textoActivos(n)}: ver el mapa` : "Ver el mapa de subagentes";
    botonAg.title = titulo; botonAg.setAttribute("aria-label", titulo);
    botonAg.classList.toggle("on", !!n);
    poner(botonAg, iconoVoz("agentes"), n ? h("span", { class: "c-ag-cuenta" }, h("span", { class: "c-ag-punto", "aria-hidden": "true" }), String(n)) : null);
  }

  function abrirMapa() {
    if (!mapaEl.isConnected) nodoC.append(mapaEl);
    if (!mapaEl.open) mapaEl.showModal();
    pintarMapa(); // ya abierto: las líneas se miden en pantalla
  }

  const CLASE_TAREA = { local_bash: "Bash", monitor: "Monitor", local_workflow: "Workflow", remote_agent: "Remoto" };
  const estadoFin = (st) => (EN_MARCHA.has(st) ? null : (ESTADO_AGENTE[st] || "").toLowerCase() || null);

  // Lo que comparten la tarjeta del hilo y el panel: los textos y cómo se lee cada subagente.
  const TEXTO_CARRILES = {
    claude: "Reparte y decide", agente: "Subagente", 
    agentes: (n) => `${n} ${n === 1 ? "subagente" : "subagentes"}`,
    // «2 trabajando · 1 falló · 2 terminados»
    cuenta: ({ agentes, vivos, fallos, parados, dudas }) => {
      const hechos = agentes - vivos - fallos - parados - dudas;
      return [vivos ? /*tr*/`${vivos} trabajando` : "", fallos ? `${fallos} ${fallos === 1 ? /*tr*/"falló" : /*tr*/"fallaron"}` : "",
        parados ? `${parados} ${parados === 1 ? /*tr*/"parado" : /*tr*/"parados"}` : "",
        hechos ? `${hechos} ${hechos === 1 ? /*tr*/"terminado" : /*tr*/"terminados"}` : "",
        dudas ? /*tr*/`${dudas} sin confirmar` : ""].filter(Boolean).map((x) => x.replace(/ /g, "\u00a0")).join(" · "); // «3 terminados» no se parte
    },
    aparte: (n) => `${n} ${n === 1 ? "tarea" : "tareas"} en segundo plano`,
  };
  const estadoCarril = (a) => (EN_MARCHA.has(a.status) ? /*tr*/"trabajando" : estadoFin(a.status) || "");
  const detalleCarril = (a) => [a.model ? nombreModelo(a.model) : null, a.tokens != null ? `${fmtTok(a.tokens)} tokens` : null].filter(Boolean).join(" · ");
  const desdeTurno = (t) => (t && t.m.createdAt ? Date.parse(t.m.createdAt) / 1000 : null);
  const agentesDe = (t) => (t ? [...t.herramientas.entries()].filter(([, x]) => x.agente).map(([id, x]) => ({ id, padre: x.padre, agente: x.agente })) : []);

  // El panel: los carriles de la última respuesta con subagentes, con su modelo y tokens, y las tareas en segundo plano.
  const subMapa = h("p", { class: "c-mapa-sub" });
  let carrilesMapa = null;
  function pintarMapa() {
    if (!carrilesMapa) {
      carrilesMapa = new window.SBCarriles.Carriles({
        texto: TEXTO_CARRILES, estado: estadoCarril, detalle: detalleCarril, alAbrir: irAlAgente,
        datos: () => {
          const t = turnoDelMapa();
          const fondos = t ? [...t.fondos.values()].map((f) => ({ id: `fondo:${f.id}`, aparte: true, agente: { ...f, type: f.description || "Tarea", description: CLASE_TAREA[f.kind] || f.kind || "" } })) : [];
          return { lista: [...agentesDe(t), ...fondos], desde: desdeTurno(t) };
        },
      });
      poner(mapaEl,
        h("div", { class: "c-mapa-cab" },
          h("h3", { id: "c-mapa-t" }, "Subagentes"),
          h("button", { class: "c-ico", type: "button", "aria-label": "Cerrar", title: "Cerrar", onclick: () => mapaEl.close() }, iconoVoz("cerrar"))),
        subMapa, carrilesMapa.el);
    }
    const t = turnoDelMapa(), agentes = agentesDe(t);
    carrilesMapa.pintar();
    const tokens = agentes.reduce((n, x) => n + (+x.agente.tokens || 0), 0);
    subMapa.textContent = [agentes.length ? TEXTO_CARRILES.agentes(agentes.length) : "Sin subagentes",
      agentes.length ? TEXTO_CARRILES.cuenta(carrilesMapa.c) : null,
      tokens ? `${fmtTok(tokens)} tokens` : null,
      t && t.m.createdAt ? `respuesta de las ${horaDe(t.m.createdAt)}` : null].filter(Boolean).join(" · ");
  }

  // Del mapa a la tarjeta del subagente en el hilo: abre lo que la tape y la marca un momento.
  function irAlAgente(id) {
    mapaEl.close();
    const fila = [...turnosC.querySelectorAll(".agente[data-id]")].find((el) => el.dataset.id === id);
    if (!fila) return;
    for (const t of S.chat.turnos.values()) if (t.carriles && t.carriles.filas.has(id)) { t.carriles.desplegar(true); t.carriles.abrir(id); }
    for (let el = fila.parentElement; el && el !== turnosC; el = el.parentElement) {
      if (el.tagName === "DETAILS") el.open = true; // un subagente anidado va en los «Pasos» de su padre
    }
    const quieto = matchMedia("(prefers-reduced-motion: reduce)").matches;
    fila.scrollIntoView({ block: "center", behavior: quieto ? "auto" : "smooth" });
    fila.classList.remove("resaltado"); void fila.offsetWidth; fila.classList.add("resaltado");
    setTimeout(() => fila.classList.remove("resaltado"), 1600);
  }

  // --- contexto de la conversación y /compact, como en Claude Code --------------
  const ctxCaja = h("span", { class: "c-ctx-caja" });
  // Claude Code compacta solo antes del 90 % (guarda margen para la respuesta): se avisa antes.
  const CTX_ALTO = 60, CTX_LLENO = 80;
  const pctContexto = (c) => (c && c.ventana ? Math.min(100, Math.round((100 * (+c.tokens || 0)) / c.ventana)) : null);

  function pintarContexto() {
    const s = sesion(S.chat.sesion);
    const c = s && s.data.contexto;
    const boton = cabHilo.querySelector(".c-compactar");
    if (boton) boton.disabled = !(s && s.data.started);
    if (!c || !c.tokens) { ctxCaja.replaceChildren(); ctxCaja.hidden = true; return; }
    const pct = pctContexto(c);
    const nivel = pct == null ? "" : pct >= CTX_LLENO ? " lleno" : pct >= CTX_ALTO ? " alto" : "";
    const partes = [`${fmtMiles(c.tokens)} tokens de contexto${c.ventana ? ` de ${fmtMiles(c.ventana)}` : ""}`];
    if (c.compactado) partes.push(`compactada ${hace(c.compactado.at)}: de ${fmtMiles(c.compactado.antes)} a ${fmtMiles(c.compactado.despues)}`);
    ctxCaja.hidden = false;
    // En el móvil no hay «title» al pasar el ratón: al tocarlo, el detalle sale en el aviso.
    poner(ctxCaja, h("span", { class: `c-ctx${nivel}`, title: partes.join(" · "), onclick: () => { aviso(`Contexto: ${partes.join(" · ")}`); setTimeout(() => aviso(""), 5000); }, role: "meter", "aria-label": "Contexto usado", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": pct == null ? null : String(pct) },
      h("span", { class: "c-ctx-barra", "aria-hidden": "true" }, h("span", { style: `width:${pct || 0}%` })),
      pct == null ? fmtTok(c.tokens) : `${pct} %`));
  }
  function ctxLista(c) {
    const pct = pctContexto(c);
    if (pct == null) return null;
    return h("span", { class: `c-ses-ctx${pct >= CTX_LLENO ? " lleno" : pct >= CTX_ALTO ? " alto" : ""}`, title: "Contexto usado" }, /*tr*/` · ${pct} % contexto`);
  }
  const fmtMiles = (n) => (+n || 0).toLocaleString("es-ES");

  async function compactarSesion(id, boton) {
    if (!id || S.chat.sesion !== id) return;
    boton.disabled = true;
    try {
      const r = await api(`/api/sesiones/${encodeURIComponent(id)}/compactar`, { metodo: "POST" });
      if (r.run && !S.chat.turnos.has(r.run.id)) anadirTurno({ run: r.run.id, status: r.run.data.status, texto: "/compact", steps: [], prompt: "/compact", createdAt: r.run.data.createdAt });
      escuchar(id);
      abajo(true);
    } catch (e) { aviso(e.message || "No se pudo compactar."); setTimeout(() => aviso(""), 5000); }
    finally { boton.disabled = false; pintarContexto(); }
  }

  function pintarComponerSesion() {
    const id = S.chat.sesion;
    const { form, btn } = componer(id, async (texto, adjuntos) => {
      // Si era el borrador de llevar.js, deja de serlo antes de enviar: salir y volver no lo trae otra vez.
      const deshacer = window.SBLLEVAR ? window.SBLLEVAR.enviando(id, (sesion(id) || {}).data) : null;
      if (deshacer) delete S.chat.borradores[id];
      let r;
      try { r = await enviarSeguro({ ruta: `/api/sesiones/${encodeURIComponent(id)}/mensajes`, cuerpo: { texto, adjuntos: adjuntos.map((a) => a.id) }, texto, sesion: id }); }
      catch (e) { if (deshacer) { deshacer(); S.chat.borradores[id] = texto; } throw e; }
      const nota = deshacer && zonaComponer.dataset.clave === id && zonaComponer.querySelector(".lv-borrador");
      if (nota) nota.remove();
      if (!r) return; // guardado en el móvil: se envía al volver la conexión (y entonces `tras` refresca el hilo)
      // El mensaje es de `id`, no de la conversación que se vea al acabar el envío (enviar espera a que
      // acabe el dictado y en ese rato se puede abrir otra): ahí ni se pinta el turno ni se cambia el directo.
      // Al volver a `id`, el hilo lo trae el núcleo.
      if (S.chat.sesion !== id) return;
      if (r.run && !S.chat.turnos.has(r.run.id)) anadirTurno({ run: r.run.id, status: r.run.data.status, texto, steps: [], error: r.run.data.error, prompt: r.run.data.prompt, createdAt: r.run.data.createdAt, adjuntos, inyectado: !!r.run.data.inyectado });
      escuchar(id);
      abajo(true);
    }, window.SBLLEVAR ? window.SBLLEVAR.nota(id, (sesion(id) || {}).data || {}, nombreScope) : null, TACTIL ? "" : "Esc para parar", () => ({ sesion: id }));
    // Parar: como Esc en Claude Code, corta lo que está haciendo y descarta la cola.
    const parar = h("button", { class: "c-redondo c-parar", type: "button", hidden: true, title: "Parar (Esc)", "aria-label": "Parar", onclick: () => pararSesion(id) },
      h("span", { class: "c-cuadro", "aria-hidden": "true" }));
    const viejo = form.querySelector(".c-parar"); // el cuadro puede ser el de antes
    if (viejo) viejo.remove();
    form.insertBefore(parar, btn);
    S.chat.parar = parar;
    refrescarParar();
    pintarBarra();
  }

  // Hay algo que parar si algún turno del hilo está en cola o trabajando.
  function refrescarParar() {
    const b = S.chat.parar;
    if (!b || !b.isConnected) return;
    b.hidden = ![...S.chat.turnos.values()].some((t) => !t.acabado);
  }

  async function pararSesion(id) {
    const b = S.chat.parar;
    // Solo el botón de la sesión que se ve: al cambiar de sesión, el composer aún puede ser el anterior.
    if (!b || !b.isConnected || b.hidden || b.disabled || S.chat.sesion !== id || zonaComponer.dataset.clave !== id) return;
    b.disabled = true;
    try { await api(`/api/sesiones/${encodeURIComponent(id)}/parar`, { metodo: "POST" }); }
    catch (e) { aviso(e.message || "No se pudo parar."); setTimeout(() => aviso(""), 5000); }
    finally { b.disabled = false; }
  }

  // Esc para parar, salvo con una ficha del tablero o el menú del modelo abiertos (ahí Esc los cierra).
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || ev.isComposing || ev.defaultPrevented || !nodoC.isConnected) return;
    const menu = nodoC.querySelector(".c-opciones[open]");
    if (menu) { menu.open = false; return; }
    if (!S.chat.sesion) return;
    const ficha = document.getElementById("sheet-host");
    if (ficha && ficha.childElementCount) return;
    if (document.querySelector("dialog[open]")) return; // ahí Esc cierra el diálogo (el mapa)
    pararSesion(S.chat.sesion);
  });

  // El historial llega por páginas: al abrir, los últimos HILO_PAGINA turnos; al subir, los HILO_MAS
  // anteriores a lo que ya se ve, que se ponen encima sin rehacer el resto (cada turno trae sus pasos:
  // una conversación larga entera pesa megas). Rehacer el mismo hilo pide justo lo que ya se veía.
  const HILO_PAGINA = 6, HILO_MAS = 10;
  const rutaHilo = (id, q) => `/api/sesiones/${encodeURIComponent(id)}/mensajes?${new URLSearchParams(q)}`;
  const primerTurno = () => S.chat.turnos.keys().next().value;
  // Antes de llegar arriba del todo ya se piden los anteriores. El botón se queda para el teclado y los fallos.
  const vigiaHilo = "IntersectionObserver" in window
    ? new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting && e.target.isConnected) cargarAnteriores(); }, { root: turnosC, rootMargin: "800px 0px 0px" })
    : null;
  function ponerAnteriores(n) {
    const viejo = turnosC.querySelector(":scope > .c-anteriores");
    if (viejo) { if (vigiaHilo) vigiaHilo.unobserve(viejo); viejo.remove(); }
    if (!n) return;
    const b = h("button", { class: "c-mas c-anteriores", type: "button", onclick: () => cargarAnteriores() }, `Ver anteriores (${n} ${n === 1 ? "mensaje" : "mensajes"} más)`);
    turnosC.prepend(b);
    if (vigiaHilo) vigiaHilo.observe(b); // observar uno nuevo avisa otra vez si sigue a la vista
  }
  let pidiendoAnteriores = null; // la conversación de la petición en marcha
  async function cargarAnteriores() {
    const id = S.chat.sesion, primero = primerTurno();
    if (!id || !primero || pidiendoAnteriores === id) return;
    pidiendoAnteriores = id;
    const sigue = () => S.chat.sesion === id && primerTurno() === primero;
    const boton = turnosC.querySelector(":scope > .c-anteriores");
    const rotulo = boton && boton.textContent;
    if (boton) boton.textContent = "Cargando anteriores…";
    try {
      const pagina = await api(rutaHilo(id, { limite: HILO_MAS, antes: primero }));
      if (!sigue()) return;
      // Con otra vista delante no hay alturas que conservar: se deja y, al volver, el vigía la pide otra vez.
      if (turnosC.isConnected) anteponerTurnos(pagina);
      else if (boton) boton.textContent = rotulo;
    } catch (_) {
      const b = sigue() && turnosC.querySelector(":scope > .c-anteriores");
      if (b) { if (vigiaHilo) vigiaHilo.unobserve(b); b.textContent = "No se pudieron cargar los anteriores. Reintentar"; }
    } finally { if (pidiendoAnteriores === id) pidiendoAnteriores = null; }
  }
  function anteponerTurnos(pagina) {
    const sitio = sitioDelHilo();
    for (const m of pagina.mensajes) for (const t of [m.respondeA, ...(m.tambienRespondeA || [])]) if (t) S.chat.respuestas.set(t, { texto: m.texto, respuestas: m.respuestas });
    const tarjetas = new Set(S.chat.tarjetas.keys());
    const nuevos = pagina.mensajes.map((m) => [m.run, new Turno(m)]);
    const todos = [...nuevos, ...S.chat.turnos];
    // Caducan las que tengan detrás un mensaje que las cerró; las demás siguen vivas.
    for (const [k, c] of S.chat.tarjetas) {
      if (tarjetas.has(k)) continue;
      const suyo = todos.findIndex(([, t]) => t.el.contains(c.el));
      if (todos.slice(suyo + 1).some(([, t]) => cierraPreguntas(t.m))) c.caducar();
    }
    S.chat.turnos.clear();
    for (const [k, t] of todos) S.chat.turnos.set(k, t); // en orden: el primero es el cursor de la página siguiente
    const trozo = document.createDocumentFragment();
    for (const [, t] of nuevos) trozo.append(t.el);
    turnosC.prepend(trozo);
    if (miraHilo) for (const [, t] of nuevos) miraHilo.observe(t.el);
    ponerAnteriores(pagina.anteriores);
    volverAlSitio(sitio); // sigue mirando lo mismo
    pintarLimites();
    refrescarParar();
    refrescarSubagentes();
    refrescarBajar();
  }
  async function cargarHilo(id) {
    const recarga = S.chat.hiloDe === id && S.chat.turnos.size > 0; // el mismo hilo, otra vez: quien lee más arriba se queda donde está
    S.chat.hiloDe = id;
    const pide = recarga ? { desde: primerTurno() } : { limite: HILO_PAGINA };
    const espera = turnosC.childElementCount ? null : h("div", { class: "loading tarde" }, "Cargando…");
    if (espera) turnosC.append(espera);
    let pagina;
    try { [pagina] = await Promise.all([api(rutaHilo(id, pide)), sesion(id) ? null : cargarSesiones()]); }
    finally { if (espera) espera.remove(); }
    const hist = pagina.mensajes;
    if (S.chat.sesion !== id) return;
    // Mientras se recargaba llegaron los anteriores: esta respuesta ya se queda corta y los borraría.
    if (recarga && S.chat.turnos.size && primerTurno() !== pide.desde) return cargarHilo(id);
    const sitio = recarga && !enElFondo() ? sitioDelHilo() : null;
    pintarListaSesiones();
    cabeceraSesion();
    S.chat.turnos.clear();
    S.chat.tarjetas.clear();
    S.chat.respuestas.clear();
    // Antes de pintar: una pregunta del turno 3 se contestó en el 4, y sale respondida.
    for (const m of hist) if (m.respondeA) S.chat.respuestas.set(m.respondeA, { texto: m.texto, respuestas: m.respuestas });
    for (const m of hist) for (const t of m.tambienRespondeA || []) S.chat.respuestas.set(t, { texto: m.texto, respuestas: m.respuestas }); // un grupo cierra varias
    turnosC.replaceChildren();
    if (!hist.length) turnosC.append(h("div", { class: "empty" }, "Sin mensajes todavía."));
    for (const m of hist) anadirTurno(m);
    ponerAnteriores(pagina.anteriores);
    if (!zonaComponer.querySelector("textarea") || zonaComponer.dataset.clave !== id) pintarComponerSesion();
    else refrescarParar();
    escuchar(id);
    if (sitio) volverAlSitio(sitio);
    else {
      if (!recarga) S.chat.alFondo = true; // una conversación recién abierta empieza por el final, aunque cargue con otra vista delante
      abajo(true);
    }
    refrescarBajar();
  }
  // El primer turno que se ve y a qué altura: rehacer el hilo no mueve lo que se está leyendo.
  function sitioDelHilo() {
    const arriba = turnosC.getBoundingClientRect().top;
    for (const [run, t] of S.chat.turnos) {
      const r = t.el.getBoundingClientRect();
      if (r.bottom > arriba) return { run, y: r.top - arriba, top: turnosC.scrollTop };
    }
    return { run: null, y: 0, top: turnosC.scrollTop };
  }
  function volverAlSitio({ run, y, top }) {
    const t = S.chat.turnos.get(run);
    if (t) turnosC.scrollTop += t.el.getBoundingClientRect().top - turnosC.getBoundingClientRect().top - y;
    else turnosC.scrollTop = top;
  }

  // El modelo que va a contestar a lo que se escriba.
  function modeloDeCaja() {
    const sid = S.chat.sesion, n = S.chat.nueva;
    return sid ? modeloEfectivo((sesion(sid) || {}).data || {})
      : (n && (n.model || deNivel(n))) || (S.codexPorDefecto ? "codex/default" : modeloDeEmpresa(n && n.scope));
  }
  // La caja nombra a quien va a contestar; fuera de Claude y Codex, a nadie.
  function ayudaDeCaja() {
    const modelo = modeloDeCaja();
    const motor = motorDe(modelo), voz = vozPosible();
    if (motor === "codex") return voz ? "Escribe o dicta a Codex" : "Escribe a Codex";
    if (motor) return voz ? "Escribe o dicta tu mensaje" : "Escribe tu mensaje";
    return voz ? "Escribe o dicta a Claude" : "Escribe a Claude";
  }
  function pintarAyuda() {
    const ta = zonaComponer.querySelector("textarea[aria-label]");
    if (ta) ta.setAttribute("placeholder", ayudaDeCaja());
  }

  // El composer: un borrador por conversación, que sobrevive a cambiar de vista o de sesión.
  // Adjuntos como en Claude Code: +, pegar (Ctrl + V) o arrastrar. Cada archivo se sube
  // al PC al elegirlo y el mensaje solo lleva sus ids; Claude los recibe con su ruta.
  // Forma de ChatGPT: una píldora con + a la izquierda y opciones, micro y enviar a la
  // derecha. Con más de una línea, el texto ocupa todo el ancho y crece hacia arriba (en el
  // móvil, siempre): los botones bajan a su fila y no le roban sitio.
  // `skills`: de dónde son las del menú «/» ({sesion} o {scope}); sin él, no hay menú.
  // Con un dictado aún esperando al PC, el cuadro de esa conversación es el mismo al volver: su texto se escribirá ahí.
  const compositores = new Map(); // clave -> el último cuadro que se montó
  const enVuelo = new Map(); // clave -> envíos sin respuesta (el cuadro puede haberse vuelto a montar entre tanto)
  // ¿Hay uno de `clave` en marcha? Con `scope` o `texto`, solo si va al mismo proyecto o dice lo mismo.
  const saliendo = (clave, scope, texto) => (enVuelo.get(clave) || []).some((e) => (scope === undefined && texto === undefined) || e.scope === scope || (!!texto && e.texto === texto));
  // Apunta un envío y devuelve cómo darlo por acabado.
  function apuntarEnvio(clave, scope, texto) {
    const envio = { scope, texto };
    enVuelo.set(clave, [...(enVuelo.get(clave) || []), envio]);
    return () => {
      enVuelo.set(clave, enVuelo.get(clave).filter((e) => e !== envio));
      pintarPend(); // avisa (`sb-cola`) a quien espera a que acabe
    };
  }
  function componer(clave, alEnviar, encima, ayuda, skills) {
    zonaComponer.dataset.clave = clave;
    const pie = h("div", { class: "c-ayuda" }, [TACTIL ? "" : "Enter para enviar · Mayús + Enter, nueva línea", ayuda, TACTIL ? "" : "pega o arrastra archivos e imágenes"].filter(Boolean).join(" · "));
    const previo = compositores.get(clave);
    if (previo && previo.voz.vivo()) {
      // Lo que depende de la conversación que se ve ahora se pone al día: a quién se envía, el modelo y las skills.
      previo.alEnviar = alEnviar;
      previo.skills = skills;
      previo.form.querySelector(".c-opciones").replaceWith(opcionesChat());
      Object.assign(hiloC, previo.arrastre);
      poner(zonaComponer, encima, previo.form, pie);
      pintarAyuda();
      requestAnimationFrame(previo.crecer);
      return { form: previo.form, btn: previo.btn };
    }
    const adj = S.chat.adjuntos[clave] || (S.chat.adjuntos[clave] = []);
    // El borrador que deja el núcleo (llevar.js): se copia una vez y desde ahí es como cualquier otro.
    const data = (sesion(clave) || {}).data;
    const dejado = window.SBLLEVAR && S.chat.borradores[clave] === undefined ? window.SBLLEVAR.texto(clave, data) : null;
    if (dejado !== null) S.chat.borradores[clave] = dejado;
    const ta = h("textarea", { "data-borrador": "", placeholder: ayudaDeCaja(), "aria-label": "Mensaje", rows: "1" });
    ta.value = S.chat.borradores[clave] || "";
    const btn = h("button", { class: "c-redondo c-enviar", type: "submit", "aria-label": "Enviar", title: TACTIL ? "Enviar" : "Enviar (Enter)" }, iconoVoz("enviar"));
    const chips = h("div", { class: "c-adj" });
    // Una subida acaba después de repintar el composer: repinta el último de esta conversación.
    const pintarAdj = () => { const f = pintoresAdj[clave]; if (f) f(); };
    const ctl = controlAdjuntos({ adj, pintar: pintarAdj });
    const { entrada, anadir } = ctl;
    const clip = h("button", { class: "c-redondo c-mas", type: "button", title: "Adjuntar archivos o imágenes", "aria-label": "Adjuntar archivos o imágenes", onclick: () => (menu ? alternarMenu() : entrada.click()) }, iconoVoz("mas"));
    // En Android, un solo <input> no puede abrir la galería y también admitir cualquier archivo: se elige antes.
    const galeria = ANDROID ? h("input", { type: "file", multiple: true, hidden: true, "aria-hidden": "true", tabindex: "-1", accept: ACCEPT_IMAGEN }) : null;
    if (galeria) galeria.addEventListener("change", () => { anadir([...galeria.files]); galeria.value = ""; });
    const opcion = (texto, destino) => h("button", { type: "button", onclick: () => { alternarMenu(false); destino.click(); } }, texto);
    const menu = galeria ? h("div", { class: "c-mas-menu", hidden: true }, opcion("Galería", galeria), opcion("Archivo", entrada)) : null;
    const fuera = (ev) => { if (!menu.contains(ev.target) && !clip.contains(ev.target)) alternarMenu(false); };
    function alternarMenu(si = menu.hidden) {
      menu.hidden = !si;
      clip.setAttribute("aria-expanded", String(si));
      document[si ? "addEventListener" : "removeEventListener"]("pointerdown", fuera);
    }
    pintoresAdj[clave] = () => {
      if (zonaComponer.dataset.clave !== clave) return;
      poner(chips, ctl.chips());
      chips.hidden = !adj.length;
      crecer();
    };
    ta.addEventListener("paste", (ev) => {
      const fs = [...((ev.clipboardData && ev.clipboardData.files) || [])];
      if (fs.length) { ev.preventDefault(); anadir(fs); }
    });
    // Se suelta en cualquier punto de la conversación, no solo en el cuadro: fuera de él el navegador abriría el archivo.
    const traeArchivos = (ev) => !!ev.dataTransfer && [...ev.dataTransfer.types].includes("Files") && !!zonaComponer.querySelector("textarea");
    hiloC.ondragover = (ev) => { if (traeArchivos(ev)) { ev.preventDefault(); hiloC.classList.add("soltar"); } };
    hiloC.ondragleave = (ev) => { if (!hiloC.contains(ev.relatedTarget)) hiloC.classList.remove("soltar"); };
    hiloC.ondrop = (ev) => {
      hiloC.classList.remove("soltar");
      if (!traeArchivos(ev) || !ev.dataTransfer.files.length) return;
      ev.preventDefault();
      anadir([...ev.dataTransfer.files]);
    };
    const voz = dictado(ta, clave, { suelto: true });
    voz.caja.classList.add("en-pildora"); // el micro va en la fila de botones, no encima del texto
    let cerrandoVoz = false;
    // Un mensaje que no ha escrito la persona («propuesta») y no cabe en el cuadro no se envía sin haber bajado hasta el
    // final: lo que haya tras un hueco en blanco se tiene que haber visto.
    let leido = clave !== "propuesta";
    const mirarFin = () => { if (ta.clientHeight && ta.scrollTop + ta.clientHeight >= ta.scrollHeight - 4) leido = true; return leido; };
    ta.addEventListener("scroll", mirarFin, { passive: true });
    const form = h("form", { class: "c-form", onsubmit: async (ev) => {
      ev.preventDefault();
      // Enter dos veces (o la tecla que se repite) mientras se envía o acaba el dictado: un solo
      // envío. `requestSubmit` lanza el submit aunque el botón esté desactivado.
      if (cerrandoVoz || btn.disabled) return;
      // A quién va se decide al pulsar Enviar: lo que se toque mientras acaba el dictado o sale el envío no lo cambia.
      const alEnviar = este.alEnviar, fijado = alEnviar.fijar && alEnviar.fijar();
      const scope = fijado ? fijado.scope : undefined;
      // Salir del chat y volver monta otro cuadro con el botón libre: manda lo que aún está en marcha.
      const repetido = () => saliendo(clave, scope, ta.value.trim());
      const avisarRepetido = () => { aviso("Lo anterior aún se está enviando."); setTimeout(() => aviso(""), 4000); };
      if (repetido()) { avisarRepetido(); return; }
      if (!leido && !mirarFin()) { aviso("El mensaje sigue más abajo: léelo hasta el final antes de enviarlo."); setTimeout(() => aviso(""), 6000); return; }
      if (voz.activo()) { // enviar dictando: para, fija lo que falte y envía
        cerrandoVoz = true; btn.disabled = true;
        let completo = true;
        try { completo = await voz.acabar(); } finally { cerrandoVoz = false; btn.disabled = false; }
        if (!completo) { aviso("Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces.", true); setTimeout(() => aviso(""), 6000); return; } // No se envía a medias
      }
      const texto = ta.value.trim();
      if (adj.some((a) => !a.id && !a.error)) { aviso("Espera a que acaben de subirse los archivos."); setTimeout(() => aviso(""), 4000); return; }
      const listos = adj.filter((a) => a.id);
      const fallidos = adj.filter((a) => a.error);
      if (!texto && !listos.length) return;
      pulso(form, btn);
      btn.disabled = true;
      const fin = apuntarEnvio(clave, scope, texto);
      try {
        await alEnviar(texto, listos.map((a) => ({ id: a.id, nombre: a.nombre, tipo: a.tipo, tamano: a.tamano })), fijado);
        // Si mientras tanto se montó otro cuadro, se vacía también el suyo, salvo que ya diga otra cosa.
        const ahora = compositores.get(clave);
        if (ahora === este || (S.chat.borradores[clave] || "").trim() === texto) {
          delete S.chat.borradores[clave]; ta.value = ""; crecer();
          if (ahora && ahora !== este) { ahora.ta.value = ""; ahora.crecer(); }
        }
        // Lo enviado y lo que ya había fallado: lo añadido mientras se enviaba se queda para el siguiente mensaje.
        const fuera = adj.filter((x) => listos.includes(x) || fallidos.includes(x));
        for (const a of fuera) adj.splice(adj.indexOf(a), 1);
        liberarPrevias(fallidos);
        pintarAdj();
      }
      catch (e) { aviso(e.message || "No se pudo enviar."); setTimeout(() => aviso(""), 5000); }
      finally { btn.disabled = false; fin(); }
    } }, chips, clip, entrada, galeria, menu, voz.caja, btn);
    // El cuadro crece con el texto hasta su max-height (CSS) y, una vez en varias líneas, se queda
    // así hasta vaciarlo, como ChatGPT: si volviera a una línea al ganar ancho, parpadearía.
    function crecer() {
      if (ta.hidden || !ta.isConnected) return; // fuera de la página: no mide
      if (!ta.value && !adj.length) form.classList.remove("multi");
      ta.style.height = "auto";
      const linea = parseFloat(getComputedStyle(ta).lineHeight) || 20;
      if (ta.scrollHeight > linea * 1.6 + 8 || adj.length) form.classList.add("multi");
      ta.style.height = `${ta.scrollHeight + 2}px`;
      const vacio = !ta.value.trim() && !adj.some((a) => a.id);
      form.classList.toggle("vacio", vacio);
      btn.setAttribute("aria-disabled", String(vacio)); // enviar vacío no hace nada: inactivo de verdad
    }
    // Lo dictado en un cuadro ya retirado no pisa el borrador del nuevo: sale en la tira, para añadirlo o copiarlo.
    ta.addEventListener("sb-dictado-fin", (ev) => {
      if (!este.retirado || !ev.detail) return;
      resultadosVoz.push({ id: idUnico(), texto: ev.detail });
      pintarPend();
    });
    ta.addEventListener("input", () => {
      if (este.retirado) return;
      S.chat.borradores[clave] = ta.value; crecer();
      if (window.SBLLEVAR) window.SBLLEVAR.escrito(clave, (sesion(clave) || {}).data, ta.value);
    });
    if (skills && window.SBSK) window.SBSK.montar({ ta, form, donde: () => este.skills() }); // antes que el Enter de abajo: con el menú abierto, elige
    // Enter envía y Mayús + Enter cambia de línea. En el móvil Enter es salto de línea
    // (no hay Mayús + Enter) y se envía con el botón. Ctrl + Enter sigue enviando.
    ta.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" || ev.isComposing || ev.keyCode === 229) return; // 229: un IME escribiendo
      if (ev.shiftKey || ev.altKey || (TACTIL && !ev.ctrlKey && !ev.metaKey)) return;
      ev.preventDefault();
      if (ev.repeat) return; // la tecla mantenida no reenvía
      form.requestSubmit();
    });
    btn.before(opcionesChat());
    const { ondragover, ondragleave, ondrop } = hiloC;
    const este = { voz, form, ta, btn, crecer, alEnviar, skills, retirado: false, arrastre: { ondragover, ondragleave, ondrop } };
    compositores.set(clave, este);
    poner(zonaComponer, encima, form, pie);
    pintarAdj();
    requestAnimationFrame(() => { // con el borrador ya en el documento, que es cuando mide
      crecer();
      if (leido || ta.scrollHeight <= ta.clientHeight + 4) return;
      ta.setSelectionRange(0, 0); ta.scrollTop = 0; // se empieza a leer por el principio
    });
    return { form, btn };
  }

  // Estilo: enviar es la acción principal del chat. Sale una onda del pie del
  // botón y corre por el suelo del cuadro; con menos movimiento, el suelo solo se marca.
  function pulso(form, btn) {
    if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) {
      form.classList.add("suelo-marcado");
      setTimeout(() => form.classList.remove("suelo-marcado"), 400);
      return;
    }
    const z = zonaComponer.getBoundingClientRect(), b = btn.getBoundingClientRect(), f = form.getBoundingClientRect();
    const onda = h("span", { class: "c-onda" });
    onda.style.left = `${b.left + b.width / 2 - z.left}px`;
    onda.style.top = `${f.bottom - z.top}px`;
    const capa = h("span", { class: "c-ondas", "aria-hidden": "true" }, onda);
    zonaComponer.append(capa);
    onda.addEventListener("animationend", () => capa.remove());
  }

  // El control de adjuntos, el mismo en el chat y en «Otra…» de las tarjetas: sube cada
  // archivo al PC al elegirlo (+, pegar o arrastrar) y deja en `adj` {id, nombre, tipo, tamano, error}.
  // `pintar` repinta los chips (también cuando acaba una subida). `soloImagenes`: galería o cámara
  // del móvil (`ACCEPT_IMAGEN`) y nada más. Lo que devuelve: `entrada` (el <input>, que abre
  // `abrir()`), `anadir(ficheros)`, `chips()` (los nodos), `esperando()` y `listos()`.
  function controlAdjuntos({ adj, pintar, soloImagenes }) {
    const entrada = h("input", { type: "file", multiple: true, hidden: true, "aria-hidden": "true", tabindex: "-1", ...(soloImagenes ? { accept: ACCEPT_IMAGEN } : {}) });
    const anadir = (ficheros) => {
      for (const f of ficheros) {
        if (soloImagenes && !esImagen({ tipo: f.type })) { aviso("Aquí solo se adjuntan imágenes (png, jpeg, gif o webp)."); setTimeout(() => aviso(""), 4000); continue; }
        if (adj.length >= ADJ_MAX) { aviso(`Como mucho ${ADJ_MAX} archivos por mensaje.`); setTimeout(() => aviso(""), 4000); break; }
        const a = { id: null, nombre: f.name || "imagen.png", tipo: f.type, tamano: f.size, error: null };
        // Vista previa local desde el primer instante: no hace falta esperar a que suba.
        if (esImagen(a) && window.URL && URL.createObjectURL) { try { a.previa = URL.createObjectURL(f); } catch (_) { /* sin vista previa */ } }
        adj.push(a);
        if (f.size > ADJ_TAMANO_MAX) a.error = `Supera ${fmtBytes(ADJ_TAMANO_MAX)}`;
        else {
          // La subida queda en `a.subida` mientras dura: si la hoja se cierra y se reabre a medias, el control nuevo
          // se engancha a ella y repinta el chip al acabar; el de antes pintaba nodos que ya no existen.
          const sube = subirAdjunto(f, a.nombre).then((m) => Object.assign(a, m), (e) => { a.error = e.message || "No se pudo subir"; });
          a.subida = sube;
          sube.finally(() => { a.subida = null; pintar(); });
        }
      }
      pintar();
    };
    entrada.addEventListener("change", () => { anadir([...entrada.files]); entrada.value = ""; });
    // El chip nuevo emerge una vez (`nuevo`); los repintados siguientes no lo animan otra vez.
    const quitar = (a) => { adj.splice(adj.indexOf(a), 1); liberarPrevias([a]); pintar(); };
    for (const a of adj) if (a.subida) a.subida.finally(pintar); // reabierto a media subida
    const chip = (a) => {
      const nuevo = !a.visto; a.visto = true;
      const miniatura = esImagen(a) && (a.previa || (a.id && urlAdjunto(a.id)));
      const cuerpo = [
        miniatura && !a.error ? h("img", { src: miniatura, alt: "" }) : a.error || soloImagenes ? h("span", { class: "c-adj-ico", "aria-hidden": "true" }, a.error ? "!" : "") : iconoAdjunto(a),
        h("span", { class: "c-adj-n" }, a.nombre),
        h("span", { class: "c-adj-m" }, a.error ? "no se subió" : a.id ? fmtBytes(a.tamano) : /*tr*/"subiendo…")];
      return h("span", { class: `c-adj-item${a.error ? " mal" : ""}${a.id ? "" : " subiendo"}${nuevo ? " nuevo" : ""}`, title: a.error || a.nombre },
        miniatura && !a.error ? h("button", { class: "c-adj-ver", type: "button", "aria-label": `Ver en grande: ${a.nombre}`, onclick: () => verImagenes(adj, a) }, cuerpo) : cuerpo,
        h("button", { class: "c-adj-x", type: "button", "aria-label": `Quitar ${a.nombre}`, onclick: () => quitar(a) }, "×"));
    };
    return {
      entrada, anadir, chips: () => adj.map(chip),
      abrir: () => entrada.click(),
      esperando: () => adj.some((a) => !a.id && !a.error),
      listos: () => adj.filter((a) => a.id),
    };
  }

  // Suelta las URLs blob de la vista previa local: al quitar un chip, al enviar y al descartar.
  // Un chip sin vista previa sigue enseñando la imagen del PC (`urlAdjunto`) si ya subió.
  function liberarPrevias(lista) {
    for (const a of lista || []) if (a && a.previa) { try { URL.revokeObjectURL(a.previa); } catch (_) { /* nada */ } a.previa = null; }
  }

  const pintoresAdj = {};
  const ADJ_MAX = 10;
  const ADJ_TAMANO_MAX = 20 * 1024 * 1024;
  // Lo que el núcleo sirve como imagen (sin SVG); el resto se descarga.
  const esImagen = (a) => /^image\/(png|jpeg|gif|webp)$/.test(String(a.tipo || ""));
  const urlAdjunto = (id) => `/api/adjuntos/${encodeURIComponent(id)}`;
  // El hueco de la miniatura en lo que no es imagen; un PDF se reconoce de un vistazo. Por el nombre
  // además del tipo: hay navegadores que lo suben como `application/octet-stream`.
  const esPdf = (a) => a.tipo === "application/pdf" || /\.pdf$/i.test(a.nombre || "");
  const iconoAdjunto = (a) => h("span", { class: `c-adj-ico${esPdf(a) ? " pdf" : ""}`, "aria-hidden": "true" }, esPdf(a) ? "PDF" : "📄");

  async function subirAdjunto(fichero, nombre) {
    let r;
    if (!await conCsrf()) throw new Error("Sin conexión con el PC");
    try {
      r = await fetch(`/api/adjuntos?nombre=${encodeURIComponent(nombre)}`, {
        method: "POST", credentials: "same-origin", body: fichero,
        headers: { "content-type": fichero.type || "application/octet-stream", "x-csrf": S.csrf || "" },
      });
    } catch (_) { throw new Error("Sin conexión con el PC"); }
    let body = null;
    try { body = await r.json(); } catch (_) { /* sin cuerpo */ }
    if (r.status === 401) mostrarLogin();
    if (r.status === 413) throw new Error(`Supera ${fmtBytes(ADJ_TAMANO_MAX)}`);
    if (r.status === 507) throw new Error("No queda espacio para adjuntos en el PC");
    if (!r.ok) throw new ErrorApi(r.status, body);
    return body;
  }

  function fmtBytes(n) {
    n = +n || 0;
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
    return `${(n / (1024 * 1024)).toFixed(1).replace(".", ",")} MB`;
  }

  // Las imágenes adjuntas, en el visor de los visuales (pantalla completa y zoom), pasando de una a otra.
  function verImagenes(lista, elegida) {
    if (!window.SBV) return false;
    const imagenes = lista.filter((a) => esImagen(a) && !a.error && (a.id || a.previa));
    const visuales = imagenes.map((a) => ({ clase: "imagen", titulo: a.nombre, src: a.id ? urlAdjunto(a.id) : a.previa }));
    const v = visuales[imagenes.indexOf(elegida)];
    if (v) window.SBV.abrir(v, { lista: visuales, sinValorar: true });
    return !!v;
  }

  // Los adjuntos de un mensaje en el hilo: miniatura si es imagen, si no, el nombre para descargar.
  function adjuntosDelTurno(lista) {
    if (!lista || !lista.length) return null;
    return h("div", { class: "t-adj" }, lista.map((a) => esImagen(a)
      ? h("a", { class: "t-adj-img", href: urlAdjunto(a.id), target: "_blank", rel: "noopener", title: a.nombre,
        // Con Ctrl o ⌘ sigue abriéndose en otra pestaña.
        onclick: (ev) => { if (!ev.ctrlKey && !ev.metaKey && !ev.shiftKey && verImagenes(lista, a)) ev.preventDefault(); } }, h("img", { src: urlAdjunto(a.id), alt: a.nombre, loading: "lazy" }))
      : h("a", { class: "c-adj-item", href: urlAdjunto(a.id), download: a.nombre, title: a.nombre },
        iconoAdjunto(a), h("span", { class: "c-adj-n" }, a.nombre), h("span", { class: "c-adj-m" }, fmtBytes(a.tamano)))));
  }

  // «Comentar» de un visual: el mensaje empieza diciendo de qué visual se habla.
  function comentarVisual(titulo) {
    const ta = zonaComponer.querySelector("textarea");
    if (!ta) return;
    const pref = `Sobre «${titulo}»: `;
    if (!ta.value.startsWith(pref)) ta.value = pref + ta.value;
    ta.dispatchEvent(new Event("input"));
    ta.focus();
    try { ta.setSelectionRange(ta.value.length, ta.value.length); } catch (_) { /* nada */ }
  }

  // --- interruptor «Detalle»: con él, cada herramienta en su fila; sin él, una línea por turno ---

  function ponerDetalle(si) {
    S.detalle = si;
    try { localStorage.setItem("sb.detalle", si ? "1" : "0"); } catch (_) { /* sin almacenamiento */ }
    nodoC.classList.toggle("sin-detalle", !si);
  }

  // El menú del modelo, abierto en qué conversación ("" si no). En el móvil es una hoja: deja su entrada en el
  // historial (campo `h` de tablero.js) y «atrás» la cierra sin salir del chat.
  let opcionesEn = "";
  const dondeOpciones = () => S.chat.sesion || "nueva";
  const hojaChat = () => opcionesEn === dondeOpciones() && window.matchMedia("(max-width:760px)").matches;
  function alternarOpciones(d, donde) {
    if (!d.isConnected || donde !== dondeOpciones() || d.open === (opcionesEn === donde)) return;
    opcionesEn = d.open ? donde : "";
    if (!window.SBT) return;
    if (d.open) SBT.nav(); else SBT.atras("h", () => {});
  }
  // Cierra el menú sin tocar el historial (ya lo ha hecho «atrás»).
  function cerrarHoja() {
    opcionesEn = "";
    for (const d of nodoC.querySelectorAll(".c-opciones[open]")) d.open = false;
  }
  // Lo cierra y espera a que su entrada salga del historial: para quien va a cambiar la de detrás.
  function soltarHoja() {
    const apilada = !!(history.state && history.state.h);
    cerrarHoja();
    if (!apilada) return Promise.resolve();
    return new Promise((listo) => {
      const fin = () => { clearTimeout(tope); window.removeEventListener("popstate", fin); listo(); };
      const tope = setTimeout(fin, 500);
      window.addEventListener("popstate", fin);
      SBT.atras("h", () => {});
    });
  }
  function opcionesChat() {
    const sw = h("input", { type: "checkbox", role: "switch", "aria-label": "Detalle" });
    sw.checked = S.detalle;
    sw.addEventListener("change", () => ponerDetalle(sw.checked));
    const modelo = selectorModelo();
    // Como «Pensar» en ChatGPT: el modelo a la vista, y al tocarlo, las opciones.
    const resumen = h("summary", { "aria-label": "Opciones del chat", title: "Opciones" }, iconoVoz("ajustes"), h("span", { class: "c-opciones-t" }));
    if (modelo) modelo.rotular(resumen);
    // llevar.js: solo una conversación sin proyecto ya empezada.
    const suelta = S.chat.sesion && ((sesion(S.chat.sesion) || {}).data || {}).scope === "";
    const llevar = suelta && window.SBLLEVAR ? window.SBLLEVAR.entrada(S.chat.sesion, conCarpeta) : null;
    const donde = dondeOpciones();
    if (opcionesEn !== donde) opcionesEn = "";
    // Si el cuadro se vuelve a montar con el menú abierto (llega un mensaje, cambia el proyecto), sigue abierto.
    return h("details", { class: "c-opciones", open: opcionesEn === donde ? "" : null, ontoggle: (ev) => { alternarOpciones(ev.currentTarget, donde); if (ev.currentTarget.open && modelo) modelo.pintar(); if (modelo) modelo.rotular(resumen); } },
      resumen,
      h("div", { class: "c-opciones-menu" },
        h("button", { type: "button", class: "c-opc-x", "aria-label": "Cerrar", onclick: (ev) => { ev.currentTarget.closest(".c-opciones").open = false; } }, "✕"),
        modelo ? modelo.el : null,
        llevar,
        h("label", { class: "c-switch" }, sw,
          h("span", {}, h("b", {}, "Detalle"), h("small", {}, "Cada herramienta (Bash, Read, Grep…) en su fila")))));
  }

  // Modelo: al crear la conversación y, después, para los mensajes siguientes. Una
  // conversación sobre una tarea empieza con el modelo de su dueño; luego se puede cambiar.
  // La lista es la misma que la de Ajustes: agrupada por proveedor y por cómo se paga.
  const ACCESOS = { suscripcion: "Incluido en tu suscripción", api: "API · pago por uso", local: "En tu equipo" };
  const ESFUERZOS = { none: "Sin pensar", minimal: "Mínimo", low: "Bajo", medium: "Medio", high: "Alto", xhigh: "Muy alto", max: "Máximo" };
  let catalogo = null, notas = {}, niveles = [], catalogoEn = 0, catalogoPide = null;
  let rotularModelo = null; // el botón cerrado también dice el esfuerzo, que necesita el catálogo
  const NIVELES_CLAUDE = ["low", "medium", "high", "xhigh", "max"]; // los de siempre, sin catálogo
  const fichaDe = (ref) => (catalogo || []).flatMap((g) => g.modelos).find((m) => m.ref === ref)
    || (S.modelos.includes(ref) && !proveedorDe(ref) ? { ref, esfuerzos: NIVELES_CLAUDE } : null);
  function cargarCatalogo() {
    if (catalogo && Date.now() - catalogoEn < 15000) return Promise.resolve(catalogo);
    catalogoPide = catalogoPide || api("/api/modelos/catalogo")
      .then((r) => { catalogo = r.grupos; notas = r.notas || {}; niveles = r.niveles || []; catalogoEn = Date.now(); if (rotularModelo) rotularModelo(); repintarNueva(); return catalogo; })
      // Sin catálogo (sin red con el PC o un núcleo anterior), los de Claude de siempre.
      .catch(() => catalogo || [{ id: "claude", nombre: "Claude", acceso: "suscripcion", nota: "No se pudieron leer los demás proveedores.", modelos: S.modelos.filter((m) => !proveedorDe(m)).map((m) => ({ ref: m, nombre: nombreModelo(m), detalle: "", esfuerzos: NIVELES_CLAUDE })) }])
      .finally(() => { catalogoPide = null; });
    return catalogoPide;
  }

  // El último esfuerzo que se eligió para cada modelo: con él empieza una conversación nueva.
  const esfuerzosGuardados = () => { try { return JSON.parse(localStorage.getItem("sb.esfuerzo")) || {}; } catch (_) { return {}; } };
  function guardarEsfuerzo(ref, nivel) {
    const e = esfuerzosGuardados();
    e[ref] = nivel || ""; // "" es «Auto» elegido: no vuelve al de serie
    try { localStorage.setItem("sb.esfuerzo", JSON.stringify(e)); } catch (_) { /* sin almacenamiento */ }
  }
  // Solo si ese modelo lo admite hoy: un nivel que ya no existe haría fallar el mensaje.
  const esfuerzoInicial = (ref) => { const e = esfuerzosGuardados()[ref], f = fichaDe(ref); return e && f && (f.esfuerzos || []).includes(e) ? e : ""; };
  // Sin nada elegido, una conversación nueva con Opus va en bajo (`modelos.ESFUERZO_CONVERSACION`).
  const DE_SERIE = { opus: "low" };
  // El último nivel elegido en la curva: una conversación nueva empieza por la suscripción que toque hoy.
  const nivelGuardado = () => { try { return localStorage.getItem("sb.nivel5") || ""; } catch (_) { return ""; } };
  function guardarNivel(id) { try { if (id) localStorage.setItem("sb.nivel5", id); else localStorage.removeItem("sb.nivel5"); } catch (_) { /* sin almacenamiento */ } }
  // Sin proyecto no va OpenCode (la misma regla que `porQueNo`).
  const opcionDeNivel = (n) => (window.SBNiveles && !n.tarea && !n.ext && window.SBNiveles.mejor(niveles, nivelGuardado(), (g) => n.scope || !g.startsWith("opencode"))) || null;
  const deNivel = (n) => (opcionDeNivel(n) || {}).ref || "";
  // Con un nivel, el esfuerzo es el suyo ("" es Auto); sin él, el último que se eligió para ese modelo.
  const esfuerzoNueva = (n, ref) => { const o = opcionDeNivel(n); return n.model === ref && typeof n.esfuerzo === "string" ? n.esfuerzo : o && o.ref === ref ? o.esfuerzo : esfuerzoInicial(ref) || (!n.tarea && !n.ext && esfuerzosGuardados()[ref] === undefined && DE_SERIE[ref]) || ""; };
  // Lo que dice quién va a contestar cambia si al llegar las cuotas toca otra suscripción.
  function repintarNueva() {
    const n = S.chat.nueva, vacio = turnosC.querySelector(".empty");
    if (!n || S.chat.sesion || n.tarea || n.ext || !nivelGuardado()) return;
    retocarTexto(n, vacio);
    pintarAyuda();
  }
  // Con un nivel recordado, las cuotas no pueden ser de hace horas ni faltar al enviar.
  const CUOTAS_MS = 5 * 60e3;
  const cuotasAlDia = (n) => (n.model || n.tarea || n.ext || !nivelGuardado() || (niveles.length && Date.now() - catalogoEn < CUOTAS_MS)
    ? Promise.resolve() : cargarCatalogo().catch(() => null));
  const modeloDeNueva = (n) => n.model || deNivel(n) || (S.codexPorDefecto ? "codex/default" : modeloDeEmpresa(n.scope));
  const esfuerzoDeNueva = (n) => { const m = modeloDeNueva(n), e = esfuerzoNueva(n, m); return e || DE_SERIE[m] ? { effort: { [m]: e || null } } : {}; };

  // El que de verdad contesta: si la conversación va por una lista de Ajustes, su primero.
  const modeloEfectivo = (d) => (["codex", "opencode"].includes(d.motor) && d.modelAuto && (d.cadena || [])[0])
    || (!d.motor && d.contesta && motorDe(d.model) && d.contesta) || d.model;
  function selectorModelo() {
    const sid = S.chat.sesion, n = S.chat.nueva;
    if (!S.modelos.length || (!sid && (!n || n.tarea))) return null;
    const datos = () => (sid ? (sesion(sid) || {}).data || {} : {});
    const actual = () => (sid ? modeloEfectivo(datos()) : modeloDeNueva(n));
    const nivelDe = (ref) => (sid ? (datos().esfuerzo || {})[ref] || "" : esfuerzoNueva(n, ref));
    // Una conversación que ya empezó no cambia de motor (sus historiales no se leen entre sí);
    // sin proyecto no va OpenCode y Codex solo vale donde no hay que entregar. Lo que no cabe se
    // ve apagado, con su porqué.
    const porQueNo = (grupo) => {
      const ses = datos(), motor = ses.motor || "";
      const suyo = grupo === "claude" ? "" : grupo === "codex" ? "codex" : "opencode";
      if (suyo === "opencode" && (sid ? ses.scope : n.scope) === "") return "Sin proyecto, solo Claude o Codex.";
      if (suyo === "codex" && ses.tipo && ses.tipo !== "conversacion" && ses.tipo !== "resumen") return "Aquí no: Codex no puede hacer commits, usar internet ni escribir en el tablero.";
      if ((ses.started || motor) && suyo !== motor) return "Esta conversación ya empezó con otro motor: abre una nueva.";
      return "";
    };
    if (!sid) cuotasAlDia(n);
    let botones = [], grafico = null, pintado = "";
    const caja = h("div", { class: "c-modelos" });
    const zonaEsfuerzo = h("div", { class: "c-esfuerzo" });
    // El botón cerrado: símbolo del proveedor, modelo y esfuerzo. El proveedor, con palabras, al pasar por encima.
    const rotular = (resumen) => {
      const m = actual(), e = nivelDe(m), con = (t) => (e ? `${t} · ${ESFUERZOS[e]}` : t);
      if (!m) return;
      resumen.firstElementChild.replaceWith(logoProveedor(proveedorDe(m) || "claude"));
      resumen.querySelector(".c-opciones-t").textContent = con(modeloSolo(m));
      resumen.title = con(modeloYProveedor(m));
    };
    const pintar = () => {
      const a = actual();
      for (const b of botones) {
        const si = b.dataset.modelo === a, e = nivelDe(b.dataset.modelo);
        b.classList.toggle("on", si);
        b.setAttribute("aria-checked", String(si));
        b.querySelector(".c-niv").textContent = e ? ESFUERZOS[e] : "";
      }
      pintarEsfuerzo(a);
      pintarCurva();
      rotularModelo();
    };
    function pintarEsfuerzo(ref) {
      const niveles = (fichaDe(ref) || {}).esfuerzos || [], e = nivelDe(ref);
      const foco = zonaEsfuerzo.contains(document.activeElement);
      poner(zonaEsfuerzo,
        h("span", { class: "c-opc-t" }, h("b", {}, "Esfuerzo"), h("small", {}, niveles.length ? "Cuánto piensa este modelo. Más esfuerzo gasta más." : "Este modelo no deja elegirlo.")),
        niveles.length ? h("div", { class: "seg", role: "radiogroup", "aria-label": "Esfuerzo" }, ["", ...niveles].map((v) => h("button", {
          type: "button", role: "radio", "data-esfuerzo": v || "auto", class: v === e ? "on" : null, "aria-checked": String(v === e), onclick: () => ponerEsfuerzo(ref, v) }, v ? ESFUERZOS[v] : "Auto"))) : null);
      if (foco) { const b = zonaEsfuerzo.querySelector(".on"); if (b) b.focus(); }
    }
    async function ponerEsfuerzo(ref, nivel) {
      if (nivel === nivelDe(ref)) return;
      if (sid && !(await cambiarSesion(sid, { effort: { [ref]: nivel || null } }))) return;
      guardarEsfuerzo(ref, nivel);
      if (!sid) { n.model = ref; n.esfuerzo = null; guardarNivel(""); } // a mano: ya no manda el nivel
      pintar();
    }
    // El nivel que se está mirando: cambiar de proveedor o de esfuerzo no lo mueve.
    let visto = "";
    // El deslizador del nivel: cambia el esfuerzo sin dejar de ir por nivel.
    async function esfuerzoDelNivel(ref, nivel, enNivel) {
      if (nivel !== nivelDe(ref)) {
        if (!sid) { n.model = ref; n.esfuerzo = nivel; visto = enNivel; }
        else if (await cambiarSesion(sid, { effort: { [ref]: nivel || null } })) visto = enNivel;
      }
      pintar(); // también si no se guardó: el deslizador vuelve a lo que hay
    }
    const elegir = async (m, nivel = "", esfuerzo = null, enNivel = nivel) => {
      const antes = nivelDe(m);
      // Un modelo concreto apaga el reparto; otra tarjeta del nivel no, y una conversación ya abierta no cambia las siguientes.
      if (!sid && (nivel || !enNivel)) guardarNivel(nivel);
      const quiere = esfuerzo === null ? esfuerzoInicial(m) : esfuerzo, cambiaEsfuerzo = esfuerzo !== null && quiere !== antes;
      if (m === actual() && (sid || n.model) && !cambiaEsfuerzo) { visto = enNivel; if (!sid) n.esfuerzo = esfuerzo; pintar(); return; } // en una nueva, tocar el de serie lo fija
      if (sid) {
        const e = antes && !cambiaEsfuerzo ? "" : quiere;
        if (await cambiarSesion(sid, { model: m, ...(e || cambiaEsfuerzo ? { effort: { [m]: e || null } } : {}) })) visto = enNivel;
      } else {
        visto = enNivel;
        n.model = m;
        n.esfuerzo = esfuerzo;
        const vacio = turnosC.querySelector(".empty");
        if (!n.tarea) retocarTexto(n, vacio);
        pintarAyuda();
      }
      pintar();
      if (grafico) grafico.elegir({ proveedor: "chat", modelo: actual() });
    };
    // La curva de niveles: lo primero que se ve. Lo demás queda en «Elegir un modelo concreto».
    const zonaCurva = h("div", { class: "c-niveles" });
    let concreto = false, comparando = false;
    function pintarCurva() {
      if (!window.SBNiveles) return;
      window.SBNiveles.pintar(zonaCurva, { niveles, actual: actual(), auto: sid ? "" : nivelGuardado(), visto, admite: (fichaDe(actual()) || {}).esfuerzos || [], ponerEsfuerzo: esfuerzoDelNivel, abierta: !!sid, fijo: !sid && !!n.model, porQueNo, nombre: (o) => (!o.ref.includes("/") ? nombreModelo(o.ref) : o.nombre), elegir, esfuerzo: nivelDe(actual()), esfuerzos: ESFUERZOS, h });
    }
    // Calidad frente a gasto de lo que va en una suscripción. Lo de pago por uso y lo local no gastan cuota: solo en la lista.
    const puntos = (grupos) => {
      const vistos = new Set(), a = actual(), out = [];
      // Primero lo que se puede elegir: si dos caen en el mismo sitio, se ve el que vale.
      for (const g of grupos.filter((x) => x.acceso === "suscripcion").sort((x, y) => !!porQueNo(x.id) - !!porQueNo(y.id))) {
        const no = porQueNo(g.id);
        for (const m of g.modelos) {
          if (!m.calidad || !m.gasto) continue;
          const mismo = `${m.calidad}:${m.gasto}`; // el mismo modelo en dos suscripciones cae en el mismo sitio
          if (vistos.has(mismo) && m.ref !== a) continue;
          vistos.add(mismo);
          out.push({ id: m.ref, clave: m.ref, nombre: g.id === "claude" ? nombreModelo(m.ref) : m.nombre, local: false, calidad: m.calidad, precio: m.gasto,
            opciones: no ? [] : [{ proveedor: "chat", modelo: m.ref }],
            estado: no || /*tr*/`Incluido en tu suscripción de ${g.nombre}`, nota: m.notaDe ? /*tr*/`Nota de ${m.notaDe}: la suya aún no está publicada.` : "" });
        }
      }
      const f = window.SBPareto.frontera(out);
      return out.map((m) => ({ ...m, enFrontera: f.has(m.id) }));
    };
    const llenar = (grupos) => {
      const firma = JSON.stringify([grupos, niveles, sid ? [datos().started, datos().motor, datos().scope] : n.scope]);
      if (firma === pintado) { pintar(); return; } // nada nuevo: no se mueve lo que se está mirando
      pintado = firma;
      if (grafico) { grafico.destruir(); grafico = null; }
      botones = [];
      let acceso = "";
      const hijos = [], lista = h("div", { class: "c-mlista", role: "radiogroup", "aria-label": "Modelo" });
      for (const g of grupos) {
        if (g.acceso !== acceso) { acceso = g.acceso; hijos.push(h("p", { class: "c-acceso" }, ACCESOS[acceso] || acceso)); }
        const no = porQueNo(g.id);
        const suyos = g.modelos.map((m) => {
          const peso = g.id === "claude" && S.pesos[SBCOSTE.caro(m.ref)];
          const b = h("button", { class: "chip", type: "button", role: "radio", "data-modelo": m.ref, disabled: no ? "" : null, onclick: () => elegir(m.ref) },
            g.id === "claude" ? nombreModelo(m.ref) : m.nombre, m.detalle ? h("small", {}, m.detalle) : null, peso ? h("small", { class: "c-mult" }, `≈${peso}×`) : null, h("small", { class: "c-niv" }));
          botones.push(b);
          return b;
        });
        const nota = (suyos.length && no) || g.nota;
        if (!suyos.length) { hijos.push(h("p", { class: "c-prov-off" }, h("b", {}, logoProveedor(g.id, true), g.nombre), h("small", {}, nota || "Sin modelos."))); continue; }
        hijos.push(h("details", { class: "c-prov", open: "" },
          h("summary", {}, h("b", {}, logoProveedor(g.id, true), g.nombre), h("small", {}, `${suyos.length} ${suyos.length === 1 ? "modelo" : "modelos"}`)),
          nota ? h("small", { class: "c-prov-nota" }, nota) : null,
          h("div", { class: "c-prov-chips" }, suyos)));
      }
      poner(lista, ...hijos);
      const ms = window.SBPareto ? puntos(grupos) : [], sitio = h("div", { class: "c-pareto" });
      const hayCurva = window.SBNiveles && niveles.some((x) => x.opciones.length);
      const montarGrafico = () => { if (!grafico) grafico = window.SBPareto.montar(sitio, { grafico: "chat", proveedor: "chat", datos: { mejor: "alto", modelos: ms, ...notas }, elegido: { proveedor: "chat", modelo: actual() }, alElegir: (id) => elegir(id) }); };
      const comparar = ms.length > 1 ? h("details", { class: "c-comparar", open: comparando ? "" : null, ontoggle: (ev) => { comparando = ev.currentTarget.open; if (comparando) montarGrafico(); } },
        h("summary", {}, "Comparar calidad y gasto"), sitio) : null;
      const detalle = [zonaEsfuerzo, lista, comparar].filter(Boolean);
      if (hayCurva) {
        poner(caja, zonaCurva, h("details", { class: "c-concreto", open: concreto ? "" : null, ontoggle: (ev) => { concreto = ev.currentTarget.open; } },
          h("summary", {}, "Elegir un modelo concreto"), ...detalle));
      } else poner(caja, ...detalle);
      pintar();
    };
    rotularModelo = () => { const t = caja.closest(".c-opciones"); if (t) rotular(t.querySelector("summary")); };
    // Todos los proveedores salen a la vez: hasta que contestan, el cargador; después, lo último visto al momento.
    const refrescar = () => {
      if (catalogo) llenar(catalogo);
      else if (!pintado) poner(caja, h("div", { class: "loading local" }, "Cargando modelos…"));
      cargarCatalogo().then(llenar);
    };
    return {
      pintar: refrescar,
      rotular,
      el: h("div", { class: "c-opc" },
        h("span", { class: "c-opc-t" }, h("b", {}, "Calidad y gasto"), sid ? h("small", {}, "Vale desde el siguiente mensaje.") : null),
        caja),
    };
  }
  document.addEventListener("click", (ev) => { // el menú se cierra al tocar fuera
    for (const d of nodoC.querySelectorAll(".c-opciones[open]")) if (!ev.composedPath().includes(d)) d.open = false; // el camino: elegir repinta y quita el nodo tocado
  });

  // «12 herramientas · 3 Bash · 5 Read · 1 error»: las tres más usadas, de más a menos.
  function resumenHerramientas(cuenta, errores) {
    const total = [...cuenta.values()].reduce((a, b) => a + b, 0);
    const top = [...cuenta.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([n, c]) => `${c} ${n}`);
    const partes = [`${total} ${total === 1 ? "herramienta" : "herramientas"}`, ...top];
    if (cuenta.size > 3) partes.push("…");
    if (errores) partes.push(`${errores} ${errores === 1 ? "error" : "errores"}`);
    return partes.join(" · ");
  }

  // --- nada se pierde si el PC no contesta ---------------------------------------------
  // Un mensaje en envío y el audio de un dictado se guardan en el móvil (IndexedDB, que sí aguanta audio) y no se
  // borran hasta que el PC confirma con un 2xx. Mientras la página está abierta se reenvían con espera creciente
  // (1, 2, 4, 8 y 15 s); al volver a abrirla, `recuperar` los trae y la tira de abajo ofrece reenviarlos o descartarlos.
  // La lógica sin DOM (qué se reintenta, cuánto se espera, la cola) está en cola-envio.js y su prueba.
  // El reenvío de un mensaje lleva su `cid`: si el PC lo recibió y se reinició antes de contestar, no sale duplicado.
  const VENTANA_ENVIO_MS = 10000; // un envío que tarda más se da por guardado: el cuadro se vacía y sigue en segundo plano
  const LIMITE_ENVIO_MS = 15000; // un intento que no empieza a contestar en 15 s se corta y se reintenta
  const idUnico = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`).replace(/[^A-Za-z0-9-]/g, "");
  const fondoVoz = new Map(); // dictados terminados que aún esperan al PC en esta página: id → {dur, descartar()}
  let resultadosVoz = []; // lo recuperado de un dictado de una visita anterior: {id, texto}
  let almacenEnvios = null;
  const dormir = (ms) => new Promise((res) => setTimeout(res, ms));

  // Quien dio por «guardada» una acción (la carta del Mazo que se oculta) espera aquí a que el PC la confirme o la rechace:
  // `esperarEnvios(ids)` resuelve {ok, resp} (ok: todas confirmadas; resp: la respuesta de la última) o {ok:false} si alguna
  // falló para siempre o se descartó.
  const esperasEnvio = new Map(); // cid → [fn(resultado)]
  function finEnvio(id, res) {
    const fns = esperasEnvio.get(id);
    if (!fns) return;
    esperasEnvio.delete(id);
    for (const f of fns) f(res);
  }
  function revisarEsperas() {
    if (!esperasEnvio.size) return;
    const vivos = new Map((cola ? cola.lista() : []).map((i) => [i.id, i]));
    for (const id of [...esperasEnvio.keys()]) {
      const it = vivos.get(id);
      if (it && it.estado === "fallido") finEnvio(id, { ok: false, error: it.error || "error" });
      else if (!it) Promise.resolve().then(() => finEnvio(id, { ok: false })); // si lo confirmó, `tras` corre antes y esto no encuentra nada
    }
  }
  function esperarEnvios(ids) {
    const lista = [...new Set(ids || [])];
    if (!lista.length) return Promise.resolve({ ok: true, resp: null });
    return Promise.all(lista.map((id) => new Promise((res) => { esperasEnvio.set(id, [...(esperasEnvio.get(id) || []), res]); })))
      .then((rs) => (rs.every((r) => r.ok) ? { ok: true, resp: rs[rs.length - 1].resp } : { ok: false, error: (rs.find((r) => !r.ok) || {}).error }));
  }
  // Antes de cerrar la sesión: sale ya lo que espera su «Deshacer» y se aguarda a lo que se esté enviando. Devuelve los `id` de lo que
  // no ha salido. `olvidarPendiente(ids)` los borra, ya sin sesión: es texto de la persona en un dispositivo que deja.
  const sinConfirmar = () => (cola ? cola.lista().filter((i) => i.tipo !== "audio").map((i) => i.id) : []);
  async function enviarPendiente(maxMs = 10000) {
    await listoCola;
    window.dispatchEvent(new Event("sb-salir"));
    const hasta = Date.now() + maxMs;
    for (let quietas = 0; quietas < 2 && Date.now() < hasta;) { // dos miradas quietas: hay cartas que envían dos cosas seguidas
      await new Promise((res) => setTimeout(res, 200));
      quietas = sinConfirmar().some((id) => cola.enCurso(id)) ? 0 : quietas + 1;
    }
    return sinConfirmar();
  }
  const olvidarPendiente = (ids) => Promise.all(ids.map((id) => cola.descartar(id)));
  // Textos que el PC rechazó y no caben en ningún borrador (la hoja del micrófono): se guardan con lo pendiente, así
  // sobreviven a recargar y «Cerrar sesión» avisa de ellos antes de borrarlos.
  const apartados = {
    poner: (x) => listoCola.then(() => cola && cola.apartar({ ...x, id: idUnico(), tipo: "mensaje", creado: Date.now() })),
    // Lo que ya va dentro de un envío guardado (`recupera`) no se vuelve a ofrecer, ni tras recargar.
    lista: () => (cola ? cola.lista().filter((i) => i.apartado && !cola.lista().some((o) => o.recupera && o.recupera.includes(i.id))) : []),
    quitar: (id) => (cola ? cola.descartar(id) : Promise.resolve()),
  };
  let enviosRecuperados = false;
  const recuperado = () => enviosRecuperados; // ya está en la cola lo que dejó la visita anterior
  const enCola = () => (cola ? cola.lista().filter((i) => i.estado !== "fallido").map((i) => i.id) : []);
  // ¿Hay algo que ya se intentó enviar y el PC no tiene? (sin red, o el PC no contesta).
  const sinSalir = () => !!cola && cola.lista().some((i) => i.estado !== "fallido" && i.intentos > 0);

  // El navegador rechaza con `keepalive` un cuerpo de más de 64 KB: solo va en el primer intento, el que puede pillar la página cerrándose.
  const keepalive = (it) => !!it.seguir && !it.intentos;
  async function enviarItem(it) {
    if (it.tipo === "mensaje") return api(it.ruta, { metodo: "POST", cuerpo: it.cuerpo, cid: it.propia ? it.cuerpo.cid : undefined, seguir: keepalive(it), limiteMs: LIMITE_ENVIO_MS });
    if (it.tipo === "accion") return api(it.ruta, { metodo: it.metodo || "POST", cuerpo: it.cuerpo, cid: it.id, seguir: keepalive(it), limiteMs: LIMITE_ENVIO_MS });
    const trozos = await almacenEnvios.trozos(it.id);
    if (!trozos.length) { const e = new ErrorApi(410, null); e.message = "El audio ya no está en este móvil."; throw e; }
    return api(`/api/voz/transcribir?id=${encodeURIComponent(it.id)}&desde=${it.desde || 0}`, { metodo: "POST", bruto: new Blob(trozos, { type: it.mime || "audio/webm" }), limiteMs: LIMITE_COMPLETAR_MS });
  }
  // Lo que se hace cuando se confirma algo que se había dado por «guardado» (el cuadro ya se vació y la pantalla siguió).
  async function tras(it, r) {
    finEnvio(it.id, { ok: true, resp: r });
    for (const id of it.recupera || []) await cola.descartar(id);
    // Un audio de la cola (recuperado, o «fallido» que se reenvía) no tiene cuadro esperando su texto: sea cual sea el
    // botón con que se lanzó, el texto sale en la tira. Si no, al confirmarlo se borraría el audio y se perdería.
    if (it.tipo === "audio") {
      resultadosVoz.push({ id: it.id, texto: (r && r.texto) || "" });
      pintarPend();
      return;
    }
    if (!it.fuera) return; // un mensaje confirmado dentro de la espera: quien lo envió ya pinta la respuesta
    if (it.tipo === "accion") { // una respuesta o decisión que esperó al PC: lo que cambió se ve al recargar la bandeja
      avisoBreve(/*tr*/`${it.etiqueta || "Acción"} enviada`, true);
      await cargarBandeja().catch(() => null);
      repintarTablero();
      return;
    }
    avisoBreve("Mensaje enviado", true);
    const empezado = it.ruta === "/api/sesiones" && it.cuerpo.scope;
    if (empezado) { empezados.add(empezado); ajustarRecien(); } // antes de esperar: la cola ya no lo tiene
    await cargarSesiones().then(() => empezados.delete(empezado), () => null);
    pintarListaSesiones();
    const sid = (r && r.session && r.session.id) || it.sesion;
    if (sid && S.chat.sesion === sid) cargarHilo(sid).catch(() => null);
  }
  // ¿Contesta el PC? Una petición mínima y pública: la cola la usa antes de reenviar, para no subir un audio entero a un PC caído.
  async function pcContesta() {
    try { return (await fetch("/api/salud", { cache: "no-store", credentials: "same-origin" })).ok; } catch (_) { return false; }
  }
  const CID_VIVO_MS = 2 * 86400e3; // el PC olvida un `cid` a los 3 días: lo más viejo se ofrece en la tira, no se reenvía solo
  async function iniciarCola() {
    const { almacen } = await COLA.almacenDe(window.indexedDB);
    almacenEnvios = almacen;
    // Lo que el PC reconoce por su `cid` (acciones y envíos que salieron al cerrar la página) se reenvía solo al volver: si ya lo
    // aplicó, contesta lo mismo y sale de la cola sin que nadie vea una fila de «sin enviar».
    let salida = null;
    try { salida = COLA.salidaDe(window.localStorage); } catch (_) { /* sin almacenamiento */ }
    cola = COLA.crearCola({ almacen, salida, enviar: enviarItem, alCambiar: () => pintarPend(), alConfirmar: tras, sondear: pcContesta,
      reenviarSolo: (it) => Date.now() - (it.creado || 0) < CID_VIVO_MS && (it.tipo === "accion" || (it.tipo === "mensaje" && it.seguir)) });
    return cola;
  }
  const listoCola = iniciarCola().catch((e) => { console.error("bandeja: cola de envíos", e); return null; });
  // Cada grabación guardada es de una pestaña, la que la graba o la recupera: mientras vive guarda un candado (Web
  // Locks) con su id. Las demás no la cargan (ni ofrecen transcribirla o descartarla) y una la hereda al cerrarse.
  const candados = navigator.locks; // solo en contexto seguro, como el micrófono
  const audios = new Map(); // id → promesa de si esa grabación es de esta pestaña
  const paraSiempre = () => new Promise(() => {}); // el candado dura lo que la página
  function reclamarAudio(id) {
    if (!candados) return Promise.resolve(true);
    const nombre = `sb-audio:${id}`;
    if (!audios.has(id)) {
      audios.set(id, new Promise((res) => {
        candados.request(nombre, { ifAvailable: true }, (libre) => {
          res(!!libre);
          if (libre) return paraSiempre();
          candados.request(nombre, () => { audios.set(id, Promise.resolve(true)); heredarAudio(id); return paraSiempre(); });
          return null;
        }).catch(() => res(true)); // sin candados de verdad, como si no los hubiera: no se queda sin recuperar
      }));
    }
    return audios.get(id);
  }
  // La pestaña dueña se ha cerrado: se trae solo su grabación (si el PC no la había confirmado y borrado).
  async function heredarAudio(id) {
    try {
      await cola.recuperar((it) => it.id !== id);
      await ponerDuraciones();
    } catch (e) { console.error("bandeja: heredar audio", e); }
  }
  async function ponerDuraciones() {
    for (const it of cola.lista()) {
      // Una grabación que se cortó con la página abierta no guardó su duración: sale de los trozos (cada uno dura TROZO_MS).
      if (it.tipo === "audio" && !it.dur) it.dur = Math.round(((await almacenEnvios.trozos(it.id)).length * TROZO_MS) / 1000);
    }
    enviosRecuperados = true;
    pintarPend();
  }
  // Al entrar: lo que dejó una visita anterior (si es lo que sigue en marcha en esta página, o en otra viva, no).
  async function recuperarEnvios(forzar) {
    await listoCola;
    if (!cola) return;
    const mios = new Set();
    await Promise.all((await almacenEnvios.todos()).filter((it) => it.tipo === "audio")
      .map(async (it) => { if (await reclamarAudio(it.id)) mios.add(it.id); }));
    await cola.recuperar((it) => fondoVoz.has(it.id) || (it.tipo === "audio" && (!mios.has(it.id) || (!forzar && S.dictando > 0))));
    await ponerDuraciones();
  }

  // Envía un mensaje: si el PC contesta en `VENTANA_ENVIO_MS` (reintentando por el camino, que cubre un reinicio de
  // ~6 s) devuelve la respuesta; si no, queda guardado, se sigue reintentando y devuelve null (el cuadro puede vaciarse).
  // `propia`: la ruta es de una extensión, que no mira el `cid` del cuerpo: va también como X-Cid y un reenvío no se repite.
  async function enviarSeguro({ ruta, cuerpo, texto, sesion, seguir, propia }) {
    await listoCola;
    // Al irse la página, el reenvío de la siguiente puede cruzarse con este: con X-Cid el PC los pone en fila.
    const conCid = !!(propia || seguir);
    const cid = idUnico(), cab = conCid ? cid : undefined;
    if (!cola) return api(ruta, { metodo: "POST", cuerpo: propia ? { ...cuerpo, cid } : cuerpo, cid: cab, seguir });
    try {
      return await COLA.enviarConVentana(cola, { id: cid, tipo: "mensaje", ruta, propia: conCid, cuerpo: { ...cuerpo, cid }, texto, sesion: sesion || null, seguir: !!seguir, creado: Date.now() }, { ventanaMs: VENTANA_ENVIO_MS, alGuardar: alGuardarEnvio });
    } catch (e) {
      if (e && e.noGuardado) return api(ruta, { metodo: "POST", cuerpo: { ...cuerpo, cid }, cid: cab, seguir }); // el móvil no deja guardar: se envía igual
      throw e; // el PC lo rechazó: el texto sigue en el cuadro, no hay nada que guardar
    }
  }
  const alGuardarEnvio = () => { avisoBreve("Guardado, se enviará al volver la conexión", true); pintarPend(); };
  // Lo mismo para cualquier acción de la persona que cambie algo en el PC (responder, decidir, valorar…): se guarda en el
  // móvil con un `cid` (cabecera X-Cid: el servidor da la respuesta de la primera vez si la acción ya se aplicó) y se
  // reintenta como un mensaje. Devuelve la respuesta del PC, o null si quedó guardada esperando la conexión (quien llama
  // ya puede dar la acción por hecha). `etiqueta` y `texto` salen en la tira «Pendiente de enviar».
  // `serie`: cambios sucesivos de una misma cosa; salen en orden (ver `cola-envio.js`).
  async function enviarAccion({ ruta, metodo = "POST", cuerpo = {}, etiqueta, texto, seguir, serie, recupera, alGuardar }) {
    await listoCola;
    const cid = idUnico();
    if (!cola) return api(ruta, { metodo, cuerpo, cid, seguir });
    try {
      return await COLA.enviarConVentana(cola, { id: cid, tipo: "accion", ruta, metodo, cuerpo, etiqueta: etiqueta || "Acción", texto: texto || "", seguir: !!seguir, serie: serie || null, recupera: recupera && recupera.length ? [...recupera] : null, creado: Date.now() }, { ventanaMs: VENTANA_ENVIO_MS, alGuardar: (it) => { alGuardarEnvio(); if (alGuardar) alGuardar(it.id); } });
    } catch (e) {
      if (e && e.noGuardado) return api(ruta, { metodo, cuerpo, cid, seguir });
      throw e;
    }
  }

  // El audio de un dictado se guarda trozo a trozo según se graba (si la página muere a media grabación, lo grabado
  // está) y se olvida solo cuando el PC confirma el texto (o la persona lo descarta).
  const guardarAudio = (x, estado) => {
    if (!almacenEnvios) return;
    reclamarAudio(x.id); // antes de guardarla: otra pestaña no puede verla sin dueña
    almacenEnvios.poner({ id: x.id, tipo: "audio", estado: estado === "fallido" ? "fallido" : "pendiente", mime: (x.rec && x.rec.mimeType) || tipoAudio() || "audio/webm", creado: x.t0, desde: x.vivo.desde, error: x.motivo, dur: Math.round(((x.pararEn || Date.now()) - x.t0) / 1000) }).catch(() => null);
  };
  const guardarTrozo = (x, n, blob) => { if (almacenEnvios) almacenEnvios.ponerTrozo(x.id, n, blob).catch(() => null); };
  const olvidarAudio = (x) => { if (almacenEnvios) almacenEnvios.borrar(x.id).catch(() => null); };

  function filaPend(texto, botones) {
    return h("div", { class: "pend-fila" }, h("span", { class: "pend-txt" }, texto), h("span", { class: "pend-bt" }, botones));
  }
  const recorte = (t, n = 60) => { const u = String(t || "").replace(/\s+/g, " ").trim(); return u.length > n ? `${u.slice(0, n - 1)}…` : u; };
  // La tira va justo encima del cuadro del chat, mida lo que mida: puede estar minutos y no debe tapar lo que se escribe.
  // Una vista con su propio cuadro abajo (el chat de un plugin) lo apunta con `sobreCuadro`.
  const cuadros = new Set([zonaComponer]);
  function subirPend() {
    const el = $("#pend-envio");
    if (!el || el.hidden) return;
    for (const c of cuadros) if (c !== zonaComponer && !c.isConnected) cuadros.delete(c);
    const r = ([...cuadros].find((c) => c.offsetHeight) || zonaComponer).getBoundingClientRect();
    if (r.height && r.top > el.offsetHeight) el.style.setProperty("--sobre-chat", `${Math.round(window.innerHeight - r.top + 4)}px`);
    else el.style.removeProperty("--sobre-chat"); // sin chat a la vista, donde siempre
  }
  const miraCuadros = typeof ResizeObserver === "function" ? new ResizeObserver(subirPend) : null;
  if (miraCuadros) miraCuadros.observe(zonaComponer);
  const sobreCuadro = (el) => { requestAnimationFrame(() => { if (!el.isConnected) return; cuadros.add(el); if (miraCuadros) miraCuadros.observe(el); subirPend(); }); };
  window.addEventListener("resize", () => requestAnimationFrame(subirPend));
  if (window.visualViewport) window.visualViewport.addEventListener("resize", () => requestAnimationFrame(subirPend)); // el teclado del móvil
  // Al cerrarse el teclado vuelve la barra de abajo y el cuadro cambia de sitio sin cambiar de contenido: ni el
  // ResizeObserver ni los eventos de arriba se enteran. `teclado` y `--kb` se ponen en <html> (nav-movil.js).
  if (typeof MutationObserver === "function") new MutationObserver(() => requestAnimationFrame(subirPend)).observe(document.documentElement, { attributes: true, attributeFilter: ["class", "style"] });

  function pintarPend() {
    revisarEsperas();
    if (window.dispatchEvent) window.dispatchEvent(new Event("sb-cola")); // cambió lo que espera a salir
    const el = $("#pend-envio");
    if (!el) return;
    const filas = [];
    const btn = (txt, fn) => h("button", { class: "btn sm", type: "button", onclick: fn }, txt);
    // Descartar un envío descarta también lo que se recuperó para hacerlo: no vuelve a ofrecerse.
    const soltar = async (it) => { for (const id of it.recupera || []) await cola.descartar(id); await cola.descartar(it.id); };
    for (const it of cola ? cola.lista() : []) {
      const dur = it.tipo === "audio" ? fmtDur(it.dur || 0) : "";
      const curso = cola.enCurso(it.id);
      const titulo = it.tipo === "audio" ? `Dictado de ${dur}` : `${it.tipo === "accion" ? it.etiqueta || "Acción" : "Mensaje"}${it.texto ? ` «${recorte(it.texto)}»` : ""}`;
      if (it.apartado) {
        // Con el micrófono a la vista los cuenta él, con «Recuperar».
        if (!document.documentElement.classList.contains("hay-mic")) filas.push(filaPend(`${titulo}: no se pudo enviar.`, [btn("Copiar", () => { navigator.clipboard.writeText(it.texto).then(() => cola.descartar(it.id), () => avisoBreve("No se pudo copiar.")); }), btn("Descartar", () => cola.descartar(it.id))]));
      } else if (it.estado === "fallido") {
        const motivo = String(it.error === "version" ? "La tarea cambió desde que la miraste." : it.error || "error").replace(/\.+$/, "");
        filas.push(filaPend(it.tipo === "audio" ? `${titulo}: no se pudo transcribir (${motivo}).` : `${titulo}: no se pudo enviar (${motivo}).`,
          [btn("Reenviar", () => reenviarFallido(it)), btn("Descartar", () => soltar(it))]));
      } else if (curso) {
        filas.push(filaPend(`${titulo}: guardado, se enviará al volver la conexión.`, [btn("Reintentar ya", () => cola.despertar()), btn("Descartar", () => soltar(it))]));
      } else {
        filas.push(filaPend(it.tipo === "audio" ? `${titulo} sin transcribir.` : `${titulo} sin enviar.`,
          [btn(it.tipo === "audio" ? "Transcribir" : "Reenviar", () => { it.fuera = true; cola.reenviar(it.id); }), btn("Descartar", () => soltar(it))]));
      }
    }
    for (const [id, f] of fondoVoz) if (!f.oculto()) filas.push(filaPend(`Dictado de ${fmtDur(f.dur)}: guardado, ${f.espera()}.`, [btn("Descartar", () => f.descartar(id))]));
    for (const r of resultadosVoz) {
      filas.push(filaPend(r.texto ? `Dictado recuperado: «${recorte(r.texto, 90)}»` : "El dictado recuperado no tenía palabras.", [
        r.texto ? btn("Añadir al mensaje", () => { if (usarDictado(r.texto)) quitarResultado(r.id); }) : null,
        r.texto ? btn("Copiar", () => { navigator.clipboard.writeText(r.texto).then(() => quitarResultado(r.id), () => avisoBreve("No se pudo copiar.")); }) : null,
        btn("Cerrar", () => quitarResultado(r.id)),
      ]));
    }
    poner(el, filas);
    el.hidden = !S.dentro || !filas.length;
    subirPend();
  }
  // Posponer solo pone la fecha: si la tarea cambió, «Reenviar» (la persona ya lo ha leído) usa la versión de ahora.
  // El resto (responder una pregunta que cambió) se reenvía tal cual.
  async function reenviarFallido(it) {
    const m = it.codigo === 409 && /^\/api\/tareas\/([^/]+)\/posponer$/.exec(it.ruta || "");
    if (m) {
      try {
        const d = await api(`/api/datos?docs=tasks/${m[1]}`);
        it.cuerpo = { ...it.cuerpo, if_version: d.tasks[0].version };
      } catch (_) { /* sin conexión o sin tarea: se reenvía como está y la tira lo dice */ }
    }
    it.fuera = true; // al confirmarse, la pantalla se pone al día
    cola.reenviar(it.id);
  }
  function quitarResultado(id) { resultadosVoz = resultadosVoz.filter((r) => r.id !== id); pintarPend(); }
  // El texto de un dictado recuperado va al cuadro del chat que se vea; sin cuadro, no se hace nada (se puede copiar).
  function usarDictado(texto) {
    const ta = zonaComponer.isConnected && zonaComponer.querySelector("textarea");
    if (!ta) { avisoBreve("Abre una conversación para añadirlo, o copia el texto."); return false; }
    ta.value = ta.value && !/\s$/.test(ta.value) ? `${ta.value} ${texto}` : ta.value + texto;
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  }

  // --- dictado por voz ------------------------------------------------------------
  // Un micro en cada cuadro de texto: tocas, hablas y vuelves a tocar. El texto aparece donde
  // estaba el cursor para revisarlo antes de enviar; nunca se envía solo. Whisper corre en el PC:
  // el audio no sale de casa. Esc para (como el botón); × descarta lo dictado.
  // En vivo: cada ~0,25 s se sube lo nuevo a `/api/voz/parcial` y el oído (el
  // de la GPU, o large-v3 si no está) escribe en el propio cuadro, que sigue siendo editable. No hay segunda
  // pasada al parar (salvo el catalán: large-v3 afina el texto, ver `afinar`): se transcribe solo lo que
  // faltaba y se puede dar a Enviar sin parar antes.
  // La lógica que no toca el DOM (dónde se escribe, el diff de lo que teclea el usuario, los cortes) está
  // en dictado-puro.js; sus umbrales, en `D.VIVO`.
  const D = window.SBN_DICTADO;
  // Con el oído de la GPU (Parakeet, ~0,1-0,4 s por pasada) se sube un trozo cada 250 ms y se
  // pide otra pasada en cuanto vuelve la anterior (mínimo 100 ms entre inicios). Medido con 10 dictados
  // de 27-65 s: 250/100 ms deja el texto a p50 0,3 s y p90 0,85 s de la voz; 300/300 ms, a 0,54 y 1,01 s.
  // Con large-v3 en CPU (1,6-3 s por pasada) las pasadas se encadenan igual: nunca hay dos a la vez.
  const VIVO_CADA_MS = 100;
  const TROZO_MS = 250; // lo que dura cada trozo del MediaRecorder
  const LOTE_PCM = 1600; // muestras de 16 kHz por trozo del camino rápido del texto en vivo (100 ms; voz-pcm.js)
  const PCM_MUDO_MS = 2000, PCM_MUDO_FIN_MS = 500; // sin nada del camino rápido en este tiempo (grabando / al parar), se da por mudo
  const LIMITE_PARCIAL_MS = 20000; // una pasada en vivo que no contesta en 20 s se corta y se reintenta
  const LIMITE_FINAL_MS = 45000;
  const LIMITE_COMPLETAR_MS = 130000; // más que lo que aguanta el túnel (100 s): si no, el cliente cortaría antes que el túnel y lo contaría como un corte
  const VENTANA_FIN_MS = 8000; // al parar, tanto se reintenta la pasada final antes de pasar a transcribir de una vez
  const ESPERA_AFINAR_MS = 10000; // Tope de espera de la pasada final de large-v3 (catalán): pasado, se queda el texto en vivo
  const VENTANA_UI_MS = 10000; // y tanto se espera con «Terminando…» antes de dejar libre el micro y guardar el dictado
  const RESYNC_MAX = 3; // veces que se vuelve a subir entera la grabación porque el PC la perdió
  const LOTE_HTTP = 200; // trozos por subida (~1 min, que un equipo lento oye de sobra en LIMITE_PARCIAL_MS): si la conexión cae en un dictado largo, no se sube entero de una vez
  // Un dictado no se corta por largo: para quien dicta, o tras SILENCIO_S sin voz. Medido en 58 dictados reales: pausas para
  // pensar de más de 10 s, 36; de más de 20 s, 12; de más de 30 s, 6 (casi todas, el micro olvidado).
  const SILENCIO_S = 30;
  const VOZ_MAX_S = 3600; // solo por si el micro se queda abierto con ruido (el PC admite algo más, `AUDIO_MAX_S`)
  const VOZ_MAX_SIN_VIVO_S = 240; // un proveedor sin texto en vivo lo transcribe todo al parar, y el túnel corta a los 100 s
  const vozPosible = () => !!(window.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  const tipoAudio = () => ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus", "audio/webm"]
    .find((t) => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) || "";
  const tactil = () => window.matchMedia && matchMedia("(pointer: coarse)").matches;
  let avisoVoz = null;
  function avisoBreve(texto, calma) {
    clearTimeout(avisoVoz); breve = null;
    aviso(texto, calma);
    if (texto) breve = { texto, calma };
    avisoVoz = setTimeout(() => { breve = null; aviso(""); }, 5000);
  }

  // Dos notas suaves al abrir el micro (suben) y al cerrarlo (bajan): se sabe si graba sin mirar. El contexto es uno, se
  // despierta con el toque que empieza el dictado y sigue despierto hasta la nota final, que puede salir sin tocar nada.
  let ctxNotas = null, dormirNotas = 0;
  function despertarNotas() {
    clearTimeout(dormirNotas);
    try {
      ctxNotas = ctxNotas || new (window.AudioContext || window.webkitAudioContext)();
      if (ctxNotas.state !== "running") ctxNotas.resume().catch(() => null);
    } catch (_) { ctxNotas = null; }
  }
  function sonarNotas(que) {
    (window.SBN_NOTAS = window.SBN_NOTAS || []).push(que);
    if (window.SBN_NOTAS.length > 50) window.SBN_NOTAS.shift();
    despertarNotas();
    if (!ctxNotas) return;
    try {
      const t0 = ctxNotas.currentTime + 0.01;
      (que === "empieza" ? [587, 880] : [880, 587]).forEach((hz, i) => {
        const o = ctxNotas.createOscillator(), v = ctxNotas.createGain(), t = t0 + i * 0.09;
        o.frequency.value = hz;
        v.gain.setValueAtTime(0, t);
        v.gain.linearRampToValueAtTime(0.09, t + 0.012); // sin chasquido al entrar ni al salir
        v.gain.exponentialRampToValueAtTime(0.0005, t + 0.16);
        o.connect(v); v.connect(ctxNotas.destination);
        o.start(t); o.stop(t + 0.17);
      });
    } catch (_) { /* sin sonido se dicta igual */ }
    if (que === "acaba") dormirLasNotas();
  }
  function dormirLasNotas() {
    clearTimeout(dormirNotas);
    dormirNotas = setTimeout(() => {
      if (S.dictando) dormirLasNotas(); // aún se está terminando de transcribir
      else if (ctxNotas) ctxNotas.suspend().catch(() => null);
    }, 1000);
  }

  // Iconos en SVG con createElementNS: en app.js no se escribe HTML.
  function iconoVoz(nombre) {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", "voz-ico");
    const trazos = {
      mic: [["rect", { x: "9", y: "3", width: "6", height: "11", rx: "3" }], ["path", { d: "M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" }]],
      parar: [["rect", { x: "7", y: "7", width: "10", height: "10", rx: "2", class: "relleno" }]],
      espera: [["path", { d: "M12 3a9 9 0 1 0 9 9" }]],
      // El cuadro del chat.
      mas: [["path", { d: "M12 5v14M5 12h14" }]],
      enviar: [["path", { d: "M12 19V5M6 11l6-6 6 6" }]],
      bajar: [["path", { d: "M12 5v14M6 13l6 6 6-6" }]],
      ajustes: [["path", { d: "M4 7h9M17 7h3M4 17h3M11 17h9" }], ["circle", { cx: "15", cy: "7", r: "2" }], ["circle", { cx: "9", cy: "17", r: "2" }]],
      // Fijar, ocultar y mostrar conversaciones.
      pin: [["path", { d: "M9 3h6l-1 7 3.5 3.5h-11L10 10 9 3z" }], ["path", { d: "M12 13.5V21" }]],
      ocultar: [["path", { d: "M3 12s3.5-6.5 9-6.5 9 6.5 9 6.5-3.5 6.5-9 6.5S3 12 3 12z" }], ["circle", { cx: "12", cy: "12", r: "2.5" }], ["path", { d: "M4 4l16 16" }]],
      editar: [["path", { d: "M4 20h4L19 9l-4-4L4 16v4z" }], ["path", { d: "M13.5 6.5l4 4" }]],
      mostrar: [["path", { d: "M3 12s3.5-6.5 9-6.5 9 6.5 9 6.5-3.5 6.5-9 6.5S3 12 3 12z" }], ["circle", { cx: "12", cy: "12", r: "2.5" }]],
      // El mapa de subagentes: la conversación arriba y sus subagentes colgando.
      agentes: [["rect", { x: "3", y: "3", width: "7", height: "5", rx: "1" }], ["rect", { x: "14", y: "10", width: "7", height: "5", rx: "1" }], ["rect", { x: "14", y: "17", width: "7", height: "4", rx: "1" }], ["path", { d: "M6.5 8v11H14M6.5 12.5H14" }]],
      cerrar: [["path", { d: "M6 6l12 12M18 6L6 18" }]],
      skill: [["path", { d: "M13 3L5 13.5h6L10 21l8-10.5h-6L13 3z" }]],
    }[nombre];
    for (const [tag, attrs] of trazos) {
      const el = document.createElementNS(NS, tag);
      for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
      svg.append(el);
    }
    return svg;
  }

  // `sesion`: la conversación de la que salen los nombres que el dictado tiene que escribir bien (o una función que la da al empezar).
  // `o.suelto`: quien lo pide guarda el borrador solo y reutiliza este mismo cuadro al volver (el chat y el de un plugin);
  // así, el dictado que ya paró y espera al PC no frena el repintado y se puede cambiar de vista.
  let cortarElOtro = null; // el `cortar` del último cuadro que abrió micro: nunca graban dos a la vez
  function dictado(ta, sesion, o) {
    const suelto = !!(o && o.suelto);
    const btn = h("button", { type: "button", class: "voz-btn", "aria-label": "Dictar", title: "Dictar" }, iconoVoz("mic"));
    const cancelar = h("button", { type: "button", class: "voz-x", "aria-label": "Descartar el dictado", title: "Descartar el dictado", hidden: true }, "×");
    // Sin role="status": cambia cada segundo y un lector de pantalla lo leería sin parar. El estado
    // ya lo dice el aria-label del botón.
    const reloj = h("span", { class: "voz-reloj", "aria-hidden": "true", hidden: true });
    const caja = h("div", { class: "voz-caja", "data-voz": "reposo" }, h("div", { class: "voz-texto" }, ta), vozPosible() ? h("div", { class: "voz-ctl" }, reloj, cancelar, btn) : null);
    const nada = { caja, activo: () => false, vivo: () => false, soltar: () => {}, acabar: () => Promise.resolve(true), terminado: () => Promise.resolve(),
      pausar: () => {}, reanudar: () => {}, descartar: () => {}, analizador: () => null };
    if (!vozPosible()) return { ...nada, cortar: () => {}, empezar: () => avisoBreve("Este navegador no deja grabar audio.") };
    caja.classList.add("con-voz");

    // `g`: la grabación en curso, con todo lo suyo (micro, recorder, trozos, relojes). Cada una
    // es un objeto aparte: una que acaba tarde no pisa a la siguiente. `x.r` es el trozo [ini, fin)
    // del cuadro que aún puede cambiar (lo último que se oyó); lo de antes ya es texto normal.
    let estado = "reposo", g = null;
    // La petición de micro en curso (`cortar` la anula): si la pista llega tarde, se suelta sin grabar.
    let pedido = 0, abriendo = null;
    const soltarPedido = (f, pre) => { if (f) for (const t of f.getTracks()) t.stop(); if (pre) pre.ctx.close().catch(() => null); };
    // Los dictados que ya pararon pero esperan al PC (sin conexión): siguen escribiendo en este cuadro cuando llegue
    // su texto, así que también siguen lo que el usuario teclea.
    const enFondo = new Set();
    const vivas = () => (g ? [g, ...enFondo] : [...enFondo]);
    // El cursor se toma al empezar: al tocar el micro el cuadro pierde el foco.
    let tocado = false, propio = false, previo = ta.value;
    for (const ev of ["focus", "keyup", "pointerup", "select"]) ta.addEventListener(ev, () => { tocado = true; });

    function ponerEstado(e) {
      estado = e;
      caja.dataset.voz = e;
      btn.replaceChildren(iconoVoz(e === "grabando" ? "parar" : e === "reposo" ? "mic" : "espera"));
      btn.setAttribute("aria-label", e === "grabando" ? "Parar el dictado" : e === "transcribiendo" ? "Terminando el dictado" : e === "pidiendo" ? "Abriendo el micro" : "Dictar");
      btn.disabled = e === "transcribiendo" || e === "pidiendo";
      cancelar.hidden = e !== "grabando";
      reloj.hidden = e === "reposo" || e === "pidiendo";
      if (e !== "grabando") delete caja.dataset.pausa;
    }
    // En pausa el micro sigue abierto pero apagado (`enabled`): no se graba, no se envía audio y el reloj no corre.
    const transcurrido = (x, hasta) => hasta - x.t0 - x.pausaMs - (x.pausado ? hasta - x.pausaDe : 0);
    function pausar() {
      const x = g;
      if (estado !== "grabando" || !x || x.pausado) return;
      try { x.rec.pause(); } catch (_) { return; }
      x.pausado = true; x.pausaDe = Date.now();
      for (const t of x.flujo.getTracks()) t.enabled = false;
      caja.style.removeProperty("--nivel");
      caja.dataset.pausa = "1";
    }
    function reanudar() {
      const x = g;
      if (estado !== "grabando" || !x || !x.pausado) return;
      try { x.rec.resume(); } catch (_) { return; }
      x.pausaMs += Date.now() - x.pausaDe; x.pausado = false;
      for (const t of x.flujo.getTracks()) t.enabled = true;
      delete caja.dataset.pausa;
    }
    // Idempotente: suelta el micro, el aro y el reloj de una grabación (se llama al parar y al acabar).
    function soltarMicro(x) {
      clearInterval(x.tic);
      cancelAnimationFrame(x.anim);
      caja.style.removeProperty("--nivel");
      if (x.flujo) for (const t of x.flujo.getTracks()) t.stop();
      if (x.ctx && x.pcmNodo && !x.pcmVaciando) {
        // Lo que queda por entregar el camino rápido (< 100 ms) sale antes de cerrar el contexto.
        x.pcmVaciando = true;
        const ctx = x.ctx, cerrar = () => ctx.close().catch(() => null);
        x.pcmListo.then(cerrar);
        setTimeout(cerrar, 500);
        try { x.pcmNodo.port.postMessage("vaciar"); } catch (_) { cerrar(); }
      } else if (x.ctx && !x.pcmNodo) x.ctx.close().catch(() => null);
      x.flujo = null; x.ctx = null;
      soltarPantalla(x);
    }
    // Pantalla activa mientras se dicta: en el móvil se ve el texto según llega y no se apaga ni bloquea.
    // El navegador suelta el permiso solo al ocultar la pestaña; mientras se graba se vuelve a pedir al volver.
    async function mantenerPantalla(x) {
      if (!navigator.wakeLock || x.pantalla || x.pidiendoPantalla || document.visibilityState !== "visible") return;
      x.pidiendoPantalla = true;
      try {
        const w = await navigator.wakeLock.request("screen");
        if (x.flujo) x.pantalla = w; else w.release().catch(() => null); // ya se paró mientras se pedía
      } catch (_) { /* sin permiso o sin soporte: se dicta igual */ }
      finally { x.pidiendoPantalla = false; }
    }
    function soltarPantalla(x) {
      if (x.alVolver) document.removeEventListener("visibilitychange", x.alVolver);
      x.alVolver = null;
      const w = x.pantalla;
      x.pantalla = null;
      if (w) w.release().catch(() => null);
    }
    function ponerPantalla(x) {
      x.alVolver = () => { if (document.visibilityState === "visible") { x.pantalla = null; mantenerPantalla(x); } };
      document.addEventListener("visibilitychange", x.alVolver); // solo mientras se graba: se quita en soltarPantalla
      mantenerPantalla(x);
    }

    // --- el texto va al cuadro según llega ---
    // El trozo vivo se escribe con D.volcarEn (cursor incluido); aquí solo lo que es del DOM.
    function volcar(x, fijo, prov) {
      const w = escribir(x, x.r, fijo, prov);
      x.r.ini = w.ini; x.r.fin = w.fin;
      x.letras += fijo.length; x.prov = prov;
    }
    function escribir(x, r, fijo, prov) {
      const enFoco = document.activeElement === ta;
      const w = D.volcarEn(ta, r, fijo, prov);
      if (w.cambio) {
        // Sin foco el cursor también se coloca; si el navegador se lo da al cuadro por ello, se le quita.
        if (!enFoco && document.activeElement === ta) ta.blur();
        propio = true;
        try { ta.dispatchEvent(new Event("input", { bubbles: true })); } // guarda el borrador y crece
        finally { propio = false; }
        if ((!enFoco || ta.selectionEnd >= ta.value.length - 1) && w.finAntes + w.d >= ta.value.length - 1) ta.scrollTop = ta.scrollHeight; // dictando al final, se ve lo último
      }
      // Otro dictado con su trozo más allá de lo escrito se corre lo que creció o menguó este.
      if (w.d) for (const o of vivas()) if (o !== x && o.r && o.r.ini >= w.finAntes) { o.r.ini += w.d; o.r.fin += w.d; if (o.ini0 >= w.finAntes) o.ini0 += w.d; else o.tocado = true; }
      previo = ta.value;
      return w;
    }
    // Lo que el PC ya ha vuelto a oír con más contexto sustituye a lo escrito de ese tramo mientras se sigue hablando,
    // en vez de cambiar todo de golpe al parar. Un trozo espera a que lo suyo esté fijado. Si el usuario ha tocado lo
    // dictado, o el cuadro no dice lo que se escribió, no se cambia nada.
    function repasar(x) {
      const v = x.vivo;
      // Fijado: el corte de la web ya lo pasa, o lo que queda entre los dos es solo pausa (no siempre cortan en el mismo punto).
      const suelta = (t) => [...(v.provVisto || []), ...((v.ultima && v.ultima.pal) || [])].some((w) => (w.ini + w.fin) / 2 < t.fin);
      const fijado = (t) => t.fin <= v.desde + 0.05 || (v.cubierto >= t.fin && !suelta(t));
      while (x.repasos.length && fijado(x.repasos[0])) {
        if (x.descartar || x.tocado || x.componiendo) return;
        const t = x.repasos[0], c = D.repasarFijas(x.fijas, t), escrito = ta.value.slice(x.ini0, x.r.ini);
        if (!c || escrito.trim() !== x.fijas.map((w) => w.texto).join(" ")) { x.repasos.shift(); continue; }
        const base = x.ini0 + escrito.length - escrito.trimStart().length, r = { ini: base + c.ini, fin: base + c.fin };
        // Con el cursor o la selección dentro del tramo, espera: quizá lo va a corregir. Fuera, se queda en su palabra.
        if (ta.selectionStart < r.fin && ta.selectionEnd > r.ini) return;
        x.repasos.shift();
        x.fijas = c.fijas;
        const w = escribir(x, r, t.texto, "");
        x.r.ini += w.d; x.r.fin += w.d;
      }
    }
    // El usuario escribe mientras dicta: si toca lo último que se oyó, eso ya es suyo y el dictado sigue
    // detrás de lo que escribió; si escribe antes, el trozo vivo se desplaza.
    function editadoPorElUsuario(x, a, b) {
      if (!x || x.cerrada || !x.r) return; // también en «Terminando…»: la pasada final escribe después
      x.editado = true;
      // Si el usuario toca lo dictado, la pasada final de large-v3 no lo sustituye.
      if (D.editaDentro(a, b, x.ini0, x.r.fin)) x.tocado = true;
      const e = D.diffInput(a, b, x.r);
      if (e.accion === "desplazar") { x.r.ini += e.d; x.r.fin += e.d; if (!x.tocado) x.ini0 += e.d; return; }
      if (e.accion === "ignorar") return;
      x.tocado = true;
      x.r = { ini: e.pos, fin: e.pos }; x.letras += x.prov.length; x.prov = "";
      const v = x.vivo;
      // Lo oído hasta ahora ya es suyo: se sigue desde la pausa que hubo detrás, si la hubo
      // (empezar a media palabra hace que Whisper se invente), y si no, desde donde llegó la pasada.
      const u = v.ultima, ult = u && u.pal.length ? u.pal[u.pal.length - 1].fin : v.desde;
      const pa = u ? u.pausas.find((q) => q.fin > ult + 0.05) : null;
      const corte = pa ? Math.max(ult, pa.ini) + Math.min(0.3, (pa.fin - Math.max(ult, pa.ini)) / 2) : v.cubierto;
      v.hipotesis = []; v.hipotesisT = null; v.ultima = null; v.versiones = []; v.provVisto = null; v.provCandidato = null; v.provRetenidoT = null;
      v.gen++; // la respuesta que esté en camino ya no vale: escribiría sobre lo del usuario
      v.desde = Math.max(v.desde, Math.min(corte, v.cubierto));
    }
    ta.addEventListener("input", () => {
      if (propio) return;
      const a = previo, b = ta.value;
      previo = b;
      for (const x of vivas()) editadoPorElUsuario(x, a, b);
    });
    ta.addEventListener("compositionstart", () => { if (g) g.componiendo = true; });
    ta.addEventListener("compositionend", () => { if (g) g.componiendo = false; });
    ta.addEventListener("blur", () => { if (g) g.componiendo = false; });

    // Una pasada a la vez y solo lo nuevo: `parte` cuenta los envíos y `enviados` los trozos
    // subidos. La última (`final`) espera a la que esté en camino y lo fija todo.
    // Si el PC no contesta (se reinicia, sin Internet) el trozo se reenvía con espera creciente: el texto en vivo
    // no se da por perdido. El servidor admite reenviar la misma `parte` sin duplicar el audio, y si perdió
    // la grabación (se reinició) la web la vuelve a subir entera. Solo un rechazo definitivo (4xx) o un proveedor sin
    // texto en vivo (428/501) lo apaga; entonces, al parar, se transcribe lo que falte de una vez.
    async function pedirParcial(x, final) {
      const v = x.vivo;
      if (v.ws && !v.ws.fallo) return pedirContinua(x, final);
      if (final) { while (v.enVuelo) await v.enVuelo; }
      else if (v.enVuelo || x.trozos.length <= v.enviados || Date.now() - v.ultimo < VIVO_CADA_MS || Date.now() < v.hastaOtra) return;
      if (v.roto) return;
      v.ultimo = Date.now();
      const nuevos = x.trozos.slice(v.enviados, v.enviados + (window.SBN_LOTE_HTTP || LOTE_HTTP)), desde = v.desde, gen = v.gen;
      const faltan = v.enviados + nuevos.length < x.trozos.length; // la final es la última subida: lo sigue `pasadaFinal`
      final = final && !faltan;
      const qs = new URLSearchParams({ id: x.id, parte: String(v.parte), desde: String(desde) });
      if (v.idioma) qs.set("idioma", v.idioma);
      if (final) qs.set("fin", "1");
      // Lo que midió el navegador en la pasada anterior viaja en esta, y el núcleo lo deja en su log.
      if (v.metrica) { qs.set("nav", D.paramNav(v.metrica)); v.metrica = null; }
      const tEnvio = performance.now();
      v.enVuelo = (async () => {
        try {
          const r = await api(`/api/voz/parcial?${qs}`, { metodo: "POST", bruto: new Blob(nuevos, { type: x.rec.mimeType || tipoAudio() || "audio/webm" }), limiteMs: final ? LIMITE_FINAL_MS : LIMITE_PARCIAL_MS });
          const tResp = performance.now();
          v.fallos = 0; x.fallando = false;
          v.enviados += nuevos.length; v.parte++;
          if (!faltan && v.parte > 20) v.resync = 0; // ya al día: un dictado largo puede pasar por varios reinicios del PC
          // La pasada final no escribe en plena composición del IME: espera a que acabe (o a 4 s) y
          // vuelve a mirar si el usuario tocó el trozo mientras tanto.
          if (final && x.componiendo) await D.esperarSin(x, "componiendo");
          if (x.descartar || gen !== v.gen || (x.componiendo && !final)) return; // se repite en la siguiente
          if (faltan && ((r && r.segundos) || 0) <= desde) return; // aún se vuelve a subir lo que ya tenía texto
          aplicar(x, r || {}, desde, final);
          medirPasada(x, r || {}, desde, tEnvio, tResp);
        } catch (e) {
          if (x.descartar) return;
          if (D.falloParcial(v, e.status, Date.now(), COLA, RESYNC_MAX) === "reintentar") x.fallando = true;
        }
      })();
      try { await v.enVuelo; } finally { v.enVuelo = null; }
    }
    // Lo que tarda de verdad el texto, medido donde se ve. Cada trozo lleva su hora al salir del
    // MediaRecorder (`x.marcas`), y cada pasada, cuándo se envió, cuándo volvió y cuándo se pintó. El retraso
    // es el de la última palabra de la pasada si es nueva: hora de pintarla menos hora a la que acabó de
    // decirse (sin la corrección de ~0,35 s del fin de palabra de Parakeet). Queda en `window.SBN_METRICAS`
    // y se manda al núcleo en la pasada siguiente (`nav`).
    // `k`: el último trozo que cubre la pasada; `parte`: su número; `via`: cómo viajó.
    function medirPasada(x, r, desde, tEnvio, tResp, k = x.vivo.enviados - 1, parte = x.vivo.parte - 1, via = "http") {
      const v = x.vivo, tPint = performance.now();
      const pal = r.palabras || [];
      const marcas = via === "ws" && x.tRecPcm ? x.marcasPcm : x.marcas, tRec = via === "ws" && x.tRecPcm ? x.tRecPcm : x.tRec;
      const m = { parte, via, formato: marcas === x.marcasPcm ? "pcm16" : "webm", ventana: Math.max(0, (r.segundos || 0) - desde), rtt: tResp - tEnvio, pintar: tPint - tResp,
        cada: k >= 3 && marcas[k] !== undefined && marcas[k - 3] !== undefined ? (marcas[k] - marcas[k - 3]) / 3 : null, retraso: null };
      // De la ida y vuelta, lo que el núcleo dice haber esperado y tardado, y lo que queda (red y cola del navegador).
      const sv = r.servidor;
      if (sv) { m.cola = sv.cola; m.pasada = sv.pasada; m.red = D.redDe(m.rtt, sv.cola, sv.pasada); }
      m.retraso = D.retrasoNuevo(v, pal.length ? pal[pal.length - 1].fin : null, (tPint - tRec) / 1000);
      v.metrica = m;
      const lista = (window.SBN_METRICAS = window.SBN_METRICAS || []);
      lista.push({ id: x.id, ...m });
      if (lista.length > 3000) lista.splice(0, lista.length - 3000);
    }
    // --- texto en vivo por una conexión continua (voz-continua.js y voz_ws.py) ---
    // Cada trozo sale hacia el núcleo en cuanto lo suelta el MediaRecorder y el núcleo hace la pasada siguiente en cuanto
    // acaba la anterior: no hay ida y vuelta entre pasada y pasada. Las respuestas llegan solas (`resultadoContinuo`).
    // Si la conexión no abre o se cae, se sigue con el HTTP de siempre (`aHttp`): la grabación entera se vuelve a subir.
    // El camino rápido: un AudioWorklet saca el PCM del micro en trozos de 100 ms, sin esperar a los de 300 ms del
    // MediaRecorder ni obligar al núcleo a decodificarlos. Si el navegador no tiene AudioWorklet o el módulo no carga a
    // tiempo, el texto en vivo sigue con los trozos del MediaRecorder (también por la conexión continua).
    function prepararPcm() {
      const V = window.SBN_VOZ_CONTINUA;
      if (!V || !V.posible() || !window.AudioWorkletNode || !S.csrf || window.SBN_SIN_PCM) return null; // SBN_SIN_PCM: para comparar con los trozos del MediaRecorder
      try {
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        if (!ctx.audioWorklet) { ctx.close().catch(() => null); return null; }
        if (ctx.state === "suspended") ctx.resume().catch(() => null);
        return { ctx, modulo: ctx.audioWorklet.addModule("/static/voz-pcm.js").then(() => true, () => false) };
      } catch (_) { return null; }
    }
    async function iniciarPcm(x, pre) {
      if (!pre || !x.flujo) return;
      if (!(await Promise.race([pre.modulo, dormir(250).then(() => false)])) || !x.flujo) return;
      try {
        const nodo = new AudioWorkletNode(pre.ctx, "sbn-pcm", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], processorOptions: { lote: LOTE_PCM } });
        const mudo = pre.ctx.createGain(); // sin salida a destino, el navegador no procesa el nodo
        mudo.gain.value = 0;
        pre.ctx.createMediaStreamSource(x.flujo).connect(nodo);
        nodo.connect(mudo); mudo.connect(pre.ctx.destination);
        x.pcm = []; x.marcasPcm = []; x.tRecPcm = 0;
        x.pcmListo = new Promise((res) => { x.pcmFin = res; });
        nodo.port.onmessage = (ev) => {
          const { pcm, fin } = ev.data, t = performance.now();
          if (pcm.byteLength) x.pcmVisto = Date.now();
          if (pcm.byteLength && x.vivo.pcm && !x.pausado) { // si se sigue por HTTP, el PCM ya no se usa
            if (!x.tRecPcm) x.tRecPcm = t - LOTE_PCM / 16; // el primer trozo se captó 100 ms antes de llegar
            x.marcasPcm[x.pcm.length] = t;
            x.pcm.push(pcm);
          }
          if (fin) x.pcmFin();
          if (x.vivo.ws) enviarContinua(x);
        };
        x.pcmNodo = nodo;
        x.vivo.pcm = true;
      } catch (_) { /* sin camino rápido: el MediaRecorder */ }
    }
    // El navegador puede parar el AudioContext (un error de su salida de sonido) y el camino rápido deja de entregar sin
    // avisar. El MediaRecorder sigue grabando: se sigue con lo suyo, desde el principio, por HTTP.
    function siPcmMudo(x, hasta, limiteMs) {
      if (x.vivo.pcm && x.vivo.ws && hasta - x.pcmVisto > limiteMs) aHttp(x);
    }
    function abrirContinua(x) {
      const V = window.SBN_VOZ_CONTINUA;
      if (!V || !V.posible() || x.vivo.roto || !S.csrf) return;
      x.vivo.ws = V.abrir({ csrf: S.csrf, id: x.id, formato: x.vivo.pcm ? "pcm16" : "webm", alResultado: (m, ahora) => resultadoContinuo(x, m, ahora), alFallo: () => aHttp(x) });
    }
    function aHttp(x) {
      const v = x.vivo, c = v.ws;
      if (!c) return;
      v.ws = null;
      v.pcm = false;
      c.cerrar();
      if (v.finalHecha || x.cerrada) return;
      v.enviados = 0; v.parte = 0; v.ultimo = 0; v.hastaOtra = 0; // el HTTP empieza por la parte 0
    }
    // Manda los trozos que faltan y, si cambió, lo que la web sabe (desde dónde le falta texto, generación, idioma) y la métrica anterior.
    function enviarContinua(x) {
      const v = x.vivo, c = v.ws;
      if (!c || c.fallo) return;
      const audio = v.pcm ? x.pcm : x.trozos; // el camino rápido manda PCM; si no hay, los trozos del MediaRecorder
      // El PCM enviado se suelta (una hora son 115 MB): si la conexión cae, se sigue con los trozos del MediaRecorder.
      while (c.enviados < audio.length) { const k = c.enviados; c.enviar(audio[k]); if (v.pcm) audio[k] = null; }
      const est = JSON.stringify([v.desde, v.gen, v.idioma || null]);
      if (est === v.estEnviado && !v.metrica) return;
      v.estEnviado = est;
      const msg = { t: "est", desde: v.desde, gen: v.gen, idioma: v.idioma || null };
      if (v.metrica) { msg.nav = D.paramNav(v.metrica); v.metrica = null; }
      c.texto(msg);
    }
    async function pedirContinua(x, final) {
      const v = x.vivo, c = v.ws;
      if (v.roto) return;
      if (final && x.pcmListo) await Promise.race([x.pcmListo, dormir(600)]); // lo último del camino rápido, antes de pedir la final
      if (final) siPcmMudo(x, x.pararEn || Date.now(), PCM_MUDO_FIN_MS);
      if (v.ws !== c) return pedirParcial(x, final);
      enviarContinua(x);
      if (!final) return;
      let ok = false;
      v.enVuelo = (async () => { try { await c.finalizar(LIMITE_FINAL_MS); ok = true; } catch (_) { /* sigue por HTTP */ } })();
      try { await v.enVuelo; } finally { v.enVuelo = null; }
      if (ok) { v.ws = null; c.cerrar(); return; }
      aHttp(x);
      await pedirParcial(x, true);
    }
    async function resultadoContinuo(x, m, ahora) {
      const v = x.vivo, c = v.ws;
      if (!c || c.fallo) return;
      // Igual que por HTTP: la pasada final no escribe en plena composición del IME, y una respuesta que ya no vale
      // (el usuario tocó el trozo mientras tanto: otra generación) se descarta; la siguiente pasada cubre lo mismo.
      if (m.final && x.componiendo) await D.esperarSin(x, "componiendo");
      if (x.descartar || m.gen !== v.gen || (x.componiendo && !m.final)) return;
      v.fallos = 0; x.fallando = false;
      // La pasada pudo empezar antes de que le llegara el último `desde`: lo que ya se fijó no se repite.
      let r = m.r || {};
      if (v.desde > m.desde + 0.001) r = D.recortarDesde(r, v.desde);
      r = { ...r, servidor: { cola: m.cola, pasada: m.pasada } };
      const desde = Math.max(v.desde, m.desde);
      aplicar(x, r, desde, m.final);
      medirPasada(x, r, desde, c.envios[m.n - 1] ?? ahora, ahora, m.n - 1, m.parte, "ws");
      enviarContinua(x); // el `desde` nuevo, ya
    }
    // La pasada final con reintentos mientras el PC no conteste, hasta `VENTANA_FIN_MS`; si sigue sin contestar, el
    // llamador sigue con `completar`, que no se rinde (el audio está guardado en el móvil).
    async function pasadaFinal(x) {
      const v = x.vivo, t0 = Date.now();
      for (;;) {
        v.hastaOtra = 0;
        const antes = v.resync;
        await pedirParcial(x, true);
        if (v.resync > antes && !v.roto && !x.descartar) continue; // el PC había perdido la grabación: otra vez, ya entera
        if (!v.fallos && !v.roto && !v.finalHecha && !x.descartar && v.enviados < x.trozos.length) continue; // queda por subir
        if (!v.fallos || v.roto || v.finalHecha || x.descartar || Date.now() - t0 >= VENTANA_FIN_MS) return;
        await dormir(COLA.espera(v.fallos - 1));
      }
    }
    // Qué palabras dejan de cambiar y dónde se corta: D.planAplicar (LocalAgreement, como
    // whisper_streaming). El audio se corta solo dentro de una pausa que oyó el VAD: si una pasada
    // empieza a media palabra, Whisper se inventa o repite palabras. Así la pasada siguiente es
    // corta y empieza en silencio.
    function aplicar(x, r, desde, final) {
      // Un dictado ya terminado no vuelve a escribir: una respuesta que llega tarde pisaría lo que la persona puso después.
      if (x.cerrada) return;
      const v = x.vivo;
      x.repasos.push(...(r.repaso || []));
      const antes = ta.value.slice(Math.max(0, x.r.ini - 200), x.r.ini);
      const pl = D.planAplicar({ r, desde, final, antes, letras: x.letras, idioma: v.idioma, hipotesis: v.hipotesis });
      v.oidoHasta = pl.dur;
      v.finVoz = Math.max(v.finVoz, D.finVoz(r, desde));
      v.idioma = pl.idioma;
      v.idiomaOido = r.idioma || v.idiomaOido;
      // Al final, si large-v3 no oye nada en lo que ya se veía, se queda lo que se veía.
      if (final) v.finalHecha = true;
      if (final && !pl.pal.length) { v.desde = pl.dur; volcar(x, x.prov, ""); return; }
      fijar(x, pl.pal, pl.pausas, pl.dur, desde, pl.c);
    }
    // Escribe lo fijado y lo provisional y mueve `desde` al corte. Guarda lo que queda de la pasada
    // para compararlo con la siguiente y para cerrar al parar.
    function fijar(x, pal, pausas, dur, desde, c) {
      const v = x.vivo, n = c ? c[0] : 0;
      if (window.SBN_TRAZA) window.SBN_TRAZA.push({ t: Math.round(performance.now() - x.tRec), desde, dur, c, pal: pal.map((w) => `${w.texto}@${w.ini}-${w.fin}`).join(" "), pausas: pausas.length });
      if (c) v.desde = Math.max(desde, c[1]);
      v.cubierto = dur;
      // Lo que se fija lleva también lo que las últimas pasadas oyeron y esta no (el oído parpadea).
      const fijas = c ? D.completarCon(pal, n, c[1], v.versiones) : [];
      v.versiones = c ? [] : [...(v.versiones || []), pal].slice(-D.VIVO.RESCATE_PASADAS);
      const resto = pal.slice(n);
      if (D.guardarHipotesis(v, performance.now(), !!c)) v.hipotesis = resto.map((w) => D.normal(w.texto));
      v.ultima = { pal: resto, pausas: pausas.filter((pa) => pa.fin > v.desde), dur };
      // Lo provisional no baila: una corrección de lo que ya se ve espera a que dos pasadas la confirmen.
      const visto = D.estabilizarProv(v, resto, performance.now(), !!c);
      if (pal.length || c) volcar(x, fijas.map((w) => w.texto).join(" "), visto.map((w) => w.texto).join(" "));
      x.fijas.push(...fijas);
      repasar(x);
    }
    // Al parar, lo que la última pasada oyó antes de una pausa ya no va a cambiar: se fija sin
    // repasarlo, y la pasada final empieza en esa pausa (si después solo hubo silencio, tarda nada).
    function cerrarCola(x) {
      const v = x.vivo, u = v.ultima;
      if (x.descartar || !u || !u.pal.length || x.componiendo) return; // lo descartado no vuelve al cuadro
      const c = D.corteEn(u.pal, u.pausas, u.pal.length, u.dur, v.desde, D.VIVO.COLA_S);
      if (c) fijar(x, u.pal, u.pausas, u.dur, v.desde, c);
    }
    // Pasada final: con la frase entera se oye mejor que en vivo. Mientras se habla, el PC transcribe en segundo plano
    // cada trozo cerrado por una pausa; al parar, aquí se pide el texto de todo el dictado y sustituye al que se veía. El
    // texto en vivo ya está en pantalla (y se puede dar a Enviar, que espera a esto): si el PC no contesta en
    // ESPERA_AFINAR_MS, falla, el usuario tocó lo dictado o lo que había en el cuadro ya no es lo mismo, se queda lo que
    // se veía. Solo en los idiomas que dice `/api/voz/preparar`. Un dictado corto acaba sin idioma fijado: vale el último oído.
    async function afinar(x) {
      const v = x.vivo;
      if (x.descartar || x.tocado || !(v.refinar || []).includes(v.idioma || v.idiomaOido)) return;
      const viva = ta.value.slice(x.ini0, x.r.fin);
      if (!viva.trim()) return;
      if (!x.enFondo) reloj.textContent = "Afinando el texto…";
      let r = null;
      try {
        r = await Promise.race([api(`/api/voz/final?id=${encodeURIComponent(x.id)}`, { metodo: "POST", limiteMs: ESPERA_AFINAR_MS }), dormir(ESPERA_AFINAR_MS).then(() => null)]);
      } catch (_) { return; }
      const texto = r && typeof r.texto === "string" ? r.texto.trim() : "";
      if (!texto || x.descartar || x.tocado) return;
      await D.esperarSin(x, "componiendo");
      // ¿Sigue ahí lo que se iba a sustituir? El usuario pudo escribir, borrar o enviar mientras tanto.
      if (x.descartar || x.tocado || ta.value.slice(x.ini0, x.r.fin) !== viva) return;
      if (!D.refinadoValido(viva, texto) || viva.trim() === texto) return; // también si solo cambian comas o mayúsculas
      x.r = { ini: x.ini0, fin: x.r.fin };
      volcar(x, texto, "");
    }
    // Si el texto en vivo falló, lo que falta (desde `desde`) se transcribe de una vez, como antes. Si el PC no
    // contesta, se reintenta con espera creciente mientras la página esté abierta, con el audio guardado en el móvil:
    // un corte nunca lo borra (tampoco un proveedor sin elegir o que falla).
    async function completar(x) {
      const v = x.vivo;
      if (!x.enFondo) reloj.textContent = "Transcribiendo…";
      const sinIme = () => D.esperarSin(x, "componiendo");
      const transcribir = (desde) => {
        const blob = new Blob(x.trozos, { type: x.rec.mimeType || tipoAudio() || "audio/webm" });
        return api(`/api/voz/transcribir?id=${encodeURIComponent(x.id)}&desde=${desde}`, { metodo: "POST", bruto: blob, limiteMs: LIMITE_COMPLETAR_MS });
      };
      let lentos = 0, e500 = 0, bajadas = 0;
      for (let n = 0; ; n++) {
        try {
          // Si el usuario toca el trozo mientras se transcribe, la respuesta ya no vale (duplicaría lo que
          // ahora es suyo) y se pide otra vez desde donde sigue.
          const t = await D.transcribirFalta(v, transcribir, sinIme);
          x.fallando = false;
          if (!x.descartar && t.vigente) volcar(x, (t.r && t.r.texto) || x.prov, "");
          olvidarAudio(x); // el PC lo confirmó: ya no hace falta guardarlo
          return;
        } catch (e) {
          if (x.descartar) return;
          // El PC no contesta (reinicio, sin Internet): el audio sigue guardado y se vuelve a intentar.
          // Una transcripción que el PC no acaba (corte nuestro por tiempo) se repite pocas veces: cada intento sube el audio entero.
          if (e.limitado && ++lentos < COLA.MAX_LENTOS) { x.fallando = true; await dormir(COLA.espera(n)); if (x.descartar) return; continue; }
          if (!e.limitado && COLA.reintentable(e.status, { tipo: "audio" }) && e.status !== 524 && (e.status !== 500 || ++e500 < COLA.MAX_500)) {
            x.fallando = true;
            if (!x.enFondo) reloj.textContent = "Esperando al PC…";
            await dormir(COLA.espera(n));
            if (x.descartar) return;
            continue;
          }
          // La primera vez, el modelo aún se está bajando: el dictado pasa a segundo plano y se transcribe solo.
          let elegir = e.status === 428, porque = e.message;
          if (window.SBVOZ && e.status === 501) {
            const q = await window.SBVOZ.esperarModelo((pct) => { x.fallando = true; x.bajando = pct; if (x.enFondo) pintarPend(); }, () => x.descartar);
            x.bajando = null;
            if (x.descartar) return;
            if (q.que === "listo" && ++bajadas < 3) continue;
            elegir = q.que === "elegir";
            porque = q.error || porque;
          }
          // Sin proveedor elegido (428) o con uno que falla (clave caducada, sin red del servicio…): la
          // tarjeta pregunta con el audio esperando; un error nunca lo borra.
          // Un cuadro `sinPregunta` (la hoja del micrófono) no enseña proveedores ni modelos, y su fallo lo cuenta él
          // (`alAcabar`): aquí ni tarjeta ni aviso flotante, que lo taparía.
          const callado = !!(o && o.sinPregunta);
          if (window.SBVOZ && elegir && !callado) {
            reloj.textContent = "Esperando tu elección…";
            btn.replaceChildren(iconoVoz("mic")); // sin el círculo de espera: la onda de la tarjeta ya cuenta la espera
            const dur = Math.max(1, Math.round(transcurrido(x, x.pararEn || Date.now()) / 1000));
            const r = await window.SBVOZ.pedir({ caja, dur, niveles: x.niveles, transcribir: () => transcribir(v.desde), error: e.status === 501 ? `${e.message} Tu audio sigue aquí.` : "" });
            if (r === undefined) { x.fallo = true; x.motivo = "no se pudo preguntar cómo transcribir"; avisoBreve("No se pudo preguntar cómo transcribir. Inténtalo otra vez."); }
            else { olvidarAudio(x); volcar(x, (r && r.texto) || x.prov, ""); }
            return;
          }
          // Un fallo que no se arregla reintentando: lo dictado queda guardado en el móvil y se ofrece al volver a abrir.
          x.fallo = true;
          x.motivo = e.status === 524 ? "el PC tardó demasiado en contestar" : callado ? (e.status === 428 ? "falta activar la voz" : "la voz ha fallado") : porque || e.message;
          if (e.status === 524) avisoBreve("El PC tardó demasiado en transcribir: dicta en trozos más cortos.");
          else if (e.status !== 401 && !callado) avisoBreve(porque || "No se pudo transcribir.");
          await sinIme();
          if (!x.descartar) volcar(x, x.prov, "");
          return;
        }
      }
    }

    function medirNivel(x) {
      // El aro del botón late con la voz: así se ve que el micro te está oyendo.
      try {
        x.ctx = x.ctx || new (window.AudioContext || window.webkitAudioContext)();
        if (x.ctx.state === "suspended") x.ctx.resume().catch(() => null); // Safari lo crea parado
        const an = x.ctx.createAnalyser();
        an.fftSize = 512;
        x.ctx.createMediaStreamSource(x.flujo).connect(an);
        const buf = new Uint8Array(an.fftSize);
        x.an = an; // quien dibuja su propia onda (el panel del micrófono) lee de aquí
        const paso = () => {
          if (!x.flujo) return;
          if (x.pausado) { x.anim = requestAnimationFrame(paso); return; }
          an.getByteTimeDomainData(buf);
          let pico = 0;
          for (const v of buf) pico = Math.max(pico, Math.abs(v - 128));
          const nivel = Math.min(1, pico / 64);
          caja.style.setProperty("--nivel", nivel.toFixed(2));
          if (Date.now() - x.ultimoNivel >= 100) { x.ultimoNivel = Date.now(); x.niveles.push(nivel); } // la onda de la tarjeta de voz
          x.anim = requestAnimationFrame(paso);
        };
        paso();
      } catch (_) { /* sin AudioContext: graba igual, sin aro */ }
    }
    // `o.soloVisible`: este cuadro no abre el micro con la app oculta, llegue por donde llegue la petición.
    const oculta = () => !!(o && o.soloVisible) && document.visibilityState === "hidden";
    async function empezar() {
      if (estado !== "reposo" || oculta()) return;
      ponerEstado("pidiendo"); // antes del await: un doble toque no abre dos micros
      if (cortarElOtro && cortarElOtro !== cortar) cortarElOtro(); // lo dictado allí se queda escrito
      cortarElOtro = cortar;
      const yo = ++pedido;
      despertarNotas(); // con el toque: después, el navegador ya no deja abrir el sonido
      const cursor = tocado ? [ta.selectionStart, ta.selectionEnd] : [ta.value.length, ta.value.length];
      let flujo;
      // El AudioContext y el módulo del camino rápido se preparan mientras se pide el micro, para no perder el principio.
      const pre = prepararPcm();
      try {
        flujo = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      } catch (e) {
        if (pre) pre.ctx.close().catch(() => null);
        if (yo !== pedido) return; // anulado mientras se pedía: sin aviso
        ponerEstado("reposo");
        dormirLasNotas();
        avisoBreve(e && e.name === "NotAllowedError" ? "Sin permiso para el micro: actívalo en los ajustes del navegador para esta web." : "No encuentro ningún micro.");
        return;
      }
      const noGrabar = () => { ponerEstado("reposo"); dormirLasNotas(); };
      if (yo !== pedido || oculta()) { soltarPedido(flujo, pre); if (yo === pedido) noGrabar(); return; }
      abriendo = flujo;
      const tipo = tipoAudio();
      let rec;
      try { rec = new MediaRecorder(flujo, tipo ? { mimeType: tipo } : undefined); }
      catch (_) { for (const t of flujo.getTracks()) t.stop(); if (pre) pre.ctx.close().catch(() => null); ponerEstado("reposo"); dormirLasNotas(); avisoBreve("Este navegador no deja grabar audio."); return; }
      const id = (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`).replace(/[^A-Za-z0-9-]/g, "");
      let listo, acabado;
      const x = { rec, flujo, id, trozos: [], t0: Date.now(), pausado: false, pausaDe: 0, pausaMs: 0, an: null, tic: 0, anim: 0, ctx: pre ? pre.ctx : null, descartar: false, acabada: false, cerrada: false,
        niveles: [], ultimoNivel: 0, original: ta.value, r: { ini: cursor[0], fin: cursor[1] }, ini0: cursor[0], tocado: false, prov: "", fijas: [], repasos: [], letras: 0, editado: false, componiendo: false,
        listo: new Promise((res) => { listo = res; }), soltar: () => listo(),
        fin: new Promise((res) => { acabado = res; }), acabado: () => acabado(),
        vivo: { enVuelo: null, roto: false, fallos: 0, hastaOtra: 0, resync: 0, ultimo: 0, enviados: 0, parte: 0, desde: 0, cubierto: 0, gen: 0, idioma: null, hipotesis: [], ultima: null, finalHecha: false, finVisto: -1, metrica: null, ws: null, estEnviado: "", pcm: false, refinar: [], oidoHasta: 0, finVoz: 0 },
        tRec: performance.now(), marcas: [] };
      // El PC carga Whisper mientras hablas. Sin proveedor elegido (428) o con uno de nube no hay texto en vivo:
      // se graba y, al parar, se pregunta o se transcribe de una vez.
      await iniciarPcm(x, pre);
      if (yo !== pedido || oculta()) { soltarMicro(x); if (pre) pre.ctx.close().catch(() => null); if (yo === pedido) { abriendo = null; noGrabar(); } return; }
      abriendo = null;
      abrirContinua(x);
      const deSesion = typeof sesion === "function" ? sesion() : sesion;
      const deCual = deSesion ? `?sesion=${encodeURIComponent(deSesion)}` : "";
      api(`/api/voz/preparar${deCual}`, { metodo: "POST" }).then((r) => { if (r && r.en_vivo === false) { x.maxS = VOZ_MAX_SIN_VIVO_S; x.vivo.roto = true; aHttp(x); } if (r && Array.isArray(r.refinar)) x.vivo.refinar = r.refinar; }).catch((e) => { if (!COLA.reintentable(e.status)) { x.maxS = VOZ_MAX_SIN_VIVO_S; x.vivo.roto = true; } }); // un corte del PC no apaga el en vivo
      // Lo seleccionado al empezar se sustituye por lo dictado, como al escribir encima.
      if (cursor[1] > cursor[0]) { x.r.fin = cursor[1]; volcar(x, "", ""); }
      g = x; previo = ta.value;
      guardarAudio(x, "pendiente"); // desde el primer instante: si la página muere grabando, lo grabado se recupera
      rec.onstart = () => { x.tRec = performance.now(); }; // el audio 0 es el del arranque del MediaRecorder
      rec.ondataavailable = (ev) => { if (ev.data && ev.data.size) { guardarTrozo(x, x.trozos.length, ev.data); x.marcas[x.trozos.length] = performance.now(); x.trozos.push(ev.data); siPcmMudo(x, Date.now(), PCM_MUDO_MS); if (x.vivo.ws) enviarContinua(x); } };
      // onstop llega también si el navegador corta solo (llamada en iOS, cascos que se desconectan).
      rec.onstop = () => terminar(x);
      rec.onerror = () => terminar(x); // con lo grabado hasta ahí: puede ser mucho
      x.pcmVisto = Date.now();
      rec.start(TROZO_MS);
      S.dictando++;
      if (suelto) S.dictandoSuelto++;
      reloj.textContent = "0:00";
      ponerEstado("grabando");
      sonarNotas("empieza");
      x.tic = setInterval(() => {
        // Si el cuadro se repintó (otra conversación, tarjeta respondida), se para: el texto
        // acaba igual en su borrador por el evento `input`.
        if (!caja.isConnected) { parar(false); return; }
        if (x.pausado) { pedirParcial(x, false); return; }
        const sg = Math.floor(transcurrido(x, Date.now()) / 1000);
        reloj.textContent = `${Math.floor(sg / 60)}:${String(sg % 60).padStart(2, "0")}`;
        const v = x.vivo;
        // El silencio lo dice el PC (el detector de voz y las palabras oídas): si va con retraso o no contesta, no se para.
        if (v.oidoHasta - v.finVoz >= SILENCIO_S) { parar(false); avisoBreve(`He parado de grabar: ${SILENCIO_S} s sin oírte.`, true); }
        else if (sg >= (x.maxS || VOZ_MAX_S)) { parar(false); avisoBreve(`He parado de grabar a los ${Math.round(sg / 60)} minutos. Toca el micro para seguir.`, true); }
        else pedirParcial(x, false);
      }, 100);
      medirNivel(x);
      ponerPantalla(x);
    }
    // Suelta el micro ya, en cualquier estado: pidiéndolo (no llega a grabar) o grabando (se para y queda el texto).
    function cortar() {
      if (estado !== "pidiendo") { parar(false); return; }
      pedido++;
      soltarPedido(abriendo);
      abriendo = null;
      ponerEstado("reposo");
      dormirLasNotas();
    }
    function parar(cancelado) {
      const x = g;
      if (estado !== "grabando" || !x) return;
      x.descartar = cancelado;
      x.pararEn = Date.now();
      delete caja.dataset.pausa;
      soltarMicro(x);
      try { x.rec.stop(); } catch (_) { terminar(x); }
    }
    const bajando = (x) => typeof x.bajando === "number"; // espera a la descarga del modelo: son minutos
    // Espera a que acabe `fase` (la pasada final y, si hace falta, completar). Si el PC no contesta (`x.fallando`) y
    // ya pasaron VENTANA_UI_MS, deja de esperar y devuelve true: el audio está guardado y el cuadro queda libre.
    // Si solo va lento (el PC contesta, pero tarda), sigue esperando como siempre.
    async function esperarFase(x, fase) {
      const t0 = Date.now();
      for (;;) {
        if (x.cerrada) return false; // descartado mientras se transcribía
        if (x.soltado) return true;
        const fin = await Promise.race([fase.then(() => true, () => true), dormir(500).then(() => false)]);
        if (fin) return false;
        if (x.fallando && (bajando(x) || Date.now() - t0 >= VENTANA_UI_MS)) return true;
      }
    }
    // El dictado sigue esperando al PC fuera de la pantalla: el micro vuelve a estar libre y su texto se escribirá
    // en el cuadro cuando llegue. Mientras, la tira de abajo lo cuenta.
    function dejarEnFondo(x) {
      if (x.enFondo || x.cerrada) return;
      x.enFondo = true;
      enFondo.add(x);
      if (suelto) { S.dictando = Math.max(0, S.dictando - 1); S.dictandoSuelto = Math.max(0, S.dictandoSuelto - 1); }
      fondoVoz.set(x.id, {
        dur: Math.max(1, Math.round(transcurrido(x, x.pararEn || Date.now()) / 1000)),
        espera: () => (bajando(x) ? `se escribirá solo al acabar de descargar la voz (${x.bajando} %)` : "se transcribirá al volver la conexión"),
        descartar: () => { x.descartar = true; olvidarAudio(x); fondoVoz.delete(x.id); pintarPend(); },
        oculto: () => x.soltado && !x.fallando, // se cerró su cuadro y el PC contesta: no hay nada que contar
      });
      if (g === x) g = null;
      ponerEstado("reposo");
      if (!bajando(x) && !x.soltado) avisoBreve("Guardado, se enviará al volver la conexión", true); // lo de la descarga ya lo dice la tira
      pintarPend();
      x.soltar(); // el «enviar mientras dictas» no se queda esperando
      if (suelto) soltarPendientes(); // la vista que se pidió mientras terminaba
    }
    // Lo último de un dictado: sin texto, el aviso; con él, el cuadro vuelve a reposo. `tarde`: acabó en segundo plano.
    function rematar(x, tarde) {
      if (x.cerrada) return; // lo descartado ya se remató; la transcripción que seguía en vuelo llega después
      if (x.descartar) {
        // Descartar devuelve el cuadro a como estaba; si el usuario escribió mientras, solo quita lo último oído.
        if (!tarde) {
          if (x.editado) volcar(x, "", "");
          else if (ta.value !== x.original) { ta.value = x.original; ta.dispatchEvent(new Event("input", { bubbles: true })); }
        }
      } else if (!x.letras && !x.prov && !x.editado) { if (!x.fallo && !x.soltado) avisoBreve("No he oído nada. Prueba otra vez, más cerca del micro."); } // un fallo ya dijo el suyo
      else if (!tarde && !tactil() && ta.isConnected && document.activeElement !== ta && !(document.activeElement instanceof HTMLIFrameElement)) { // si ya está en un plugin, no se le quita el foco
        ta.focus(); ta.setSelectionRange(x.r.fin, x.r.fin); } // en el móvil, sin teclado encima
      x.cerrada = true;
      enFondo.delete(x);
      fondoVoz.delete(x.id);
      if (g === x) g = null;
      if (!tarde) ponerEstado("reposo");
      if (!(x.enFondo && suelto)) { S.dictando = Math.max(0, S.dictando - 1); if (suelto) S.dictandoSuelto = Math.max(0, S.dictandoSuelto - 1); } // el suelto ya se descontó
      soltarPendientes();
      if (o && o.alAcabar) o.alAcabar({ fallo: !!x.fallo, descartado: !!x.descartar });
      x.acabado();
      x.soltar();
      // Aunque el texto quede igual, se avisa de que acabó. `detail`: lo dictado (vacío si se descartó o quedó guardado).
      ta.dispatchEvent(new CustomEvent("sb-dictado-fin", { detail: x.descartar || x.fallo ? "" : ta.value.slice(x.ini0, x.r.fin).trim() }));
      // Un fallo que reintentar no arregla (rechazo del PC, proveedor sin elegir): el audio sigue en el móvil y sale en la tira.
      if (x.fallo) { guardarAudio(x, "fallido"); recuperarEnvios(true).catch(() => null); } else pintarPend();
    }
    // Al parar, lo que se ve ya es un texto entero, y `afinar` lo sustituye por el de la pasada final si la hay. Solo se transcribe lo que aún no tenía texto (si era
    // silencio, el PC lo descarta al momento) y se fija.
    async function terminar(x) {
      if (x.acabada) return; // onerror y onstop pueden llegar los dos
      x.acabada = true;
      sonarNotas("acaba"); // sea cual sea el motivo: el botón, el silencio o el navegador
      soltarMicro(x);
      if (!x.descartar && x.trozos.length) {
        if (!x.enFondo) { ponerEstado("transcribiendo"); reloj.textContent = "Terminando…"; }
        guardarAudio(x, "pendiente");
        const fase = (async () => {
          while (x.vivo.enVuelo) await x.vivo.enVuelo;
          cerrarCola(x);
          await pasadaFinal(x);
          // Falló, o el usuario tocó el texto mientras tanto y la respuesta ya no valía: lo que falta, de una vez.
          if ((x.vivo.roto || !x.vivo.finalHecha) && !x.descartar) await completar(x);
          else if (x.vivo.finalHecha) olvidarAudio(x); // el PC confirmó el texto final
          if (!x.descartar) await afinar(x); // el texto de la pasada final en lugar del que se veía
        })();
        if (await esperarFase(x, fase)) { dejarEnFondo(x); fase.then(() => rematar(x, true), () => rematar(x, true)); return; }
      } else olvidarAudio(x); // descartado, o sin nada grabado
      rematar(x, !!x.enFondo);
    }

    // Tira el dictado en curso, grabando o ya parado y transcribiéndose. Los anteriores que esperan al PC siguen.
    // Resuelve cuando ese dictado ya ha salido del cuadro.
    function descartar() {
      if (estado === "pidiendo") cortar();
      const x = g;
      if (!x) return Promise.resolve();
      if (estado === "grabando") parar(true);
      else { x.descartar = true; olvidarAudio(x); rematar(x, false); }
      return x.fin;
    }

    btn.addEventListener("click", (ev) => { ev.preventDefault(); if (estado === "grabando") parar(false); else empezar(); });
    cancelar.addEventListener("click", (ev) => { ev.preventDefault(); parar(true); });
    // Esc para y se queda con el texto, como el botón: con el foco en el cuadro, un Esc por reflejo
    // no debe borrar minutos de dictado. Descartar es solo el ×.
    caja.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && estado === "grabando") { ev.preventDefault(); parar(false); } });
    // Su cuadro se ha cerrado: el dictado deja ya de ocupar la app (se puede navegar y repintar). Lo que falte
    // por transcribir sigue por detrás y se escribe en el cuadro cuando llegue.
    function soltar() { const x = g; if (!x || x.descartar) return; x.soltado = true; dejarEnFondo(x); } // lo descartado no espera a nada
    return {
      caja, empezar, cortar, soltar, pausar, reanudar, descartar,
      analizador: () => (g ? g.an : null),
      activo: () => !!g,
      // Cuando todo lo dictado esté escrito (o haya fallado). `todo`: también lo que espera a que vuelva el PC.
      terminado: (todo) => Promise.all(vivas().filter((x) => todo || !x.fallando).map((x) => x.fin)),
      vivo: () => estado !== "reposo" || vivas().length > 0, // también el que ya paró y espera al PC: aún va a escribir en este cuadro
      // Enviar mientras se dicta: para, fija lo que falte y deja el texto listo.
      // Resuelve con false si el texto aún no está en el cuadro (se está esperando al PC): quien envía no debe mandar a medias.
      acabar: () => { const x = g; if (!x) return Promise.resolve(true); parar(false); return x.listo.then(() => !x.enFondo); },
    };
  }

  function abajo(forzar) {
    if (!turnosC.isConnected) return; // con otra vista delante no se mueve: al volver, `pintarChat` lo deja donde estaba
    if (forzar) { S.chat.pegadoHasta = performance.now() + 2500; S.chat.ultimoAlto = 0; } // 0: lo de antes no cuenta como «ha subido»
    if (forzar || enElFondo()) requestAnimationFrame(() => { turnosC.scrollTop = turnosC.scrollHeight; });
  }

  // --- turnos del hilo, al estilo de Claude Code ---------------------------------------

  // Como el servidor: contestar unas preguntas deja las demás pendientes y seguir sola no contesta
  // a nada; cualquier otro mensaje las cierra todas.
  const cierraPreguntas = (m) => !m.respondeA && !m.sola;
  // ¿Un turno posterior a `run` es un mensaje suelto? Entonces lo que `run` pregunte ya no espera a nadie, aunque la
  // tarjeta nazca después (el mensaje salió con el turno en marcha): la misma regla que `_pregunta_pendiente`.
  const cerradaDespues = (run) => {
    const todos = [...S.chat.turnos], i = todos.findIndex(([k]) => k === run);
    return i >= 0 && todos.slice(i + 1).some(([, t]) => cierraPreguntas(t.m));
  };

  function anadirTurno(m) {
    const vacio = turnosC.querySelector(":scope > .empty");
    if (vacio) vacio.remove();
    // Si el mensaje contesta a una pregunta (desde la Bandeja o desde otro dispositivo), esa tarjeta
    // sale respondida y las demás siguen abiertas (`cierraPreguntas`).
    if (m.respondeA) {
      S.chat.respuestas.set(m.respondeA, { texto: m.texto, respuestas: m.respuestas });
      const c = S.chat.tarjetas.get(m.respondeA);
      if (c && c.estado() !== "respondida") c.marcar(m.respuestas, m.texto);
    }
    for (const t of m.tambienRespondeA || []) { // un grupo cierra varias tarjetas con un solo mensaje
      S.chat.respuestas.set(t, { texto: m.texto, respuestas: m.respuestas });
      const c = S.chat.tarjetas.get(t);
      if (c && c.estado() !== "respondida") c.marcar(m.respuestas, m.texto);
    }
    if (cierraPreguntas(m)) for (const c of S.chat.tarjetas.values()) c.caducar();
    const t = new Turno(m);
    S.chat.turnos.set(m.run, t);
    turnosC.append(t.el);
    if (miraHilo) miraHilo.observe(t.el);
    paradaDeTab(t.el); // el último turno que llega es la parada de Tab del hilo
    refrescarParar();
    refrescarSubagentes(); // el botón del mapa, ya con este turno contado
    pintarLimites();
    return t;
  }

  // Foco itinerante (roving tabindex): el hilo entero es UNA parada de Tab (un solo turno con tabindex 0) y las
  // flechas ↑/↓ mueven entre turnos; si no, un chat de 50 mensajes serían 50 Tabs hasta el cuadro de escribir.
  function paradaDeTab(el) {
    for (const o of turnosC.querySelectorAll(":scope > .turno[tabindex='0']")) if (o !== el) o.tabIndex = -1;
    el.tabIndex = 0;
  }
  turnosC.addEventListener("focusin", (ev) => { if (ev.target.classList && ev.target.classList.contains("turno")) paradaDeTab(ev.target); });
  turnosC.addEventListener("keydown", (ev) => {
    // Solo con el foco en el propio turno: dentro de un botón, un enlace o un texto las flechas son suyas.
    if (ev.target.nodeType !== 1 || !ev.target.classList.contains("turno") || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
    const dir = ev.key === "ArrowDown" ? "nextElementSibling" : ev.key === "ArrowUp" ? "previousElementSibling" : null;
    if (!dir) return;
    let o = ev.target[dir];
    while (o && !o.classList.contains("turno")) o = o[dir];
    ev.preventDefault();
    if (o) { paradaDeTab(o); o.focus(); o.scrollIntoView({ block: "nearest" }); }
  });

  // Cuándo se envió cada mensaje, al pasar el ratón por el turno: «quedan 25 min» necesita su hora.
  // La del usuario es la de su envío; la de Claude, la de su respuesta terminada. Al pasar por encima
  // sale la fecha completa, con segundos.
  function horaMensaje(iso) {
    const d = iso ? new Date(iso) : null;
    if (!d || !isFinite(d)) return null;
    const largo = d.toLocaleString("es-ES", { weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    return h("time", { class: "t-hora", datetime: d.toISOString(), title: largo }, cuandoDe(iso));
  }

  // La cifra de «N tareas» en `desbloquea` solo se queda si es la del tablero (la misma regla que
  // `_poner_conteo_real` en bandeja.py, que corrige la Bandeja); si no, se enseña sin número. Sin pregunta
  // viva (ya contestada) no hay cuenta que la respalde: `n` = 0.
  function conteoReal(preguntas, n) {
    return (preguntas || []).map((q) => (typeof q.desbloquea === "string"
      ? { ...q, desbloquea: q.desbloquea.replace(/\b(\d+)\s+tareas?\b/gi, (m, c) => (Number(c) === n ? m : m.replace(/^\d+\s+/, ""))) }
      : q));
  }

  // «/skill algo»: la skill que pidió la persona, en el color de acento.
  function mensajeConSkill(texto) {
    const p = window.SBSK && window.SBSK.partir(texto);
    return p ? [h("span", { class: "t-cmd" }, p[0])].concat(enlazar(p[1])) : enlazar(texto);
  }

  class Turno {
    constructor(m) {
      this.m = m;
      this.pasos = h("div", { class: "t-pasos" });
      this.pie = h("div", { class: "t-pie" });
      this.compacto = h("button", { class: "t-compacto", type: "button", hidden: true, "aria-expanded": "false",
        onclick: () => { const si = this.el.classList.toggle("abierto"); this.compacto.setAttribute("aria-expanded", String(si)); } });
      // Enfocable: con teclado, enfocar el turno enseña su hora (.turno:focus-within), que si no queda oculta.
      // tabindex -1 al nacer; paradaDeTab (foco itinerante) da el 0 a uno solo.
      this.el = h("div", { class: "turno", "data-run": m.run, tabindex: "-1", role: "group", "aria-label": m.createdAt ? `Mensaje de ${cuandoDe(m.createdAt)}` : "Mensaje" },
        h("div", { class: "t-yo" }, h("span", { class: "t-prompt", "aria-hidden": "true" }, "›"), h("span", { class: "t-msg" }, mensajeConSkill(m.texto || "")), horaMensaje(m.createdAt)),
        adjuntosDelTurno(m.adjuntos), this.compacto, this.pasos, this.pie);
      this.herramientas = new Map();
      this.acabado = false;
      this.reiniciar();
      for (const p of m.steps || []) {
        if (p.type === "text") this.texto(p.text, true);
        else if (p.type === "tool") { this.herramienta(p, true); if (p.output !== undefined) this.resultado({ id: p.id, output: p.output, isError: p.isError, agent: p.agent, visual: p.visual, visuales: p.visuales, pregunta: p.pregunta, proyecto: p.proyecto, carta: p.carta }); }
        else if (p.type === "fondo") this.fondo(p);
      }
      this.fin(m);
    }
    reiniciar() {
      this.pasos.replaceChildren();
      this.herramientas.clear();
      // Al repetirse el run se rehace la tarjeta de carriles, plegada o abierta como estaba.
      if (this.carriles) this.antesCarriles = { desplegada: this.carriles.el.classList.contains("abierta"), fila: this.carriles.abierta };
      cancelAnimationFrame(this.rafCarriles || 0);
      this.carriles = null; this.rafCarriles = 0;
      this.fondos = new Map(); // tareas en segundo plano: solo salen en el mapa
      this.bloque = null; this.acabado = false;
      this.pie.replaceChildren();
      this.cuenta = new Map(); this.errores = 0; this.compacto.hidden = true;
      // Una tarea automática que lleva instrucciones de plugins: se dice, se usen o no.
      const de = this.m.skillsPlugins || [];
      if (de.length) this.pasos.append(h("p", { class: "t-plugins" }, iconoVoz("skill"), h("span", {}, "Con skills de plugins: ", h("b", {}, de.join(", ")))));
    }
    trabajando(texto) {
      this.acabado = false;
      this.pie.className = "t-pie vivo";
      this.pie.replaceChildren(h("span", { class: "pulse", "aria-hidden": "true" }), texto || "Trabajando…");
      refrescarParar();
    }
    // `guardado`: del historial, entero. Se pinta ya: diferido, cada bloque obligaba a recolocar todo el hilo.
    texto(delta, guardado) {
      // Cada bloque de texto guarda su propio texto: el repintado diferido no depende de qué llegó después.
      if (!this.bloque) { this.bloque = { el: h("div", { class: "t-texto md" }), txt: "", pend: false }; this.pasos.append(this.bloque.el); }
      const b = this.bloque;
      b.txt += delta;
      if (guardado) { b.el.replaceChildren(mdNodos(b.txt)); return; }
      if (!b.pend) {
        b.pend = true;
        requestAnimationFrame(() => { b.pend = false; b.el.replaceChildren(mdNodos(b.txt)); abajo(false); });
      }
    }
    // `guardado`: viene del historial, no del directo (lo que ya estaba no emerge).
    herramienta(ev, guardado) {
      this.bloque = null; // el texto siguiente va en un bloque nuevo, debajo de la herramienta
      const crea = ev.name === /*id*/"mcp__bandeja__crear_proyecto";
      // La tarjeta de `crear_proyecto` y la de `quitar_proyecto` llegan con el resultado
      const deProyecto = crea || ev.name === /*id*/"mcp__bandeja__quitar_proyecto";
      if (ev.pregunta && window.SBP && !deProyecto) { this.pregunta(ev); return; }
      if (ev.visual && window.SBV) { this.visual(ev, guardado); return; }
      if (ev.visuales && window.SBV) { this.imagenes(ev, guardado); return; }
      if (ev.agent || ev.name === "Agent" || ev.name === "Task") { this.agente(ev); return; }
      const estado = h("span", { class: "t-estado" });
      const cuerpo = h("div", { class: "t-cuerpo" },
        h("div", { class: "t-et" }, "Entrada"), h("pre", {}, ev.input || ""));
      const hijos = h("div", { class: "t-hijos" });
      const fila = h("details", { class: "tool", "data-id": ev.id || "" },
        h("summary", {}, h("span", { class: "t-bola", "aria-hidden": "true" }), h("b", { class: "t-nombre" }, ev.name || "?"),
          h("span", { class: "t-resumen" }, ev.summary || ""), estado),
        cuerpo, hijos);
      fila.classList.add("corriendo");
      // La skill que usa Claude se ve siempre, también sin «Detalle»: una línea discreta en su sitio.
      if (ev.name === "Skill" && ev.summary) {
        fila.classList.add("skill");
        fila.querySelector(".t-bola").replaceWith(iconoVoz("skill"));
        const corto = String(ev.summary).split(":").pop();
        fila.querySelector(".t-resumen").replaceChildren(corto);
        fila.firstElementChild.title = `Skill ${ev.summary}`;
      }
      const padre = ev.parent && this.herramientas.get(ev.parent);
      (padre ? padre.hijos : this.pasos).append(fila);
      if (padre && padre.agente) padre.pasosAg.hidden = false;
      if (ev.id) this.herramientas.set(ev.id, { fila, cuerpo, estado, hijos, deProyecto: deProyecto && ev.name });
      this.cuenta.set(ev.name || "?", (this.cuenta.get(ev.name || "?") || 0) + 1);
      this.compacto.textContent = resumenHerramientas(this.cuenta, this.errores);
      this.compacto.hidden = false;
      if (crea && ev.summary && !guardado) this.trabajando(`Creando «${ev.summary}»…`); // clonar un repo tarda
      abajo(false);
    }
    // `mcp__bandeja__ensenar`: la carta del Feed (o la tarea) que se pidió ver, debajo de su fila.
    carta(c, t) {
      if (t.conCarta) return;
      t.conCarta = true;
      const abrir = () => (c.key ? abrirDeAviso(null, null, c.key) : window.SBT && SBT.openTaskSheet(c.tarea));
      const opciones = { ...opcionesVisual(true), compacta: false };
      this.pasos.append(window.SBP.cartaEnsenada(c, abrir),
        ...(window.SBV && c.visuales.length ? [h("div", { class: `vis-grupo${c.visuales.length > 1 ? " varias" : ""}` }, ...c.visuales.map((v) => window.SBV.tarjeta(v, opciones).el))] : []));
      abajo(false);
    }
    // `crear_proyecto` y `quitar_proyecto`: su fila deja el sitio al proyecto creado o a la pregunta que lo confirma.
    proyecto(ev, t) {
      t.fila.remove();
      const quedan = this.cuenta.get(ev.name) - 1;
      if (quedan > 0) this.cuenta.set(ev.name, quedan); else this.cuenta.delete(ev.name);
      this.compacto.textContent = resumenHerramientas(this.cuenta, this.errores);
      this.compacto.hidden = !this.cuenta.size;
      if (ev.pregunta) { this.pregunta(ev); return; }
      const p = ev.proyecto;
      this.herramientas.set(ev.id, { proyecto: p });
      this.pasos.append(window.SBP.proyectoCreado(p, () => abrirSesion(p.sesion)));
      if (!S.scopes.some((s) => s.id === p.proyecto)) cargarScopes().then(() => Promise.all([cargarSesiones(), window.SBT && SBT.recargar()])).then(pintarListaSesiones).catch(() => null);
      abajo(false);
    }
    // `mcp__bandeja__preguntar`: no es una fila de herramienta sino una tarjeta con botones.
    pregunta(ev) {
      const sid = S.chat.sesion;
      // Las tareas que esperan la respuesta las calcula el servidor para la Bandeja; el hilo
      // las reutiliza mientras la pregunta sigue pendiente (una ya contestada no las necesita).
      const viva = S.bandeja ? delChat(S.bandeja).find((p) => p.id === ev.id) : null;
      const scope = ((sesion(sid) || {}).data || {}).scope || "";
      const c = window.SBP.tarjeta({
        post: { scope, nombre: nombreScope(scope), hace: this.m.createdAt ? hace(this.m.createdAt) : "" }, // en el hilo, el mismo post que en el Feed
        id: ev.id, sesion: sid, preguntas: conteoReal(ev.pregunta, viva ? viva.colgadasTotal : 0), colgadas: viva && viva.colgadas, total: viva && viva.colgadasTotal, dias: viva && viva.diasEsperando, objetivos: viva && viva.objetivos,
        conAdjuntos: true,
        enviar: (texto, respuestas, adjuntos) => responderPregunta(sid, ev.id, texto, respuestas, undefined, adjuntos),
      });
      const resp = S.chat.respuestas.get(ev.id);
      if (resp) c.marcar(resp.respuestas, resp.texto);
      else if (cerradaDespues(this.m.run)) c.caducar();
      if (ev.id) S.chat.tarjetas.set(ev.id, c);
      if (ev.id) this.herramientas.set(ev.id, { pregunta: c }); // Sus imágenes, con el resultado
      this.pasos.append(c.el);
      abajo(false);
    }
    // `mcp__bandeja__imaginar`: una tarjeta por imagen pedida, juntas en una rejilla.
    imagenes(ev, guardado) {
      const grupo = []; // el visor pasa de una a otra (izquierda y derecha) sin volver al chat
      const cs = ev.visuales.map((v, k) => window.SBV.tarjeta(v, { ...opcionesVisual(guardado), grupo, k }));
      if (ev.id) this.herramientas.set(ev.id, { visuales: cs });
      // Varias imágenes, en un carrusel de izquierda a derecha en vez de una rejilla que obliga a scrollear.
      if (cs.length > 1 && window.SBC) {
        const carr = window.SBC.carrusel({ diapositivas: cs.map((c) => c.el), nombre: "Imágenes concepto" });
        this.pasos.append(h("div", { class: "vis-grupo varias" }, carr.el));
      } else this.pasos.append(h("div", { class: `vis-grupo${cs.length > 1 ? " varias" : ""}` }, ...cs.map((c) => c.el)));
      abajo(false);
    }
    // `mcp__bandeja__mostrar`: lo que Claude enseña, como tarjeta en el hilo principal
    // (también si lo enseña un subagente) y que se ve sin «Detalle».
    visual(ev, guardado) {
      const c = window.SBV.tarjeta(ev.visual, opcionesVisual(guardado));
      if (ev.id) this.herramientas.set(ev.id, { visual: c });
      this.pasos.append(c.el);
      abajo(false);
    }
    // Un subagente es una tarjeta que se ve siempre, también sin «Detalle»: qué es, en qué
    // está, cuánto lleva y, al acabar, su informe. Varios seguidos (en paralelo) van en rejilla.
    agente(ev) {
      const a = { type: "subagente", description: ev.summary || "", status: "running", ...(ev.agent || {}) };
      const hijos = h("div", { class: "t-hijos" });
      const t = {
        agente: a, hijos, informe: "",
        estado: h("span", { class: "ag-estado" }),
        modelo: h("span", { class: "ag-modelo" }),
        actividad: h("div", { class: "ag-act" }),
        meta: h("div", { class: "ag-meta" }),
        cuerpoInforme: h("div", { class: "ag-informe t-texto md", hidden: true }),
        pasosAg: h("details", { class: "ag-det" }, h("summary", {}, "Pasos"), hijos),
      };
      t.mas = h("button", { class: "ag-mas", type: "button", hidden: true, onclick: () => {
        const si = t.fila.classList.toggle("ag-abierto");
        t.mas.textContent = si ? "Ver menos" : "Ver informe completo";
      } }, "Ver informe completo");
      t.fila = h("div", { class: "agente corriendo", "data-id": ev.id || "" },
        h("div", { class: "ag-cab" }, h("span", { class: "t-bola", "aria-hidden": "true" }), h("b", { class: "ag-tipo" }, a.type), t.modelo, t.estado),
        h("div", { class: "ag-desc" }, a.description || ""),
        t.actividad, t.meta, t.cuerpoInforme, t.mas,
        h("div", { class: "ag-pie" }, t.pasosAg, h("details", { class: "ag-det" }, h("summary", {}, "Encargo"), h("pre", {}, ev.input || ""))));
      t.padre = ev.parent || null; // para saber de quién cuelga
      if (ev.id) this.herramientas.set(ev.id, t);
      this.colocarAgente(t, ev.id);
      this.cuenta.set("Agent", (this.cuenta.get("Agent") || 0) + 1);
      this.compacto.textContent = resumenHerramientas(this.cuenta, this.errores);
      this.compacto.hidden = false;
      pintarAgente(t);
      refrescarSubagentes();
      abajo(false);
    }
    // Uno solo es su tarjeta de siempre. Desde el segundo, una sola tarjeta de carriles por respuesta, en el sitio del
    // último lanzado; la tarjeta de cada uno (informe, pasos, encargo) pasa a ser el detalle de su fila.
    colocarAgente(t, id) {
      const todos = [...this.herramientas.entries()].filter(([, x]) => x.agente);
      if (!id || todos.length < 2) {
        const padre = t.padre && this.herramientas.get(t.padre);
        const grupo = h("div", { class: "agentes" }, t.fila);
        (padre ? padre.hijos : this.pasos).append(grupo);
        if (padre && padre.agente) padre.pasosAg.hidden = false;
        return;
      }
      let nuevos = [[id, t]];
      if (!this.carriles) {
        this.carriles = new window.SBCarriles.Carriles({ tarjeta: true, texto: TEXTO_CARRILES, estado: estadoCarril, detalle: detalleCarril,
          datos: () => ({ lista: agentesDe(this), desde: desdeTurno(this) }) });
        // Lo ya terminado, en una línea.
        this.carriles.desplegar(this.antesCarriles ? this.antesCarriles.desplegada : this.m.status === "queued" || this.m.status === "running");
        nuevos = todos;
      }
      for (const [k, x] of nuevos) {
        const grupo = x.fila.parentElement;
        this.carriles.detalle(k, x.fila);
        if (grupo && grupo.classList.contains("agentes")) grupo.remove();
        pintarAgente(x);
        if (this.antesCarriles && this.antesCarriles.fila === k) this.carriles.abrir(k);
      }
      if (!t.padre || !this.carriles.el.isConnected) {
        const foco = document.activeElement;
        this.pasos.append(this.carriles.el);
        if (foco && foco !== document.activeElement && this.carriles.el.contains(foco)) foco.focus({ preventScroll: true });
      }
      this.pintarCarriles();
    }
    pintarCarriles() {
      if (!this.carriles || this.rafCarriles) return;
      this.rafCarriles = requestAnimationFrame(() => { this.rafCarriles = 0; this.carriles.pintar(); });
    }
    progresoAgente(ev) {
      const t = this.herramientas.get(ev.id);
      if (!t || !t.agente) return;
      Object.assign(t.agente, ev.agent || {});
      pintarAgente(t);
      this.pintarCarriles();
      refrescarSubagentes();
    }
    fondo(tarea) {
      if (!tarea || !tarea.id) return;
      this.fondos.set(tarea.id, { ...(this.fondos.get(tarea.id) || {}), ...tarea });
      refrescarSubagentes();
    }
    resultado(ev) {
      const t = this.herramientas.get(ev.id);
      if (!t) return;
      if (ev.carta && window.SBP) this.carta(ev.carta, t);
      if (t.deProyecto && !this.acabado) this.trabajando();
      if (t.deProyecto && (ev.proyecto || ev.pregunta) && window.SBP) { this.proyecto({ ...ev, name: t.deProyecto }, t); return; }
      if (t.visual) {
        if (ev.visual && !ev.isError) t.visual.listo(ev.visual);
        else t.visual.fallo(ev.isError && ev.output ? ev.output : "No se pudo mostrar.");
        return;
      }
      if (t.visuales) {
        const listas = (!ev.isError && ev.visuales) || [];
        t.visuales.forEach((c, i) => {
          if (listas[i] && listas[i].id) c.listo(listas[i]);
          // `n` es un máximo: si el proveedor dio menos, las tarjetas de más sobran (no fallaron).
          else if (!ev.isError && listas.length) c.el.remove();
          else c.fallo(ev.isError && ev.output ? ev.output : "No se pudo generar.");
        });
        // Las tarjetas de más ya no están; el carrusel (si lo hay) se recuenta solo.
        const grupo = t.visuales[0] && t.visuales[0].el.parentElement;
        if (grupo && listas.length && !grupo.classList.contains("carr-pista")) grupo.classList.toggle("varias", grupo.children.length > 1);
        return;
      }
      if (t.pregunta) {
        // Una imagen que no se pudo copiar: el modelo vuelve a preguntar y esta tarjeta sobra.
        if (ev.isError || ev.preguntaFallida) { t.pregunta.el.remove(); this.herramientas.delete(ev.id); return; }
        if (ev.pregunta) t.pregunta.imagenes(ev.pregunta);
        return;
      }
      if (t.agente) {
        // Sin ficha (runs de antes), el resultado dice si acabó bien.
        Object.assign(t.agente, ev.agent || { status: ev.isError ? "failed" : "completed" });
        t.informe = ev.output || "";
        if (ev.isError) { this.errores += 1; this.compacto.textContent = resumenHerramientas(this.cuenta, this.errores); }
        pintarAgente(t);
        this.pintarCarriles();
        refrescarSubagentes();
        return;
      }
      t.fila.classList.remove("corriendo");
      t.fila.classList.toggle("error", !!ev.isError);
      t.estado.textContent = ev.isError ? "error" : "";
      if (ev.isError) { this.errores += 1; this.compacto.textContent = resumenHerramientas(this.cuenta, this.errores); }
      t.cuerpo.append(h("div", { class: "t-et" }, ev.isError ? "Error" : "Resultado"), h("pre", {}, ev.output || "(sin salida)"));
    }
    // Al final de cada turno terminado, un solo sello para valorar la respuesta (los que siguen en marcha, no).
    valorable(m, sinRespuesta) {
      if (this.valoracion) { this.valoracion.destruir(); this.valoracion.tira.remove(); this.valoracion = null; }
      if (sinRespuesta || !EXT.valorador || !m.run || !S.chat.sesion) return;
      const base = String(m.texto || "").replace(/\s+/g, " ").trim();
      const v = EXT.valorador({
        que: { tipo: "turno", id: `${S.chat.sesion}/${m.run}` },
        titulo: base ? `Respuesta a: ${base}`.slice(0, 80) : "Respuesta de Claude",
        clase: "respuesta", autor: m.autor,
      });
      if (!v) return;
      this.valoracion = v;
      this.pie.append(v.sello, v.lineas);
      this.el.append(v.tira);
    }
    fin(m) {
      const st = m.status;
      // Un mensaje que ya está dentro del trabajo en marcha no espera turno: Claude lo lee
      // enseguida (lo que corría sigue en segundo plano).
      if (st === "queued" || st === "running") { this.trabajando(st === "running" ? "Trabajando…" : m.inyectado ? "Recibido: lo lee enseguida…" : textoCola(m.esperaMotor || m.esperaPlaza)); return; }
      this.acabado = true;
      refrescarParar();
      const parado = st === "stopped";
      for (const t of this.herramientas.values()) {
        if (t.visual) { if (!t.visual.hecho) t.visual.fallo(parado ? "Parado antes de mostrarse." : "No llegó a mostrarse."); continue; }
        if (t.visuales) { for (const c of t.visuales) if (!c.hecho) c.fallo(parado ? "Parado antes de generarse." : "No llegó a generarse."); continue; }
        if (t.pregunta) { t.pregunta.sinImagenes(); continue; }
        if (t.proyecto) continue;
        if (t.agente) {
          if (EN_MARCHA.has(t.agente.status)) { t.agente.status = parado ? "stopped" : "unknown"; if (!t.agente.endedAt && m.endedAt) t.agente.endedAt = m.endedAt; pintarAgente(t); }
          continue;
        }
        if (parado && t.fila.classList.contains("corriendo")) t.estado.textContent = /*tr*/"parada";
        t.fila.classList.remove("corriendo");
      }
      this.pintarCarriles();
      for (const f of this.fondos.values()) if (EN_MARCHA.has(f.status)) f.status = parado ? "stopped" : "unknown";
      refrescarSubagentes();
      // Un límite de uso no es un fallo: es una espera, con su caja en vez del error.
      const limitado = st === "failed" && !!m.limite;
      this.pie.className = `t-pie ${limitado || parado ? "parado" : st === "failed" ? "mal" : "ok"}`;
      if (limitado) {
        this.pie.replaceChildren();
        this.valorable(m, true);
        this.m = m; // en directo el límite llega con el final, no con el turno
        this.limite = h("div", { class: "t-lim" });
        this.pie.append(this.limite);
        // El error en inglés que `claude` escribe como respuesta lo sustituye la caja.
        for (const n of this.pasos.querySelectorAll(".t-texto")) if (String(m.error || "").includes(n.textContent.trim())) n.remove();
        pintarLimites();
        return;
      }
      this.limite = null;
      const partes = [st === "failed" ? "Falló" : parado ? "Parado" : "Hecho"];
      if (m.seconds != null) partes.push(fmtDur(m.seconds));
      const tok = Object.values(m.tokens || {});
      const sal = tok.reduce((n, u) => n + (+u.output || 0), 0), ent = tok.reduce((n, u) => n + (+u.input || 0) + (+u.cacheRead || 0) + (+u.cacheWrite || 0), 0);
      if (tok.length) partes.push(`${fmtTok(sal)} tokens de salida`, `${fmtTok(ent)} de entrada`);
      const detalle = Object.entries(m.tokens || {}).map(([mod, u]) => `${mod}: ${u.output} salida, ${u.input} entrada, ${u.cacheRead} caché leída, ${u.cacheWrite} caché escrita`).join("\n");
      this.pie.replaceChildren(h("span", { title: detalle || null }, partes.join(" · ")), ...[horaMensaje(m.endedAt)].filter(Boolean)); // sin hora, nada (replaceChildren escribiría «null»)
      this.valorable(m, st === "failed" || parado);
      if (st === "failed") {
        this.pie.append(h("div", { class: "t-error" }, m.error || "Falló sin mensaje."),
          h("button", { class: "btn sm", type: "button", onclick: async () => {
            const id = S.chat.sesion;
            const otraVez = !m.seguir || m.seguir.elegir; // sin nada hecho: el mismo mensaje
            const adjuntos = otraVez ? (m.adjuntos || []).map((a) => a.id) : [];
            try { if (m.seguir && m.seguir.elegir && !(await cambiarSesion(id, { model: m.seguir.modelo }))) return;
              const t = otraVez ? m.prompt || m.texto : SEGUIR; await enviarSeguro({ ruta: `/api/sesiones/${encodeURIComponent(id)}/mensajes`, cuerpo: { texto: t, adjuntos }, texto: t, sesion: id }); await cargarHilo(id); }
            catch (e) { aviso(e.message); }
          } }, m.seguir ? `Seguir con ${m.seguir.nombre}` : "Reintentar"));
      }
      // Subagentes o comandos de fondo que seguían vivos al cerrarse el proceso.
      const cortadas = st === "stopped" ? [] : m.cortadas || [];
      if (cortadas.length && m.reanudar) {
        const n = cortadas.length;
        const lista = cortadas.map((t) => t.descripcion || t.id).join(" · ");
        this.pie.append(h("div", { class: "t-cortadas" }, `${n === 1 ? "Se cortó 1 tarea" : `Se cortaron ${n} tareas`} en segundo plano antes de terminar: ${lista}`),
          h("button", { class: "btn sm", type: "button", onclick: async (e) => {
            const boton = e.currentTarget;
            boton.disabled = true;
            const id = S.chat.sesion;
            try { await enviarSeguro({ ruta: `/api/sesiones/${encodeURIComponent(id)}/mensajes`, cuerpo: { texto: m.reanudar, adjuntos: [] }, texto: m.reanudar, sesion: id }); await cargarHilo(id); }
            catch (err) { aviso(err.message); boton.disabled = false; }
          } }, "Reanudar"));
      }
      if (!this.pasos.childElementCount && st !== "failed") this.pasos.append(h("div", { class: "t-texto" }, parado ? "(parado antes de responder)" : "(sin texto)"));
    }
  }

  // La caja completa solo en la última respuesta; las de antes quedan en una línea gris.
  let relojLimite = 0;
  function pintarLimites() {
    clearTimeout(relojLimite);
    const turnos = [...S.chat.turnos.values()];
    const ultimo = turnos[turnos.length - 1];
    const s = sesion(S.chat.sesion);
    for (const t of turnos) {
      if (!t.limite) continue;
      if (t !== ultimo) {
        const hora = horaMensaje(t.m.endedAt);
        t.limite.className = "t-lim-vieja";
        t.limite.replaceChildren(h("span", {}, /*tr*/"Límite de uso"), ...(hora ? [hora] : []));
        continue;
      }
      const lim = t.m.limite, al = s && s.data.alRenovar;
      const v = SBLIM.caja(lim, al);
      t.limite.className = "t-lim";
      const botones = v.botones.map((b) => h("button", { class: `btn${b.pri ? " pri" : ""}`, type: "button", "data-lim": b.id, onclick: (e) => tocarLimite(e.currentTarget, t, b) }, b.texto));
      t.limite.replaceChildren(h("h3", {}, logoProveedor("claude"), v.titulo), h("p", {}, v.frase), ...botones);
      // La pantalla cambia sola al llegar la hora.
      const falta = Date.parse((al && al.hasta) || lim.hasta || "") - Date.now();
      if (falta > 0) relojLimite = setTimeout(pintarLimites, Math.min(falta + 1000, 60000));
    }
  }

  async function tocarLimite(boton, turno, accion) {
    const id = S.chat.sesion, m = turno.m;
    const ruta = `/api/sesiones/${encodeURIComponent(id)}/al-renovar`;
    const poner = (doc) => {
      const i = S.chat.sesiones.findIndex((s) => s.id === id);
      if (i >= 0 && doc) S.chat.sesiones[i] = { ...doc, estado: S.chat.sesiones[i].estado };
    };
    // Sin nada guardado en `claude` va el mensaje entero; si no, que siga donde estaba.
    const mandar = async () => {
      const s = sesion(id), otraVez = !(s && s.data.started);
      const texto = otraVez ? m.prompt || m.texto : SEGUIR;
      const adjuntos = otraVez ? (m.adjuntos || []).map((a) => a.id) : [];
      await enviarSeguro({ ruta: `/api/sesiones/${encodeURIComponent(id)}/mensajes`, cuerpo: { texto, adjuntos }, texto, sesion: id });
      await cargarHilo(id);
    };
    boton.disabled = true;
    try {
      if (accion.id === "enviar") poner((await api(ruta, { metodo: "POST", cuerpo: { run: m.run } })).session);
      else if (accion.id === "anular") poner((await api(ruta, { metodo: "DELETE" })).session);
      else if (accion.id === "otro") {
        if (!(await cambiarSesion(id, { model: accion.modelo }))) return;
        poner((await api(ruta, { metodo: "DELETE" })).session);
        await mandar();
      } else await mandar();
    } catch (e) { aviso(e.message); }
    finally { boton.disabled = false; pintarLimites(); }
  }

  // Un modelo cayó a mitad: el siguiente recibe lo ya hecho y no repite el mensaje entero.
  const SEGUIR = "Sigue desde donde se quedó, sin repetir lo que ya está hecho.";
  const EN_MARCHA = new Set(["running", "async_launched", "pending"]);
  // La espera se explica (cuántos hay en marcha y cuándo empieza).
  function textoCola(e) {
    if (e && e.motor) {
      const quien = e.motor === "codex" ? "Codex" : "El modelo";
      return `${quien} pide una pausa: contesto cuando vuelva, como mucho en ${e.segundos} s. Tu mensaje no se pierde.`;
    }
    if (!e || !e.tope) return "En cola…";
    const n = e.enMarcha || e.tope;
    return `En cola: hay ${n} ${n === 1 ? "run" : "runs"} en marcha (tope ${e.tope}); empieza cuando acabe uno.`;
  }
  const ESTADO_AGENTE = { running: "Trabajando", async_launched: "En segundo plano", pending: "En cola", completed: "Hecho", failed: "Falló", killed: "Parado", stopped: "Parado", unknown: "Sin confirmar" };

  function pintarAgente(t) {
    const a = t.agente;
    const vivo = EN_MARCHA.has(a.status);
    t.fila.classList.toggle("corriendo", vivo);
    t.fila.classList.toggle("error", a.status === "failed");
    t.estado.textContent = a.background && vivo ? "En segundo plano" : ESTADO_AGENTE[a.status] || String(a.status || "");
    t.modelo.textContent = a.model ? nombreModelo(a.model) : "";
    t.actividad.hidden = !vivo;
    t.actividad.textContent = vivo ? a.activity || "Arrancando…" : "";
    const partes = [];
    if (a.tools != null) partes.push(`${a.tools} ${a.tools === 1 ? "herramienta" : "herramientas"}`);
    if (a.tokens != null) partes.push(`${fmtTok(a.tokens)} tokens`);
    const reloj = h("span", { class: "ag-reloj" });
    if (vivo && a.startedAt) reloj.dataset.desde = a.startedAt;
    else if (a.ms != null) reloj.textContent = fmtDur(a.ms / 1000);
    poner(t.meta, reloj, partes.length && (reloj.dataset.desde || reloj.textContent) ? h("span", { class: "ag-sep" }, "·") : null, partes.join(" · ") || null);
    tictac(reloj);
    const texto = a.report || t.informe || a.summary || "";
    t.cuerpoInforme.hidden = !texto;
    t.cuerpoInforme.replaceChildren(texto ? mdNodos(texto) : "");
    // «Ver informe completo» solo si de verdad no cabe (se mide ya pintado).
    if (!texto) t.mas.hidden = true;
    else requestAnimationFrame(() => {
      const el = t.cuerpoInforme;
      t.mas.hidden = !t.fila.classList.contains("ag-abierto") && el.scrollHeight <= el.clientHeight + 2;
    });
    t.pasosAg.hidden = !t.hijos.childElementCount;
  }

  // El reloj de los subagentes en marcha: uno para todos, solo mientras alguno sigue vivo.
  let relojAgentes = null;
  function tictac(el) {
    if (el && el.dataset.desde) {
      const s = (Date.now() - Date.parse(el.dataset.desde)) / 1000;
      el.textContent = isFinite(s) ? fmtDur(Math.max(0, s)) : "";
    }
    if (relojAgentes || !el || !el.dataset.desde) return;
    relojAgentes = setInterval(() => {
      const vivos = nodoC.querySelectorAll(".agente.corriendo .ag-reloj[data-desde]");
      if (!vivos.length) { clearInterval(relojAgentes); relojAgentes = null; return; }
      for (const r of vivos) tictac(r);
    }, 1000);
  }

  function cerrarFuente() {
    if (S.chat.fuente) S.chat.fuente.close();
    S.chat.fuente = null; S.chat.fuenteDe = null; S.chat.vivo = null; S.chat.recortado = false;
  }

  // El directo sigue abierto aunque el usuario cambie de vista: al volver, el hilo está al día.
  function escuchar(id) {
    if (S.chat.fuenteDe === id && S.chat.fuente && S.chat.fuente.readyState !== 2) return;
    cerrarFuente();
    const fuente = new EventSource(`/api/sesiones/${encodeURIComponent(id)}/eventos`);
    S.chat.fuente = fuente; S.chat.fuenteDe = id;
    fuente.onerror = () => refrescarSubagentes(); // sin directo, el número es el del núcleo
    fuente.onopen = () => pintarAcabados(id).catch(() => null);
    fuente.onmessage = (msg) => {
      if (S.chat.sesion !== id) return;
      let ev;
      try { ev = JSON.parse(msg.data); } catch (_) { return; }
      if (ev.type === "contexto") { // El indicador se mueve en directo
        const s = sesion(id);
        if (s) { s.data.contexto = { ...(s.data.contexto || {}), ...ev }; pintarContexto(); }
        return;
      }
      if (ev.type === "cola") { // Espera plaza del tope global de runs
        const t = S.chat.turnos.get(ev.run);
        if (t && !t.acabado) t.trabajando(textoCola(ev));
        return;
      }
      if (ev.type === "start") {
        let t = S.chat.turnos.get(ev.run);
        // Suele llegar antes que la respuesta del POST: el turno sale ya con el mensaje del usuario.
        if (!t) t = anadirTurno({ run: ev.run, status: "running", texto: ev.texto || "", adjuntos: ev.adjuntos || [], steps: [], respondeA: ev.respondeA, tambienRespondeA: ev.tambienRespondeA || [], sola: ev.sola, respuestas: ev.respuestas, createdAt: ev.createdAt });
        // Mientras se repite, el turno guarda su alto: vaciarlo encogía el hilo y subía a quien leía.
        const alto = t.el.offsetHeight;
        if (alto) { t.el.style.minHeight = `${alto}px`; clearTimeout(t.sueltaAlto); t.sueltaAlto = setTimeout(() => { t.el.style.minHeight = ""; }, 1500); }
        if (ev.skillsPlugins) t.m.skillsPlugins = ev.skillsPlugins;
        t.reiniciar(); // al reconectar, el núcleo repite el run desde el principio
        S.chat.recortado = false;
        t.trabajando();
        S.chat.vivo = t;
        abajo(false);
        return;
      }
      const t = (ev.type === "done" && ev.run && S.chat.turnos.get(ev.run.id)) || S.chat.vivo;
      if (!t) return;
      if (ev.type === "text") { t.texto(ev.delta || ""); if (ev.cerrado) { S.chat.recortado = true; refrescarSubagentes(); } }
      else if (ev.type === "tool") t.herramienta(ev);
      else if (ev.type === "tool_result") t.resultado(ev);
      else if (ev.type === "agent") t.progresoAgente(ev);
      else if (ev.type === "fondo") t.fondo(ev.tarea);
      else if (ev.type === "done") {
        const run = (ev.run && ev.run.data) || {};
        t.fin({ ...t.m, ...run, texto: t.m.texto });
        if (S.chat.vivo === t) S.chat.vivo = null;
        if (!t.m.texto) cargarHilo(id).catch(() => null); // un run que no se lanzó desde aquí
        cargarSesiones().then(() => { pintarListaSesiones(); pintarContexto(); }).catch(() => null);
        abajo(false);
      }
    };
  }

  // El directo no repite lo que ya acabó: un turno que terminó antes de escucharlo (un fallo al instante)
  // o con la conexión cortada se vuelve a pintar con lo que guarda el PC.
  async function pintarAcabados(id) {
    const abiertos = [...S.chat.turnos].filter(([, t]) => !t.acabado).map(([run]) => run);
    if (!abiertos.length) return;
    const { mensajes } = await api(rutaHilo(id, { desde: abiertos[0] }));
    if (S.chat.sesion !== id) return;
    let puesto = false;
    for (const m of mensajes) {
      const t = S.chat.turnos.get(m.run);
      if (!t || t.acabado || m.status === "queued" || m.status === "running") continue;
      const nuevo = new Turno(m);
      t.el.replaceWith(nuevo.el);
      S.chat.turnos.set(m.run, nuevo);
      if (miraHilo) miraHilo.observe(nuevo.el);
      paradaDeTab(nuevo.el);
      if (S.chat.vivo === t) S.chat.vivo = null;
      puesto = true;
    }
    if (!puesto) return;
    refrescarParar();
    refrescarSubagentes();
    await cargarSesiones();
    pintarListaSesiones();
    pintarContexto();
    abajo(false);
  }

  // --- markdown a nodos (sin HTML: cada trozo es textContent) ---------------------------

  // Ids de tareas y PRs clicables (enlaces.js); sin él, texto plano.
  function enlazar(t) { return window.SBL ? window.SBL.nodos(t) : t; }

  function enLinea(texto) {
    const frag = document.createDocumentFragment();
    // Un enlace es de la web o de una conversación de aquí (`/?abrir=sesion:<id>`, el que da `crear_proyecto`).
    const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\((https?:\/\/[^)\s]+|\/\?abrir=sesion:[A-Za-z0-9-]{1,64})\))/g;
    let i = 0, m;
    while ((m = re.exec(texto))) {
      if (m.index > i) frag.append(enlazar(texto.slice(i, m.index)));
      if (m[1]) frag.append(h("code", {}, m[1].slice(1, -1)));
      else if (m[2]) frag.append(h("strong", {}, enlazar(m[2].slice(2, -2))));
      else {
        const id = m[4][0] === "/" && m[4].split(":")[1], txt = m[3].slice(1, m[3].indexOf("]("));
        frag.append(id
          ? h("a", { href: m[4], onclick: (ev) => { if (ev.ctrlKey || ev.metaKey || ev.shiftKey) return; ev.preventDefault(); abrirSesion(id); } }, txt)
          : h("a", { href: m[4], target: "_blank", rel: "noopener" }, txt));
      }
      i = re.lastIndex;
    }
    if (i < texto.length) frag.append(enlazar(texto.slice(i)));
    return frag;
  }

  // Copia al portapapeles; sin la API (http, navegadores viejos), con un textarea oculto. Devuelve si pudo.
  async function copiarTexto(txt) {
    try { await navigator.clipboard.writeText(txt); return true; } catch (e) { /* cae al método antiguo */ }
    const ta = h("textarea", { readonly: true, style: "position:fixed;opacity:0;top:0;left:0" });
    ta.value = txt;
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { /* sin permiso */ }
    ta.remove();
    return ok;
  }

  // Un bloque de código del chat con su botón «Copiar»: en el móvil seleccionar a mano es incómodo.
  function bloqueCodigo(codigo) {
    const btn = h("button", { type: "button", class: "cod-copiar", "aria-label": "Copiar el código", title: "Copiar el código" }, "Copiar");
    let t = null;
    btn.addEventListener("click", async () => {
      const ok = await copiarTexto(codigo);
      btn.textContent = ok ? "Copiado ✓" : "No se pudo";
      btn.classList.toggle("ok", ok);
      clearTimeout(t);
      t = setTimeout(() => { btn.textContent = "Copiar"; btn.classList.remove("ok"); }, 1800);
    });
    return h("div", { class: "cod" }, btn, h("pre", {}, h("code", {}, codigo)));
  }

  function mdNodos(src) {
    const frag = document.createDocumentFragment();
    const lineas = String(src || "").split("\n");
    let lista = null, parrafo = [];
    const cerrarP = () => { if (parrafo.length) { const p = h("p", {}); parrafo.forEach((l, k) => { if (k) p.append(h("br", {})); p.append(enLinea(l)); }); frag.append(p); parrafo = []; } };
    const cerrarL = () => { lista = null; };
    for (let k = 0; k < lineas.length; k++) {
      const l = lineas[k].replace(/\s+$/, "");
      let m;
      if (/^```/.test(l)) {
        cerrarP(); cerrarL();
        const codigo = [];
        for (k++; k < lineas.length && !/^```/.test(lineas[k]); k++) codigo.push(lineas[k]);
        // Una propuesta del asesor (asesor.js) es una tarjeta que se acepta; en cualquier otro chat, código.
        const propia = l.slice(3).trim() === "propuesta" && window.SBAS ? window.SBAS.tarjeta(codigo.join("\n")) : null;
        if (propia) frag.append(propia);
        else frag.append(bloqueCodigo(codigo.join("\n")));
        continue;
      }
      if (!l.trim()) { cerrarP(); cerrarL(); continue; }
      if (/^\s*\|.*\|\s*$/.test(l)) {
        cerrarP(); cerrarL();
        const filas = [];
        for (; k < lineas.length && /^\s*\|.*\|\s*$/.test(lineas[k]); k++) filas.push(lineas[k]);
        k--;
        const celdas = (f) => f.trim().slice(1, -1).split("|").map((c) => c.trim());
        const cuerpo = filas.filter((f) => !/^\s*\|[\s:|-]+\|\s*$/.test(f)).map(celdas);
        const tabla = h("table", { class: "ctab" }, ...cuerpo.map((fila, n) => h("tr", {}, ...fila.map((c) => h(n === 0 ? "th" : "td", {}, enLinea(c))))));
        frag.append(h("div", { class: "tbl" }, tabla));
        continue;
      }
      if ((m = l.match(/^#{1,6}\s+(.*)/))) { cerrarP(); cerrarL(); frag.append(h("h4", {}, enLinea(m[1]))); continue; }
      if ((m = l.match(/^\s*[-*]\s+(.*)/)) || (m = l.match(/^\s*\d+[.)]\s+(.*)/))) {
        cerrarP();
        const tipo = /^\s*\d/.test(l) ? "ol" : "ul";
        if (!lista || lista.tagName.toLowerCase() !== tipo) { lista = h(tipo, {}); frag.append(lista); }
        lista.append(h("li", {}, enLinea(m[1])));
        continue;
      }
      cerrarL(); parrafo.push(l);
    }
    cerrarP();
    return frag;
  }

  // --- uso de las suscripciones (suscripciones.js) --------------------------
  const USO = window.SBUSO({ api, h, poner, hace, dentro: () => S.dentro, irAAjustes: () => { if (window.SBT) SBT.setView("ajustes"); } });
  const nodoU = USO.nodo, cargarUso = USO.cargar;
  document.addEventListener("visibilitychange", () => { RELOJ.visibilidad(); if (!document.hidden) { cargarUso(); refrescarExt(); } }); // al volver: el reloj corre al momento lo suyo (sondeo, versión…)

  // Versión nueva: la página abierta compara su huella con la del núcleo. Al arrancar (aún no se ha visto nada)
  // recarga sola; con la página en uso nunca: sale un aviso con «Recargar», con lo que cambia (el núcleo dice qué
  // ficheros difieren de los de esta página) y decide la persona cuándo. Recargar sola dejaba la pantalla en blanco unos segundos.
  // El aviso no estorba: se descarta (✕ o lanzándolo a un lado) y se arrastra donde no tape; descartado, vuelve con la siguiente versión.
  const WEB = ((document.querySelector('meta[name="bandeja-web"]') || {}).content) || "";
  let avisoVersion = null, avisoWeb = "", avisoDescartado = "";
  // Qué es cada fichero para quien lo usa: el primero que encaje manda; los de una misma zona se juntan en una palabra.
  const ZONAS_WEB = [
    [/(^|\/)(cartas|mazo)/, "Feed"], [/(^|\/)(voz|dictado)/, "Voz y dictado"], [/(^|\/)llamada/, "Llamadas"],
    [/(^|\/)directo/, "En directo"], [/(^|\/)(valorar|goodjob)/, "Valoraciones"], [/(^|\/)ajustes/, "Ajustes"], [/(^|\/)suscripciones/, "Uso"],
    [/(^|\/)tablero/, "Tablero"], [/(^|\/)preguntas/, "Preguntas"], [/(^|\/)(nav-movil|carrusel)/, "Navegación del móvil"],
    [/(^|\/)(sw|manifest|icon)/, "Avisos e icono"], [/(^|\/)(styles|tip|reloj)\./, "Aspecto"], [/(^|\/)(app|cola-envio|cache-rapida|enlaces|visuales)\./, "Bandeja y chats"],
    [/(^|\/)reunion/, "Reunión"], [/(^|\/)terminal/, "Terminal"], [/(^|\/)integraciones/, "Integraciones"],
  ];
  function zonaWeb(f) {
    for (const [re, nombre] of ZONAS_WEB) if (re.test(f)) return nombre;
    const base = (f.split("/").pop() || f).replace(/\.[a-z]+$/, "").replace(/-/g, " ");
    return base ? base[0].toUpperCase() + base.slice(1) : f;
  }
  function resumenCambios(ficheros) {
    const zonas = [...new Set((Array.isArray(ficheros) ? ficheros : []).filter((f) => typeof f === "string").map(zonaWeb))];
    if (!zonas.length) return { corto: "", largo: "" };
    const corto = zonas.length > 3 ? `${zonas.slice(0, 3).join(", ")} y ${zonas.length - 3} más` : zonas.join(", ");
    return { corto, largo: `Ha cambiado: ${zonas.join(", ")}.\n\nFicheros: ${ficheros.join(", ")}` };
  }
  function pintarAvisoVersion(yo) {
    const { corto, largo } = resumenCambios(yo.cambios);
    const hayAlgo = escribiendo();
    avisoVersion.replaceChildren(
      h("span", { class: "vn-t", title: largo || null },
        h("b", {}, "Hay una versión nueva de Scroll Builder."),
        corto ? h("small", {}, `Cambia: ${corto}`) : null,
        hayAlgo ? h("small", {}, "Lo que escribes no se pierde hasta que recargues.") : null),
      h("button", { class: "btn pri sm", type: "button", onclick: recargarVersion }, "Recargar"),
      h("button", { class: "btn sm vn-x", type: "button", "aria-label": "Descartar el aviso", onclick: quitarAvisoVersion }, "×"));
  }
  function quitarAvisoVersion() {
    avisoDescartado = avisoWeb;
    if (avisoVersion) avisoVersion.remove();
    avisoVersion = null;
  }
  // Arrastrar el aviso lo deja donde se suelta (dentro de la pantalla); lanzado o sacado por un lado, se descarta.
  function arrastrable(el) {
    let puesto = { x: 0, y: 0 }, g = null;
    const mover = (x, y) => { el.style.translate = `${x}px ${y}px`; };
    el.addEventListener("pointerdown", (ev) => {
      if (ev.target.closest("button") || (ev.pointerType === "mouse" && ev.button !== 0)) return;
      g = { x: ev.clientX, y: ev.clientY, t: ev.timeStamp, r: el.getBoundingClientRect() };
      el.classList.remove("soltando");
      el.classList.add("moviendo");
      try { el.setPointerCapture(ev.pointerId); } catch (_) { /* el puntero ya no está */ }
    });
    el.addEventListener("pointermove", (ev) => { if (g) mover(puesto.x + ev.clientX - g.x, puesto.y + ev.clientY - g.y); });
    const soltar = (ev) => {
      if (!g) return;
      const { r, t } = g, dx = ev.clientX - g.x, dy = ev.clientY - g.y;
      g = null;
      el.classList.remove("moviendo");
      el.classList.add("soltando");
      const golpe = Math.abs(dx) > 40 && Math.abs(dx) / Math.max(1, ev.timeStamp - t) > 0.6 && Math.abs(dx) > 2 * Math.abs(dy);
      const fuera = r.left + dx + r.width / 2 < 0 || r.left + dx + r.width / 2 > window.innerWidth;
      if (ev.type === "pointerup" && (golpe || fuera)) {
        mover(puesto.x + Math.sign(dx) * window.innerWidth, puesto.y + dy);
        el.style.opacity = "0";
        avisoDescartado = avisoWeb;
        setTimeout(() => { if (avisoVersion === el) quitarAvisoVersion(); }, 200);
        return;
      }
      const dentro = (v, min, max) => Math.max(min, Math.min(max, v));
      puesto = { x: puesto.x + dentro(dx, 8 - r.left, window.innerWidth - 8 - r.right), y: puesto.y + dentro(dy, 8 - r.top, window.innerHeight - 8 - r.bottom) };
      mover(puesto.x, puesto.y);
    };
    el.addEventListener("pointerup", soltar);
    el.addEventListener("pointercancel", soltar);
    // Al girar, o al abrirse el teclado, donde se dejó puede quedar fuera: se mete en la pantalla, sin más.
    const recolocar = () => {
      if (!el.isConnected) { window.removeEventListener("resize", recolocar); return; }
      if (!puesto.x && !puesto.y) return;
      const r = el.getBoundingClientRect();
      const meter = (ini, fin, max) => (ini < 8 ? 8 - ini : fin > max - 8 ? Math.max(8 - ini, max - 8 - fin) : 0);
      puesto = { x: puesto.x + meter(r.left, r.right, window.innerWidth), y: puesto.y + meter(r.top, r.bottom, window.innerHeight) };
      mover(puesto.x, puesto.y);
    };
    window.addEventListener("resize", recolocar);
  }
  function comprobarVersion(yo, arranque) {
    if (!WEB || !yo || !yo.web) return;
    if (yo.web === WEB) { if (avisoVersion) { avisoVersion.remove(); avisoVersion = null; avisoWeb = ""; } return; } // se revirtió: ya no hay nada nuevo
    if (arranque) { recargarVersion(); return; }
    if ((avisoVersion && avisoWeb === yo.web) || avisoDescartado === yo.web) return;
    avisoWeb = yo.web;
    if (!avisoVersion) {
      avisoVersion = h("div", { class: "version-nueva", role: "status" });
      arrastrable(avisoVersion);
      document.body.append(avisoVersion);
      // Su alto cambia con el texto y el ancho: el aviso de encargo se apila debajo según lo que mida.
      const el = avisoVersion;
      new ResizeObserver(() => { if (el.isConnected) document.body.style.setProperty("--alto-version", `${el.offsetHeight}px`); }).observe(el, { box: "border-box" });
    }
    pintarAvisoVersion(yo);
  }
  function revisarVersion() { if (S.dentro && !document.hidden) api(`/api/yo?desde=${encodeURIComponent(WEB)}`).then((yo) => { comprobarVersion(yo, false); pintarSinArrancar(yo.sinArrancar); }).catch(() => null); }
  // Un encargo por voz que se cortó antes de llegar a un agente: un solo aviso, de uno en uno.
  let avisoEncargo = null;
  const encargosAtendidos = new Set(); // lanzados o descartados aquí: un `/api/yo` pedido antes aún los trae
  function pintarSinArrancar(lista) {
    const [primero, ...resto] = (Array.isArray(lista) ? lista : []).filter((e) => !encargosAtendidos.has(e.id));
    if (!primero) { if (avisoEncargo) avisoEncargo.remove(); avisoEncargo = null; return; }
    if (avisoEncargo && avisoEncargo.dataset.de === `${primero.id} ${resto.length}`) return; // no se repinta bajo el dedo
    if (!avisoEncargo) { avisoEncargo = h("div", { class: "encargo-aviso", role: "status" }); document.body.append(avisoEncargo); }
    avisoEncargo.dataset.de = `${primero.id} ${resto.length}`;
    const fallo = h("small", { hidden: true }, "No se pudo. Inténtalo otra vez.");
    const hacer = async (que) => {
      for (const b of botones) b.disabled = true;
      fallo.hidden = true;
      try {
        await api(que(encodeURIComponent(primero.id)), { metodo: "POST" });
        encargosAtendidos.add(primero.id);
        pintarSinArrancar(resto);
      } catch (e) {
        for (const b of botones) b.disabled = false;
        fallo.hidden = false;
      }
    };
    const botones = [
      h("button", { class: "btn pri sm", type: "button", onclick: () => hacer((id) => `/api/encargos/${id}/lanzar`) }, "Lanzarlo"),
      h("button", { class: "btn sm vn-x", type: "button", "aria-label": "Descartar el aviso", onclick: () => hacer((id) => `/api/encargos/${id}/descartar`) }, "×"),
    ];
    avisoEncargo.replaceChildren(
      h("span", { class: "vn-t" },
        h("b", {}, "Tu encargo no llegó a empezar"),
        h("small", {}, primero.titulo),
        resto.length ? h("small", {}, /*tr*/`Y ${resto.length} más`) : null,
        fallo),
      ...botones);
  }
  RELOJ.cada("version", 60 * 1000, revisarVersion);
  window.addEventListener("focus", revisarVersion);

  // tablero.js repinta la cabecera entera: el anillo es un nodo persistente que se vuelve a poner.
  function montarUso(donde) {
    const hueco = EXT.bandeja && EXT.bandeja.huecoUso ? EXT.bandeja.huecoUso() : null; // la Bandeja alternativa, en el móvil
    if (hueco) hueco.replaceChildren(nodoU);
    else if (donde) donde.replaceWith(nodoU);
  }

  // Lo que las extensiones usan de la web (ver `registrarVista`): lo mínimo, sin tocar el resto de app.js.
  // Lo que las extensiones usan de la web: lo mínimo, sin tocar el resto de app.js.
  window.BandejaExt = {
    // Una pestaña propia y bloques dentro de las vistas del núcleo.
    vista: registrarVista,
    anadirVista, quitarVista, // ({id: "p-…", nombre, imagen?}, {montar}) y (id): vistas que van y vienen sin recargar
    // Un paso más en «Empieza por aquí»: `{id, titulo, listo(), hecho(), cuerpo() -> nodos}`. Se puede saltar.
    primerPaso(def) { const i = pasosExt.findIndex((d) => d.id === def.antesDe); pasosExt.splice(i < 0 ? pasosExt.length : i, 0, def); },
    abrirPrimero: (id, hecho) => { pasoAbierto = id; abiertoHecho = !!hecho; }, seguirPrimeros, repintarPrimeros: () => { if (S.listo) pintarListaSesiones(); },
    // `fn(id, quitar, origen)` -> nodo | null: en la cabecera de un chat abierto en un espacio, de qué plugin lleva instrucciones.
    etiquetaEspacio(fn) { EXT.etiquetaEspacio = typeof fn === "function" ? fn : null; },
    borrador: proponerBorrador, // (texto, proyecto?): abre un chat nuevo con ese borrador, sin enviarlo
    borradorPlugin, // (texto): como `borrador`, para crear un plugin: sin proyectos, añade antes el de los plugins
    esperar(promesa) { if (promesa && typeof promesa.then === "function") EXT.esperas.push(promesa); }, // la Bandeja no se marca lista hasta que se resuelva (con tope de 8 s)
    recargarTareas: () => (window.SBT && window.SBT.recargar ? window.SBT.recargar() : Promise.resolve()), // tras cambiar una tarea por su cuenta
    seccion: registrarSeccion, // (lugar: "ajustes" | "directo" | "bandeja", {id, montar(donde, ctx), pintar?(ctx) (solo «bandeja»), cambios?(lista), refrescar?(), ocupado?()})
    cadaSeccion, // (lugar, fn(def)): las secciones de ese lugar, las de ahora y las que lleguen (lo usa el plugin «Reuniones»)
    resumen: pintarResumen, // (id): rehace la línea de una sección plegada de «En directo»
    // Lo que una extensión pone en la Bandeja: `clave` es una clave de `/api/bandeja` (la da `Extension.bandeja`);
    // `tarjeta(datos, bandeja)` devuelve el nodo, y `contar(datos)` (opcional) lo que suma a «pendientes».
    // Opcionales, por empresa: `contarEn(datos, idEmpresa)` (lo que suma al contador de esa empresa) y `scopes(datos)` (las
    // empresas que nombra, para que salgan en el filtro aunque no tengan preguntas).
    itemBandeja(clave, def) {
      if (typeof clave !== "string" || !def || typeof def.tarjeta !== "function") { console.error("bandeja: itemBandeja necesita clave y tarjeta(datos)"); return; }
      EXT.items.set(clave, def);
      S.sucioB = true; // la lista puede estar ya pintada sin ellos, aunque aún no esté todo listo
      if (S.listo) { ponerTitulo(); repintarTablero(); } // el título cuenta también lo que traen estos elementos
    },
    // `fabrica(it)` -> {caja, pendiente(), guardar()}: un control bajo cada pregunta (ver `controlPregunta`).
    controlPregunta(fabrica) {
      EXT.control = typeof fabrica === "function" ? fabrica : null;
      S.npqs = {}; S.sucioB = true; // una tarjeta pintada antes guardó el hueco vacío
      if (S.listo) repintarTablero();
    },
    // Lo mismo para el Feed (cartas.js): `fuente` es "tarea" o "chat" y `it`, su pregunta de `/api/bandeja`.
    hayControlPregunta: () => !!EXT.control,
    controlDeCarta: (fuente, it) => (EXT.control ? controlPregunta(fuente === "chat" ? { id: it.id, chat: chatDe(it) } : { id: it.id }) : null),
    // `fn({que, titulo, clase, autor, pide, etiqueta})` -> {sello, lineas, tira, destruir()} | null: la puntuación
    // de lo que Claude responde o enseña (chat y visuales). `escribiendo()` dice si hay una opinión a medias
    // (como un borrador: no se repinta encima). Sin valorador no se pinta nada.
    valorador(fn, escribiendoFn) { EXT.valorador = typeof fn === "function" ? fn : null; EXT.escribiendo = typeof escribiendoFn === "function" ? escribiendoFn : null; },
    // La Bandeja alternativa (un mazo de tarjetas, p. ej.): sustituye a la lista de la vista Bandeja, que queda a un toque
    // («Ver como <nombre>» / «Lista»). `pintar(donde, ctx)` pinta dentro de `donde` y lo llama cada repintado de la
    // Bandeja (`ctx`: ver `ctxBandeja`: datos, acciones de responder/juzgar/posponer, filtros y `lista()` para volver a la
    // lista). Opcionales: `ocupado()` (arrastrando, con una hoja abierta…: nada se repinta), `ocultas()` (Set de claves
    // de tarjeta ya decididas que esperan su «Deshacer»: no cuentan como pendientes), `enfocar(clave)` (al tocar un aviso
    // o enlazar a una tarea; "" = ninguna en concreto), `huecoUso()` (nodo donde poner el anillo de uso en lugar de la
    // cabecera), `alTocarPestana()` (tocar la pestaña Bandeja estando en ella; devuelve true si hizo algo) y `clase`
    // (clases CSS que lleva el nodo de la Bandeja mientras la alternativa está a la vista; además de `es-alterna`).
    bandeja(def) {
      if (!def || typeof def.pintar !== "function" || typeof def.nombre !== "string") { console.error("bandeja: bandeja necesita nombre y pintar(donde, ctx)"); return; }
      EXT.bandeja = def;
      S.sucioB = true;
      if (S.listo) repintarTablero();
    },
    // `fn()` corre tras iniciar sesión en esta página (no al recargar con la sesión viva): vaciar lo que esperaba la sesión.
    alEntrar(fn) { if (typeof fn === "function") EXT.alEntrar.push(fn); },
    // `fn()` corre cada vez que la web cambia de vista: una extensión que abre algo por encima (un diálogo) lo cierra aquí.
    alCambiarVista(fn) { if (typeof fn === "function") EXT.alCambiarVista.push(fn); },
    // Lo que una extensión añade a las tareas. `etiqueta(t)` -> {texto, titulo?} | null: una etiqueta junto a las de la fila.
    // `accion(t, donde)` -> {texto, titulo?, peligro?, alPulsar()} | null con `donde` "directo" (una tarea en marcha) o "ficha" (su
    // ficha): un botón; `alPulsar` corre al pulsarlo. La extensión llama a `BandejaExt.repintar()` cuando cambia lo que dice.
    // `def`: {etiqueta?(t) -> {texto, titulo?}, accion?(t, donde) -> {texto, titulo?, alPulsar()}, panel?(t) -> Node | Node[] | null}.
    // `panel` va en la ficha de la tarea, bajo sus botones (p. ej. un formulario o un aviso); se pide en cada repintado de la ficha.
    // Tras cambiar una tarea por su cuenta, la extensión llama a `BandejaExt.recargarTareas()`.
    tarea(def) { if (def && (typeof def.etiqueta === "function" || typeof def.accion === "function" || typeof def.panel === "function")) { EXT.tarea.push(def); if (S.listo) repintarTablero(); } },
    // Quién corre de verdad: `def` = {mapa() -> {[idTarea]: {minutos, ultima}} | null, listo() -> boolean}. Con él, una tarea
    // `running` sin proceso (y sin latido reciente) no cuenta como en marcha en «En directo» y sale aparte, «sin proceso».
    // `mapa()` null = aún sin dato. La extensión llama a `BandejaExt.repintar()` cuando cambia quién corre.
    // `alias(viejo, id)`: enlaces, vistas guardadas y avisos de antes que decían `viejo` abren la vista `id` (con `alAbrir("alias", viejo)`).
    alias(viejo, id) { if (typeof viejo === "string" && typeof id === "string" && viejo && viejo !== id) EXT.alias.set(viejo, id); },
    procesos(def) { EXT.procesos = def && typeof def.mapa === "function" ? def : null; if (S.listo) repintarTablero(); },
    // Conversación ligada a algo propio de la extensión (`campo` va en el cuerpo al crear la sesión y se
    // busca en `session.data[campo]` para reabrir la que ya existe).
    hablarDe: (o) => hablarDeExt(o),
    // Lo de la web que las vistas de extensión necesitan.
    // `apiSeguro(ruta, {metodo?, cuerpo, etiqueta?, texto?, seguir?, alGuardar?(cid)})`: como `api` pero por la cola de reintento del móvil (lleva X-Cid;
    // el PC no la repite si ya la aplicó). Devuelve la respuesta, o null si quedó guardada esperando la conexión: quien llama ya la da por hecha.
    api, apiSeguro: (ruta, o) => enviarAccion({ ...(o || {}), ruta }), h, poner, hace, colorCss, aviso, punto, avisoBreve,
    // `enCola()` → los `cid` guardados que aún esperan al PC; `esperarEnvios(ids)` → Promise<{ok, resp}> cuando lo confirma o lo rechaza.
    // Sirven para no dar por hecha (ni devolver al montón) una carta cuya respuesta sigue en la cola.
    enCola, esperarEnvios, sinSalir, recuperado,
    nombreScope, colorScope, logoScope,
    ctxBandeja: () => ctxBandeja(), // lo mismo que recibe la Bandeja alternativa (datos y acciones): una vista propia que reparte las mismas tarjetas
    cargarBandeja: () => cargarBandeja(), repintarBandeja: () => { S.sucioB = true; pintarBandeja(); }, repintar: repintarTablero,
    deAviso: DE_AVISO, // la app se abrió tocando un aviso del Feed: lo primero es enseñarlo
    entranSolas: () => Date.now() < entranHasta, // recién tocado un aviso: lo nuevo no espera tras la píldora
    ponerNumero: () => ponerTitulo(), // cambió lo que enseña el Feed: el «(2)» del título y el del icono
    abrirSesion, hablarDeTarea, escribiendo, pendientes, enfocarTarjeta,
    // (id): lleva a una conversación recién creada, con la lista ya al día.
    abrirConversacion: async (id) => { await cargarSesiones().catch(() => null); abrirSesion(id); },
    pulso: pulsoBandeja, // (tarjeta, boton) -> {fin: Promise, quitar()}: la onda de la firma al contestar en una tarjeta
    persona: () => S.persona || "", // cómo llamar a la persona, si una extensión lo dice
    enMarcha, // () -> {n, objetivo}: tareas en marcha ahora (`en_marcha_n` y `objetivo` de /api/bandeja, si la extensión los da)
    tarjetaPregunta: (o) => window.SBP.tarjeta(o), // = SBP.tarjeta
    tarjetaVisual: (v, o) => window.SBV.tarjeta(v, o), // = SBV.tarjeta
    abrirTarea: (id) => { if (window.SBT) SBT.openTaskSheet(id); },
    irA: (vista) => { if (!window.SBT) return; if (vista === "chat") alPulsarChat(); SBT.setView(vista); },
  };

  // El que se crea hablando (proyecto-nuevo.js): aparece en la app y se abre una conversación en él.
  async function proyectoCreado(id, name) {
    await cargarScopes().catch(() => null);
    if (!S.scopes.some((s) => s.id === id)) S.scopes = [...S.scopes, { id, name, pendientes: 0, modelo: "" }];
    pintarListaSesiones();
    repintarTablero();
    llevarAlBorradorNuevo(S.chat.sesion); // lo que se estaba escribiendo se va con la persona
    conversarEn(id);
  }

  window.SBN = {
    preguntaFicha, campoFecha, proyectoCreado, avisoBreve, icono: iconoVoz,
    // Los proyectos que solo están en el tablero y «Ponerle carpeta» fuera del chat (En directo y Ajustes).
    sinCarpeta: () => (S.puedeAnadir ? S.scopes.filter((s) => s.sinCarpeta) : []),
    async ponerCarpeta(id, alAcabar) {
      if (!sinCarpeta(id)) await cargarScopes().catch(() => null); // acaba de llegar al tablero
      const para = sinCarpeta(id);
      if (para) dialogoProyecto({ para, alConversar: () => { avisoBreve(/*tr*/`«${para.name}» ya tiene carpeta.`); if (alAcabar) alAcabar(); } });
      else if (alAcabar) alAcabar(); // ya se la pusieron en otro sitio
    },
    momentoTarjeta, huecoTarjeta, // telemetria.js: cuándo puede salir su tarjeta y dónde
    cada: (nombre, ms, fn, opciones) => RELOJ.cada(nombre, ms, fn, opciones),
    api, apiSeguro: (ruta, o) => enviarAccion({ ...(o || {}), ruta }), apartados, pintarPend, enviarPendiente, olvidarPendiente, sinEnviar: sinConfirmar, arrancar, montar, montada, cambios, h, poner, dictado, vozPosible, sobreCuadro, hace, colorCss, escribiendo, campoEnUso, aplazar, soltarPulsacion, pendientes, enMarcha, enfocarTarjeta, hablarDeTarea,
    valorador: (opts) => (EXT.valorador ? EXT.valorador(opts) : null), // Lo da la extensión (`BandejaExt.valorador`)
    sesionAbierta: () => S.chat.sesion, // valoraciones: de qué proyecto es lo valorado en el chat
    vistasExt, // las vistas de extensión registradas (tablero.js las añade al menú)
    hayEnMarcha, // () -> bool: una tarea o una conversación en marcha
    irAAjustes, // ("modelos" | "permisos" | "versiones", opciones de setView)
    logo: () => S.logo || "", // el logo que da una extensión (`Extension.logo`), si lo hay
    asignadoDe: (id) => (S.scopes.find((s) => s.id === id) || {}).asignado || 0, // tablero.js: el orden de los proyectos
    esProyecto: (id) => S.scopes.some((s) => s.id === id),
    // Se quitó o se recuperó uno en Ajustes: la barra, el filtro y las listas se ponen al día sin recargar.
    proyectosCambiados: () => cargarScopes().then(() => { revisarFiltro(); pintarListaSesiones(); return repintarTablero(); }).catch(() => null),
    nombreScope, hayVista: (id) => EXT.registro.has(id), // bienvenida.js: sus posts del Feed
    tareasDeClaude: () => !!S.tareasDeClaude, // tablero.js: «Que la haga Claude» y el nombre del responsable
    // La vista que recoge a una antigua (o la misma si no hay alias) y si hubo cambio.
    vistaAlias: (v) => (EXT.alias.has(v) ? EXT.alias.get(v) : v),
    procesos: () => EXT.procesos, // lo que dio `BandejaExt.procesos` (o null): quién corre de verdad
    // Lo que las vistas de extensión dicen del menú: una insignia (`insignia()` -> {n?, punto?, titulo?} | null) y qué hacer
    // al abrirlas desde la barra (`alAbrir("barra")`). Un fallo de la extensión no rompe el menú.
    insigniaVista: (id) => {
      const d = EXT.registro.get(id);
      if (!d || typeof d.insignia !== "function") return null;
      try { const x = d.insignia(); return x && typeof x === "object" ? x : null; } catch (e) { console.error("bandeja: insignia", id, e); return null; }
    },
    alAbrirVista: (id, origen, vieja) => {
      const abrir = () => {
        const d = EXT.registro.get(id);
        if (d && typeof d.alAbrir === "function") { try { d.alAbrir(origen, vieja); } catch (e) { console.error("bandeja: alAbrir", id, e); } }
      };
      if (pendienteDeVista(id)) cargarDemanda(id).then(abrir); else abrir(); // una vista de demanda aún sin cargar lo sabrá al cargar
    },
    // Tocar la pestaña Bandeja estando en ella: la Bandeja alternativa puede abrir sus opciones (true = lo hizo).
    alTocarBandeja: () => {
      if (S.vistaB !== "alterna" || !EXT.bandeja || typeof EXT.bandeja.alTocarPestana !== "function") return false;
      try { return !!EXT.bandeja.alTocarPestana(); } catch (e) { console.error("bandeja: alTocarPestana", e); return false; }
    },
    // `BandejaExt.tarea`: etiquetas y botones que las extensiones añaden a las tareas (tablero.js los pinta).
    etiquetasTarea: (t) => {
      const out = [];
      for (const d of EXT.tarea) {
        if (typeof d.etiqueta !== "function") continue;
        try { const x = d.etiqueta(t); if (x && typeof x.texto === "string" && x.texto) out.push({ texto: x.texto, titulo: typeof x.titulo === "string" ? x.titulo : "" }); }
        catch (e) { console.error("bandeja: etiqueta de la tarea", e); }
      }
      return out;
    },
    accionesTarea: (t, donde) => {
      const out = [];
      EXT.tarea.forEach((d, i) => {
        if (typeof d.accion !== "function") return;
        try { const x = d.accion(t, donde); if (x && typeof x.texto === "string" && x.texto && typeof x.alPulsar === "function") out.push({ i, texto: x.texto, titulo: typeof x.titulo === "string" ? x.titulo : "", peligro: x.peligro === true }); }
        catch (e) { console.error("bandeja: acción de la tarea", e); }
      });
      return out;
    },
    panelesTarea: (t) => {
      const out = [];
      for (const d of EXT.tarea) {
        if (typeof d.panel !== "function") continue;
        try { const x = d.panel(t); for (const n of [].concat(x || [])) if (n instanceof Node) out.push(n); }
        catch (e) { console.error("bandeja: panel de la tarea", e); }
      }
      return out;
    },
    pulsarAccionTarea: (i, t, donde) => {
      const d = EXT.tarea[i];
      if (!d || typeof d.accion !== "function") return;
      try { const x = d.accion(t, donde); if (x && typeof x.alPulsar === "function") x.alPulsar(); } catch (e) { console.error("bandeja: pulsar la acción de la tarea", e); }
    },
    secciones: montarSecciones, // (lugar, host, ctx, persistente, filtro): las secciones de extensión de una vista del núcleo
    refrescarSecciones, seccionesOcupadas, // (lugar): al entrar en la vista y cada minuto; ¿hay una sección con algo en la mano?
    // Tras un mando que arranca o para tareas: el número del menú, a la vez que la lista.
    recargarBandeja: () => cargarBandeja().then((cambio) => (cambio ? repintarTablero() : null)).catch(() => null),
    esperando: esperandoDe, abrirSesion, // La pastilla «Esperando tu respuesta» del tablero
    terminadas: () => (S.chat.enMenu = terminadas()), // lo que pinta el menú, para saber si repintarlo
    montarUso, conversacion, irAConversacion, alPulsarChat, hojaChat, cerrarHoja,
    // El nivel abierto dentro de una vista de extensión (`nivel()` / `ponerNivel(p)`): su entrada del historial.
    nivel: (id) => EXT.registro.get(id)?.nivel?.() || null,
    ponerNivel: (id, p) => EXT.registro.get(id)?.ponerNivel?.(p),
    dictado, controlAdjuntos, liberarPrevias, // El dictado y el control de adjuntos del chat, también en «Otra…» de las tarjetas
    scopeChat: () => { const s = sesion(S.chat.sesion); return s && s.data ? s.data.scope || null : null; }, // El repo de un `#123`
    alSoltar: (fn) => { S.alSoltar.add(fn); },
    listaPorRepintar: () => { S.sucioB = true; }, // tablero.js: llegaron los proyectos de /api/datos (su color y su nombre)
    dentro: () => S.dentro,
    vistaCambia: () => { setTimeout(abrirFeed, 0); for (const fn of EXT.alCambiarVista) { try { fn(); } catch (e) { console.error("bandeja: alCambiarVista", e); } } },
  };
})();
