"use strict";
// La lógica del mazo de la bandeja que no toca el DOM: qué tarjetas hay y en qué orden,
// qué decide un gesto, las horas de «Más tarde» y las cuentas del zoom. mazo.js la usa desde
// `window.SBM_PURO`; tests/js/mazo.test.js la carga con `require` y la ejercita con `node --test`.
(function (root) {
  const HORA = 3600e3;
  const URGENTE_H = 48; // un plazo a menos de 48 h sube la tarjeta al principio
  const ESPERA_LARGA = 3; // días esperando (como en la bandeja de siempre)

  // --- el mazo ---------------------------------------------------------------------------------
  // Una tarjeta es `{ key, tipo, scope, since, due, concepto, dias, colgadas, horizonte, ... , dato }`: `tipo` es
  // `pregunta` (de una tarea), `chat` (pregunta con botones de una conversación), `imagen` o el de una extensión (`registrar`). `dato` es el objeto del
  // servidor, tal cual.
  // ¿Sale con el filtro de empresa `filtro`? Lo de todos los proyectos (`*`) o de varios que la incluyen, sí.
  const deEmpresa = (x, filtro) => !filtro || x.scope === filtro || x.scope === "*" || (x.scopes || []).some((s) => s === "*" || s === filtro);
  // Una petición de permiso: su pregunta lleva `permiso` (lo guarda el servidor) o, en una antigua, el encabezado «Permiso».
  const esPermiso = (qs) => { const q = (qs || [])[0]; return !!q && (!!q.permiso || /^permiso$/i.test(String(q.header || "").trim())); };
  // Lo que una extensión añade al Mazo (`registrar`): sus tarjetas, su urgencia y su orden, su tipo de carta.
  const EXT = { tarjetas: [], urgencia: [], cubo: [], tipoCarta: [] };
  function registrar(ext) { for (const k of Object.keys(EXT)) if (ext && typeof ext[k] === "function") EXT[k].push(ext[k]); }
  function tarjetas(b, filtro) {
    const fil = (it) => !filtro || it.scope === filtro;
    const out = [];
    for (const it of (b && b.preguntas) || []) if (fil(it)) out.push({ key: it.key, tipo: "pregunta", scope: it.scope, since: it.since, due: it.due || null, concepto: false, dias: 0, colgadas: it.colgadasTotal || 0, dato: it });
    for (const it of (b && b.preguntas_chat) || []) if (fil(it)) out.push({ key: it.key, tipo: "chat", scope: it.scope, since: it.since, due: null, concepto: !!it.conImagen, dias: it.diasEsperando || 0, colgadas: it.colgadasTotal || 0, permiso: esPermiso(it.questions), dato: it });
    for (const it of (b && b.visuales_por_juzgar) || []) if (fil(it)) out.push({ key: it.key, tipo: "imagen", scope: it.scope, since: it.since, due: null, concepto: false, dias: 0, dato: it });
    for (const f of EXT.tarjetas) out.push(...f(b, filtro, { fil, deEmpresa }));
    return out;
  }

  // --- urgencia de respuesta ----------------------------------------------------------------------------
  // La calcula el código, nunca el modelo: un plazo a menos de 48 h (o vencido) es urgente (nivel 0); lo que
  // frena trabajo o lleva días esperando, nivel 1; el resto, sin prisa (nivel 2). El orden del mazo (`cubo`) y la
  // etiqueta de la tarjeta salen de aquí: no pueden decir cosas distintas.
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  function plazo(due) {
    if (!due) return NaN;
    return Date.parse(String(due).length <= 10 ? `${due}T23:59:59` : due);
  }
  // Los días son de calendario en Madrid: «mañana» es el día siguiente, no «dentro de 24 a 48 h».
  const ZONA = "Europe/Madrid";
  const diaDe = (ms) => new Intl.DateTimeFormat("en-CA", { timeZone: ZONA, year: "numeric", month: "2-digit", day: "2-digit" }).format(ms);
  const diasEntre = (a, b) => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / (24 * HORA));
  function nombreDia(ms) {
    const p = Object.fromEntries(new Intl.DateTimeFormat("es-ES", { timeZone: ZONA, weekday: "long", day: "numeric" }).formatToParts(ms).map((x) => [x.type, x.value]));
    return `${p.weekday} ${p.day}`;
  }
  function urgencia(t, ahora) {
    for (const f of EXT.urgencia) { const u = f(t, ahora); if (u) return u; }
    const d = plazo(t.due);
    if (isFinite(d) && d - ahora < URGENTE_H * HORA) {
      const h = (d - ahora) / HORA;
      if (h < 0) return { nivel: 0, texto: "Urgente · vencida" };
      const soloDia = String(t.due).length <= 10; // una fecha sin hora ya es un día de calendario
      const dias = diasEntre(diaDe(ahora), soloDia ? String(t.due) : diaDe(d));
      if (dias <= 0) return { nivel: 0, texto: soloDia ? "Urgente · vence hoy" : `Urgente · vence en ${Math.max(1, Math.ceil(h))} h` };
      if (dias === 1) return { nivel: 0, texto: "Urgente · vence mañana" };
      return { nivel: 0, texto: `Urgente · vence el ${nombreDia(d)}` };
    }
    if (t.permiso) return { nivel: 1, texto: "Frena la conversación" };
    if (t.colgadas > 0) return { nivel: 1, texto: `Frena ${plural(t.colgadas, "tarea", "tareas")}` };
    if (t.concepto) return { nivel: 1, texto: "Frena al equipo" };
    if (t.dias >= ESPERA_LARGA) return { nivel: 1, texto: `Espera ${t.dias} días` };
    if (t.horizonte === "dia") return { nivel: 1, texto: "Para hoy" };
    if (t.horizonte === "semana") return { nivel: 1, texto: "Para esta semana" };
    return { nivel: 2, texto: "Sin prisa" };
  }

  // Lo urgente primero (plazo vencido o a menos de 48 h), luego lo que frena al equipo o lleva días esperando;
  // dentro de cada grupo, por plazo y, si no, la más antigua.
  const cubo = (t, ahora) => { for (const f of EXT.cubo) { const c = f(t, ahora); if (c !== null && c !== undefined) return c; } return urgencia(t, ahora).nivel; };
  function ordenar(lista, ahora) {
    const ms = (v) => { const d = Date.parse(v || ""); return isFinite(d) ? d : Infinity; };
    return lista.map((t) => ({ t, c: cubo(t, ahora) })).sort((a, b) => a.c - b.c || ms(a.t.due) - ms(b.t.due) || ms(a.t.since) - ms(b.t.since) || (a.t.key < b.t.key ? -1 : 1)).map((x) => x.t);
  }

  // --- las etiquetas de la tarjeta ------------------------------------------------------------------
  // La fila de arriba de cada tarjeta: proyecto, urgencia de respuesta y tipo de carta. Todo sale de los datos.
  const limpiaOpcion = (txt) => String(txt || "").replace(/^\s*[A-Za-z0-9][).:]\s+/, "").replace(/\s*\((?:recomendada|recommended)\)\s*$/i, "").trim();
  const esSi = (txt) => /^(s[ií]|yes)(?![\p{L}\p{N}])/iu.test(txt);
  const esNo = (txt) => /^no(?![\p{L}\p{N}])/iu.test(txt);
  // Exactamente dos opciones, una que empieza por Sí y otra por No (en cualquier orden).
  function esSiNo(opciones) {
    const l = (opciones || []).map((o) => limpiaOpcion(typeof o === "string" ? o : o && o.label));
    return l.length === 2 && ((esSi(l[0]) && esNo(l[1])) || (esNo(l[0]) && esSi(l[1])));
  }
  // `paso`: la pregunta que se ve en una tarjeta de conversación con varias (la primera por defecto).
  function tipoCarta(t, paso) {
    if (t.tipo === "imagen") return { id: "imagen", texto: `${{ video: "Vídeo", html: "HTML", pdf: "PDF", url: "Enlace" }[(t.dato || {}).clase] || "Imagen"} por juzgar` };
    for (const f of EXT.tipoCarta) { const r = f(t, paso); if (r) return r; }
    const it = t.dato || {};
    const qs = t.tipo === "chat" ? it.questions || [] : [];
    const q = t.tipo === "chat" ? qs[Math.max(0, Math.min(paso || 0, qs.length - 1))] || {} : {};
    const opciones = t.tipo === "chat" ? q.options || [] : it.options || [];
    if (/^rumbo$/i.test(String(q.header || "").trim())) return { id: "rumbo", texto: "Rumbo" };
    if (t.permiso || esPermiso([q])) return { id: "permiso", texto: "Permiso (Sí/No)" };
    if (q.informativo === true) return { id: "informativo", texto: "Informativo" };
    if (t.concepto || opciones.some((o) => o && typeof o === "object" && "imagen" in o)) return { id: "imagen-opciones", texto: "Elige imagen" };
    if (q.multiSelect) return { id: "multiple", texto: "Varias opciones" };
    if (esSiNo(opciones)) return { id: "sino", texto: "Sí / No" };
    return { id: "opciones", texto: "Opción múltiple" };
  }
  function etiquetas(t, ahora, paso) {
    const scope = t.scope || "";
    const scopes = (t.dato && t.dato.scopes) || [];
    return {
      proyecto: { scope, todos: scope === "*", mas: scope !== "*" ? Math.max(0, scopes.length - 1) : 0 },
      urgencia: urgencia(t, ahora),
      tipo: tipoCarta(t, paso),
    };
  }

  // Los tipos de tarjeta a los que el usuario dijo «esto no me lo preguntes» no entran en el Mazo (el servidor
  // manda sus ids en `mazo_prefs.no_preguntar`, los mismos de `tipoCarta`). Siguen en la Lista; aquí solo se cuentan.
  function sinSilenciadas(lista, silenciados) {
    const fuera = new Set(silenciados || []);
    if (!fuera.size) return { lista, ocultas: 0 };
    const dentro = lista.filter((t) => !fuera.has(tipoCarta(t).id));
    return { lista: dentro, ocultas: lista.length - dentro.length };
  }

  // --- gestos ------------------------------------------------------------------------------------
  const UMBRAL_X = 96; // px que hay que arrastrar a un lado para decidir
  const UMBRAL_Y = 84; // y hacia arriba para dejarla para más tarde
  const VEL = 0.55; // px/ms: un gesto rápido decide aunque sea corto

  // Hacia dónde va el arrastre: `{ accion, p }`, con `p` de 0 a 1 (cuánto le falta al umbral: da la
  // opacidad del sello). Arriba solo cuenta si el movimiento es más vertical que horizontal.
  // `conAbajo` (el móvil): arrastrar hacia abajo abre «Opciones»; sin él, abajo no cuenta.
  function direccion(dx, dy, conAbajo) {
    const arriba = dy < 0 && -dy > Math.abs(dx) * 1.1;
    if (arriba) return { accion: "mastarde", p: Math.min(1, -dy / UMBRAL_Y) };
    if (conAbajo && dy > 0 && dy > Math.abs(dx) * 1.1) return { accion: "opciones", p: Math.min(1, dy / UMBRAL_Y) };
    if (Math.abs(dx) < 4) return { accion: null, p: 0 };
    return { accion: dx > 0 ? "aceptar" : "descartar", p: Math.min(1, Math.abs(dx) / UMBRAL_X) };
  }
  // Al soltar: la acción si se pasó el umbral (o el gesto fue rápido), o null (vuelve a su sitio).
  function soltar(dx, dy, vx, vy, conAbajo) {
    const d = direccion(dx, dy, conAbajo);
    if (!d.accion) return null;
    if (d.p >= 1) return d.accion;
    if (d.accion === "opciones") return vy > VEL && dy > 24 ? "opciones" : null;
    const rapido = d.accion === "mastarde" ? -vy > VEL && -dy > 24 : Math.abs(vx) > VEL && Math.abs(dx) > 32;
    return rapido && ((d.accion === "aceptar" && vx > 0) || (d.accion === "descartar" && vx < 0) || d.accion === "mastarde") ? d.accion : null;
  }

  // --- más tarde ---------------------------------------------------------------------------------
  const dosDig = (n) => String(n).padStart(2, "0");
  const horaTxt = (d) => `${dosDig(d.getHours())}:${dosDig(d.getMinutes())}`;
  function aLas(base, h) { const d = new Date(base); d.setHours(h, 0, 0, 0); return d; }
  // «En 1 h», «Esta tarde» (17:00, solo si falta más de 45 min) y «Mañana» (9:00).
  function horasMasTarde(ahora) {
    const ya = new Date(ahora);
    const una = new Date(ya.getTime() + HORA);
    const tarde = aLas(ya, 17);
    const manana = aLas(new Date(ya.getTime() + 24 * HORA), 9);
    const out = [{ id: "1h", etiqueta: "En 1 h", detalle: horaTxt(una), hasta: una }];
    if (tarde.getTime() - ya.getTime() > 45 * 60e3 && tarde.getTime() > una.getTime()) out.push({ id: "tarde", etiqueta: "Esta tarde", detalle: horaTxt(tarde), hasta: tarde });
    out.push({ id: "manana", etiqueta: "Mañana", detalle: "09:00", hasta: manana });
    return out;
  }

  // --- preguntas -----------------------------------------------------------------------------------
  const etiquetaConfirmar = (n, multi, ultima) => (!ultima ? "Siguiente" : multi && n > 0 ? `Confirmar ${n} ${n === 1 ? "elegida" : "elegidas"}` : "Confirmar");

  // «A) 9 € al mes: más altas, menos margen» → título «9 € al mes» y efecto «más altas, menos margen».
  // Las opciones de las preguntas de tareas son prosa de un agente: sin separador, todo es título.
  function partirOpcion(texto) {
    const limpio = String(texto || "").replace(/^\s*[A-Za-z0-9][).:]\s+/, "").trim();
    const m = /\s(?:—|–|-|→)\s|:\s/.exec(limpio);
    if (!m) return { titulo: limpio, efecto: "" };
    return { titulo: limpio.slice(0, m.index).trim(), efecto: limpio.slice(m.index + m[0].length).trim() };
  }
  // La recomendada, primero (sin perder su índice original: es lo que se manda al responder).
  const recomendadaPrimero = (ops) => ops.map((o, i) => ({ ...o, i })).sort((a, b) => Number(!!b.rec) - Number(!!a.rec) || a.i - b.i);

  // --- zoom ----------------------------------------------------------------------------------------
  // Las cuentas comunes con el visor de visuales (web/visor-puro.js): en el navegador ya está cargado.
  const { ZOOM_MIN, ZOOM_MAX, limitar, zoomEn, dobleToque } = root.SBZ || require("../web/visor-puro.js");
  const fmtZoom = (z) => `${(Math.round(z * 10) / 10).toLocaleString("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}×`;
  // El rectángulo que se ve, en fracciones (0-1) de la imagen: para el minimapa.
  function visor(e, vw, vh, iw, ih) {
    const w = Math.min(1, vw / (iw * e.z)), h = Math.min(1, vh / (ih * e.z));
    const x = 0.5 - e.x / (iw * e.z) - w / 2, y = 0.5 - e.y / (ih * e.z) - h / 2;
    return { x: Math.max(0, Math.min(1 - w, x)), y: Math.max(0, Math.min(1 - h, y)), w, h };
  }
  // El desplazamiento que lleva el visor a una posición (fracciones del centro) tocada en el minimapa.
  function centrarEn(e, fx, fy, vw, vh, iw, ih) {
    return limitar({ z: e.z, x: (0.5 - fx) * iw * e.z, y: (0.5 - fy) * ih * e.z }, vw, vh, iw, ih);
  }

  const API = { deEmpresa, esPermiso, partirOpcion, recomendadaPrimero, tarjetas, ordenar, sinSilenciadas, tipoCarta, cubo, urgencia, etiquetas, esSiNo, direccion, soltar, UMBRAL_X, UMBRAL_Y, horasMasTarde, registrar, etiquetaConfirmar, fmtZoom, limitar, zoomEn, dobleToque, visor, centrarEn, ZOOM_MIN, ZOOM_MAX };
  root.SBM_PURO = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
