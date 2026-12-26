"use strict";
// El Mazo de cartas: la lógica que no toca el DOM. Reparte lo que la Bandeja ya tiene en los 9 tipos de
// carta, lo agrupa por proyecto y dice qué se puede contestar en cada tipo. cartas.js la usa desde `window.SBC_PURO`;
// tests/js/cartas.test.js la carga con `require` y la ejercita con `node --test`.
// Nombre interno `cartas`: «mazo» es el nombre de las colecciones `mazo` y `mazo_entradas`.
(function (root) {
  const PASOS = root.SBPASOS || require("../web/pasos.js"); // en la web lo carga index.html
  // --- los tipos del núcleo (una extensión añade los suyos con `registrarTipo`): sello (color), nombre y respuestas fijas ----------------------------------------------------
  // `sello` es el color del lacre; `respuestas` lo que se puede contestar (la Pregunta trae A-D y «Otra…» de su dato).
  const TIPOS = {
    pregunta: { id: "pregunta", nombre: "Pregunta", sello: "#2a63e8", detalle: "Eliges una de 2 a 4 opciones", respuestas: ["A-D", "Otra…"] },
    sino: { id: "sino", nombre: "Sí / No", sello: "#c42b22", detalle: "Una decisión cerrada", respuestas: ["Sí", "No", "No importa"] },
    accion: { id: "accion", nombre: "Acción en tu PC", sello: "#e0a13a", detalle: "Algo que solo puedes hacer tú en tu ordenador", respuestas: ["Hecho", "Ahora no"] },
    demostracion: { id: "demostracion", nombre: "Demostración", sello: "#1fa855", detalle: "La IA te enseña algo hecho", respuestas: ["Visto", "No me importa"] },
  };
  const ORDEN = ["pregunta", "sino", "accion", "demostracion"];

  // --- el color de cada proyecto (canto del montón y lomo de la carta). Sin morado. --------------------------------
  // Tres paradas por proyecto (el lomo es un degradado). Los que no tienen color propio toman uno por su nombre.
  const COLORES = {
    "*": { a: "#cfc9bd", b: "#e9e6df", c: "#fbfaf6" }, // «Para todos»: perla neutra, de ningún proyecto
  };
  // Una extensión (o el usuario) da color propio a sus proyectos: `{ scope: { a, b, c } }`.
  const registrarColores = (colores) => { Object.assign(COLORES, colores || {}); };
  // El logo de cada proyecto (lo da una extensión): `{ scope: ruta }`, solo rutas de esta web. Sin logo se pinta su inicial.
  const LOGOS = {};
  const registrarLogos = (logos) => { for (const [s, r] of Object.entries(logos || {})) if (/^\/(ext|static)\/[\w./-]+\.(svg|png)$/.test(String(r))) LOGOS[s] = r; };
  const logoProyecto = (scope) => (Object.hasOwn(LOGOS, String(scope || "")) ? LOGOS[scope] : null);
  // Sin morado: ni violeta (260-300°) ni índigo (240-260°). Verdes, azules, ámbares, corales y arenas.
  const RESERVA = [
    { a: "#2f9d8f", b: "#6fd4c0", c: "#bfeede" },
    { a: "#d9743c", b: "#f4ab62", c: "#f8d2a6" },
    { a: "#4a8fd6", b: "#7cc2ee", c: "#c9e6f8" },
    { a: "#c9573f", b: "#f08a6e", c: "#f8c6b4" },
    { a: "#8a9a3b", b: "#bcd062", c: "#e3edb4" },
  ];
  function hash(s) { let h = 0; for (const ch of String(s)) h = (h * 31 + ch.charCodeAt(0)) >>> 0; return h; }
  function colorProyecto(scope) {
    const s = String(scope || "");
    return COLORES[s] || RESERVA[hash(s) % RESERVA.length];
  }
  // Contraste WCAG entre dos colores #rrggbb: el texto del lomo tiene que leerse sobre todo su degradado.
  function luminancia(hex) {
    const n = parseInt(String(hex).replace("#", ""), 16);
    const c = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function contraste(x, y) {
    const a = luminancia(x), b = luminancia(y);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  }
  // El color de texto (blanco o casi negro) que más se lee sobre un fondo: el de las píldoras de tipo.
  const tintaSobre = (hex) => (contraste(hex, "#ffffff") >= contraste(hex, "#08090b") ? "#ffffff" : "#08090b");
  // El matiz (0-360) de un #rrggbb: para comprobar que ningún color del mazo cae en el morado.
  function matiz(hex) {
    const n = parseInt(String(hex).replace("#", ""), 16);
    const r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
    if (!d) return 0;
    const h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return Math.round(((h * 60) + 360) % 360);
  }

  // --- texto de las opciones -----------------------------------------------------------------------------------------
  const REC = /\s*\((?:recomendada|recommended)\)\s*$/i;
  const esRec = (t) => REC.test(String(t || ""));
  const quitaLetra = (t) => String(t || "").replace(/^\s*[A-Za-z0-9][).:]\s+/, "");
  const quitaRec = (t) => String(t || "").replace(REC, "").trim(); // lo que se manda al contestar: igual que la Bandeja
  const limpia = (t) => quitaLetra(String(t || "").replace(REC, "")).trim();
  // «A) 9 € al mes: más altas, menos margen» → título «9 € al mes» y efecto «más altas, menos margen».
  function partirOpcion(texto) {
    const limpio = limpia(texto);
    const m = /\s(?:—|–|-|→)\s|:\s/.exec(limpio);
    if (!m) return { titulo: limpio, efecto: "" };
    return { titulo: limpio.slice(0, m.index).trim(), efecto: limpio.slice(m.index + m[0].length).trim() };
  }
  const esSi = (t) => /^(s[ií]|yes)(?![\p{L}\p{N}])/iu.test(t);
  const esNo = (t) => /^no(?![\p{L}\p{N}])/iu.test(t);
  // Exactamente dos opciones: una que empieza por Sí y otra por No (en cualquier orden).
  function esSiNo(opciones) {
    const l = (opciones || []).map((o) => limpia(typeof o === "string" ? o : o && o.label));
    return l.length === 2 && ((esSi(l[0]) && esNo(l[1])) || (esNo(l[0]) && esSi(l[1])));
  }
  // La petición de permiso de una sesión (`pedir_permiso`): Sí, esta vez / Sí, siempre / No.
  const esPermiso = (q) => !!q && (!!q.permiso || /^permiso$/i.test(String(q.header || "").trim()));

  // --- de dónde sale cada carta -----------------------------------------------------------------------------------------
  // `fuente`: "tarea" (la pregunta de una tarea), "chat" (una pregunta con botones), "visual" (una imagen por juzgar),
  // "aprendizaje", "objetivo", "oportunidad", "recordatorio" y "reparto". Función pura: mismo dato, mismo tipo.
  function tipoDe(fuente, dato) {
    const it = dato || {};
    if (fuente === "visual") return "demostracion";
    if (TIPO_DE_FUENTE[fuente]) return TIPO_DE_FUENTE[fuente];
    if (fuente === "aviso") return "demostracion"; // lo que el editor decidió sin el usuario: se lee y se da por visto
    if (fuente === "tarea") return esSiNo(it.options || []) ? "sino" : "pregunta";
    // una pregunta con botones de una conversación: manda la primera pregunta
    const q = (it.questions || [])[0] || {};
    if (q.informativo === true && (it.questions || []).length === 1) return "demostracion"; // un aviso para leer: «Visto»
    if (q.bloqueoPc === true && (it.questions || []).length === 1) return "accion"; // lo que se hace a mano en el ordenador no es una pregunta
    if (esPermiso(q)) return "sino";
    if (q.multiSelect) return "pregunta";
    if ((it.questions || []).length === 1 && esSiNo(q.options || [])) return "sino";
    return "pregunta";
  }

  // --- la carta: lo mismo para todas las fuentes ------------------------------------------------------------------------
  const ID_VISUAL = /^[0-9a-f]{32}$/;
  const juntar = (...partes) => partes.filter((p) => p && String(p).trim()).map((p) => String(p).trim());
  const fechaCorta = (v) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v || ""));
    if (!m) return "";
    const meses = [/*tr*/"ene", /*tr*/"feb", /*tr*/"mar", /*tr*/"abr", /*tr*/"may", /*tr*/"jun", /*tr*/"jul", /*tr*/"ago", /*tr*/"sep", /*tr*/"oct", /*tr*/"nov", /*tr*/"dic"];
    return `${Number(m[3])} ${meses[Number(m[2]) - 1]}`;
  };
  const LARGO = 120; // un enunciado más largo no cabe de título: manda el título de la tarea
  const medioDe = (v) => (v && typeof v === "object" && ID_VISUAL.test(String(v.id || "")) && ["imagen", "video", "html", "pdf", "url"].includes(v.clase) ? { clase: v.clase, id: v.id, titulo: v.titulo || "", origen: v.origen || null, ...(v.clase === "pdf" ? { vista: !!v.vista, nombre: v.nombre || "" } : v.clase === "url" ? { url: v.url || "" } : {}) } : null);
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

  // Las líneas «Etiqueta: texto» del detalle. Las que escribe este fichero llegan ya en el idioma de la app; las del
  // servidor o de una extensión, en español: la expresión acepta las dos, y sale de literales para que se traduzca con ellos.
  const ETIQUETAS_ES = [/*id*/"Por qué", /*id*/"Hicimos", /*id*/"Necesito", /*id*/"Desbloquea", /*id*/"Si no contestas", /*id*/"Hipótesis", /*id*/"Sirve a", /*id*/"Ejemplo", /*id*/"Decidir", /*id*/"Esperan tu respuesta"];
  const ETIQUETAS_APP = [/*tr*/"Por qué", /*tr*/"Hicimos", /*tr*/"Necesito", /*tr*/"Desbloquea", /*tr*/"Si no contestas", /*tr*/"Hipótesis", /*tr*/"Sirve a", /*tr*/"Ejemplo", /*tr*/"Decidir", /*tr*/"Esperan tu respuesta"];
  const ETIQUETAS = new RegExp(`^(${[...new Set([...ETIQUETAS_ES, ...ETIQUETAS_APP])].join("|")}):\\s*([\\s\\S]*)$`);
  // «Hicimos: …», «Necesito: …» y «Desbloquea: …» (y las demás con su etiqueta) se leen como una tabla; el resto, suelto.
  function partirDetalle(c) {
    const filas = [], sueltas = [];
    for (const t of c.detalle || []) { const m = ETIQUETAS.exec(String(t)); if (m) filas.push({ k: m[1], v: m[2].trim() }); else sueltas.push(String(t)); }
    filas.push(...(c.filas || [])); // las que un tipo ya da partidas (una por proyecto en el Rumbo)
    // Una carta redactada por el editor siempre enseña qué se hizo: si el equipo no lo contó, lo dice.
    if (c.editor === "publicada" && !c.dato.redaccion.fija) {
      const hicimos = /*tr*/"Hicimos";
      if (!filas.some((f) => f.k === hicimos || f.k === /*id*/"Hicimos")) filas.unshift({ k: hicimos, v: "El equipo no ha contado qué hizo", vacio: true });
    }
    return { filas, sueltas };
  }

  // La redacción del editor del Mazo (`it.redaccion`) sustituye lo que se ve de la carta, nunca lo que se manda al
  // contestar (`texto` de cada opción). Sin redacción con título, la carta es la de siempre.
  const redaccionDe = (it) => (it && it.redaccion && typeof it.redaccion === "object" && String(it.redaccion.titulo || "").trim() ? it.redaccion : null);
  // Los pasos y las opciones se reescriben solo si la redacción tiene los mismos pasos y las mismas opciones por paso. Y un paso
  // solo se reescribe si la recomendada de la redacción es la misma (mismo índice) que la del original: el texto se empareja por
  // posición, y si el modelo reordenó las opciones una etiqueta acabaría sobre la respuesta de otra. Ante la duda, el paso original.
  const mismasRec = (op, r) => {
    const rr = r.map((x, k) => (esRec(x && x.label) ? k : -1)).filter((k) => k >= 0);
    const orig = op.map((o, k) => (o.rec ? k : -1)).filter((k) => k >= 0);
    return rr.length <= 1 && rr.length === orig.length && rr.every((k, j) => k === orig[j]);
  };
  function conRedaccionEnPasos(pasos, red) {
    const rp = Array.isArray(red.pasos) ? red.pasos : [];
    const coincide = rp.length === pasos.length && pasos.every((p, i) => rp[i] && Array.isArray(rp[i].opciones) && rp[i].opciones.length === p.opciones.length);
    if (!coincide) return pasos;
    return pasos.map((p, i) => {
      if (!mismasRec(p.opciones, rp[i].opciones)) return p;
      return {
        ...p,
        pregunta: String(rp[i].pregunta || "").trim() || p.pregunta,
        opciones: p.opciones.map((o, k) => {
          const r = rp[i].opciones[k] || {};
          const label = quitaRec(r.label);
          return { ...o, label: label || o.label, efecto: r.efecto != null && String(r.efecto).trim() ? String(r.efecto) : o.efecto };
        }),
      };
    });
  }
  // Lo que cambia en la carta (título, subtítulo, Hicimos/Necesito/Desbloquea, pasos, enlace, ficha y tema) cuando hay redacción.
  function conRedaccion(carta, red) {
    if (!red) return { ...carta, enlace: null, ficha: [], tema: "" };
    // Un permiso, un bloqueo del PC o un aviso (`fija: true`, que pone el código y no el modelo) se leen enteros: su redacción
    // fija recorta la pregunta y no lleva el «por qué» ni «Si no contestas». Solo se enseña de dónde vienen.
    if (red.fija === true) return { ...carta, tema: String(red.tema || "").trim(), enlace: null, ficha: [] };
    return {
      ...carta, tema: String(red.tema || "").trim(),
      titulo: String(red.titulo).trim(), texto: String(red.subtitulo || "").trim(),
      detalle: juntar(red.hicimos && `Hicimos: ${String(red.hicimos).trim()}`, red.necesito && `Necesito: ${String(red.necesito).trim()}`, red.desbloquea && `Desbloquea: ${String(red.desbloquea).trim()}`),
      pasos: conRedaccionEnPasos(carta.pasos, red),
      enlace: red.enlace ? String(red.enlace) : null, ficha: (Array.isArray(red.ficha) ? red.ficha : []).map(String).filter((f) => f.trim()),
    };
  }

  function cartaTarea(it) {
    const texto = String(it.text || "");
    const corto = texto && texto.length <= LARGO;
    const opciones = (it.options || []).map((o, i) => { const p = partirOpcion(o); return { i, label: p.titulo || limpia(o), efecto: p.efecto, rec: i === it.recommended || esRec(o), imagen: null, texto: String(o) }; });
    const cifras = [];
    if (it.due) cifras.push({ k: "Vence", v: fechaCorta(it.due) || String(it.due) });
    const colg = Math.max(Number(it.colgadasTotal || 0), (it.colgadas || []).length);
    if (colg) cifras.push({ k: "Desbloquea", v: plural(colg, "tarea", "tareas") });
    return conRedaccion({
      titulo: corto ? texto : String(it.title || texto), texto: corto ? String(it.title || "") : texto,
      detalle: [], medios: (it.visuales || []).map(medioDe).filter(Boolean), pasos: [{ header: it.id, pregunta: texto || it.title, multi: false, opciones }], cifras,
      sesion: null, tarea: it.id,
    }, redaccionDe(it));
  }
  function cartaChat(it) {
    const qs = it.questions || [];
    const q0 = qs[0] || {};
    const pasos = qs.map((q) => ({
      header: q.header || "", pregunta: q.question || "", multi: !!q.multiSelect, informativo: q.informativo === true, permiso: esPermiso(q), bloqueo: q.bloqueoPc === true,
      opciones: (q.options || []).map((o, i) => ({ i, label: limpia(o.label), efecto: o.description || "", rec: esRec(o.label), imagen: ID_VISUAL.test(String(o.imagen || "")) ? o.imagen : null, texto: quitaRec(o.label) })),
    }));
    const medios = [];
    // Lo propio de la pregunta y lo que se enseñó en el mismo turno: el usuario lo ve aquí sin abrir el chat.
    for (const v of [q0.visual, ...(it.visuales || [])]) {
      const m = medioDe(v);
      if (m && !medios.some((x) => x.id === m.id)) medios.push(m);
    }
    const por = q0.por_que && q0.por_que.texto;
    const bloqueo = PASOS.partir(q0); // «Acción en tu PC»: la acción es el título y sus pasos van aparte, con los comandos para copiar
    const cifras = [];
    if (it.diasEsperando >= 3) cifras.push({ k: "Esperando", v: plural(it.diasEsperando, "día", "días") });
    const colg = Math.max(Number(it.colgadasTotal || 0), (it.colgadas || []).length);
    if (colg) cifras.push({ k: "Desbloquea", v: plural(colg, "tarea", "tareas") });
    return conRedaccion({
      titulo: bloqueo ? bloqueo.accion : String(q0.question || it.title || ""), texto: bloqueo ? "" : String(por || (q0.informativo ? "" : it.title) || ""),
      detalle: juntar(bloqueo && por && `Por qué: ${por}`, q0.desbloquea && `Desbloquea: ${q0.desbloquea}`, q0.si_no && `Si no contestas: ${q0.si_no}`),
      medios, pasos, manual: bloqueo ? bloqueo.pasos : [], cifras, sesion: it.session || null, tarea: it.task || null,
    }, redaccionDe(it));
  }
  // El aviso del editor («Decidido sin ti»): una carta de leer, sin pasos ni conversación.
  function cartaAviso(it) {
    return { titulo: String(it.titulo || ""), texto: String(it.texto || ""), detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null };
  }
  function cartaVisual(it) {
    return {
      titulo: String(it.titulo || it.title || ""), texto: String(it.nota || it.title || ""), detalle: [],
      medios: [medioDe({ ...it, clase: it.clase || "imagen" })].filter(Boolean), pasos: [], cifras: [],
      sesion: it.session || null, tarea: it.task || null,
    };
  }
  const CONSTRUYE = { tarea: cartaTarea, chat: cartaChat, visual: cartaVisual, aviso: cartaAviso };
  // Qué tipo de carta sale de cada fuente que añade una extensión (`registrarTipo`), y lo que cada tipo pide además.
  const TIPO_DE_FUENTE = {};
  const RESPUESTAS = {}; // id del tipo -> (carta, paso) => respuestas
  const ACEPTA = new Set(); // tipos que se aceptan o se rechazan con un gesto (una regla, un objetivo…): deslizar elige la principal
  const PORTADA = new Set(); // tipos que, sin medio, llevan una portada de relleno en el feed

  // Lo que se pinta de cada tarjeta y a qué proyecto va. Una regla de todos los proyectos (o de varios) va en «Para todos».
  function cartaDe(fuente, it) {
    const c = CONSTRUYE[fuente](it);
    const scopes = Array.isArray(it.scopes) ? it.scopes : null;
    const paraTodos = !it.scope || it.scope === "*" || (scopes && scopes.length !== 1);
    return {
      key: it.key, id: it.id, fuente, tipo: tipoDe(fuente, it), scope: paraTodos ? "*" : it.scope, since: it.since || "", dato: it,
      prioridad: it.prioridad && it.prioridad.nivel ? it.prioridad.nivel : 3, motivos: (it.prioridad && it.prioridad.motivos) || [],
      enlace: null, ficha: [], tema: "", editor: it.editor || null,
      ...c,
    };
  }

  // Todas las cartas de la Bandeja (`/api/bandeja`), de la más antigua a la más reciente: lo que lleva esperando, primero.
  // `oportunidades_por_validar` es la fuente del tipo Oportunidad: aún no existe en el servidor,
  // así que hoy no llega ninguna; el tipo ya está listo para cuando llegue.
  // La fila de cifras de una carta con tarea: VENCE (`due` de la tarea), DESBLOQUEA (cuántas tareas esperan esta) y OBJETIVO (el nombre
  // del objetivo `goal` de la tarea). Solo lo que la tarea tiene; lo que la carta ya traía no se repite. Como mucho 3.
  function cifrasConTarea(carta, tarea, objetivo) {
    const out = [...carta.cifras];
    const tiene = (k) => out.some((x) => x.k === k);
    if (tarea && tarea.due && !tiene("Vence")) out.unshift({ k: "Vence", v: fechaCorta(tarea.due) || String(tarea.due) });
    const nombre = objetivo && (objetivo.short || objetivo.title);
    if (nombre && !tiene("Objetivo")) out.push({ k: "Objetivo", v: String(nombre) });
    const orden = ["Vence", "Desbloquea", "Objetivo"];
    return out.sort((a, b) => (orden.indexOf(a.k) + 1 || 9) - (orden.indexOf(b.k) + 1 || 9)).slice(0, 3);
  }
  // Cada fuente: `[clave de /api/bandeja, fuente, elementos?]`. `elementos(b)` (opcional) da la lista cuando no es `b[clave]` tal cual.
  const FUENTES = [["preguntas", /*id*/"tarea"], ["preguntas_chat", "chat"], ["visuales_por_juzgar", "visual"], ["avisos_editor", "aviso"]];
  // `tareaDe(id)` y `objetivoDe(id)` (opcionales) dan la tarea y su objetivo del tablero para la fila de cifras.
  function repartir(b, ocultas, tareaDe, objetivoDe) {
    const fuera = ocultas || new Set();
    const out = [];
    for (const [clave, fuente, elementos] of FUENTES) {
      for (const it of (elementos ? elementos(b) : b && Array.isArray(b[clave]) ? b[clave] : [])) {
        if (!it || !it.key || fuera.has(it.key)) continue;
        try { // una carta mal formada se salta: las demás siguen
          const c = cartaDe(fuente, it);
          if (c.tarea && tareaDe) { const t = tareaDe(c.tarea); if (t) c.cifras = cifrasConTarea(c, t, t.goal && objetivoDe ? objetivoDe(t.goal) : null); }
          out.push(c);
        } catch (e) { console.warn("cartas: una carta mal formada no sale", it.key, e); }
      }
    }
    const ms = (v) => { const d = Date.parse(v || ""); return isFinite(d) ? d : Infinity; };
    // Primero lo más prioritario (1 antes que 3); a igual prioridad, lo que lleva más esperando.
    return out.sort((x, y) => x.prioridad - y.prioridad || ms(x.since) - ms(y.since) || (x.key < y.key ? -1 : 1));
  }

  // `{ proyectos: [{scope, cartas, tipos: [{tipo, n}]}], paraTodos: {…} | null, total, nProyectos }`. Los proyectos con más
  // cartas, primero; a igual cantidad, por nombre. `nombre(scope)` da el nombre que ve el usuario.
  function resumenTipos(cartas) {
    return ORDEN.map((t) => ({ tipo: t, n: cartas.filter((c) => c.tipo === t).length })).filter((x) => x.n > 0);
  }
  function agrupar(cartas, nombre) {
    const nom = nombre || ((s) => s);
    const por = new Map();
    const todos = [];
    for (const c of cartas) {
      if (c.scope === "*") { todos.push(c); continue; }
      if (!por.has(c.scope)) por.set(c.scope, []);
      por.get(c.scope).push(c);
    }
    // Primero el proyecto con la carta más prioritaria (P1 antes que P3); a igual prioridad, el de más cartas; luego por nombre.
    const mejor = (lista) => Math.min(...lista.map((c) => c.prioridad));
    const proyectos = [...por.entries()]
      .map(([scope, lista]) => ({ scope, nombre: nom(scope), cartas: lista, tipos: resumenTipos(lista), prioridad: mejor(lista) }))
      .sort((a, b) => a.prioridad - b.prioridad || b.cartas.length - a.cartas.length || String(a.nombre).localeCompare(String(b.nombre), "es"));
    return { proyectos, paraTodos: todos.length ? { scope: "*", nombre: "Para todos", cartas: todos, tipos: resumenTipos(todos) } : null, total: cartas.length, nProyectos: proyectos.length };
  }

  // --- las respuestas de una carta ---------------------------------------------------------------------------------------
  // Cada respuesta: `{ id, label, primaria?, rec?, efecto?, i? }`. La primera es la principal (lleva el pulso) si `primaria`.
  // Pregunta: A-D (la recomendada, primero) y «Otra…». Sí/No: Sí, No y No importa (en un permiso, Sí esta vez / No / Sí siempre).
  function respuestasDe(carta, paso) {
    const t = carta.tipo;
    const p = (carta.pasos || [])[paso || 0] || { opciones: [] };
    if (t === "pregunta") {
      const ops = (p.opciones || []).map((o) => ({ id: `op${o.i}`, label: o.label, efecto: o.efecto, rec: !!o.rec, i: o.i, imagen: o.imagen || null }));
      const orden = ops.map((o, k) => ({ o, k })).sort((a, b) => Number(!!b.o.rec) - Number(!!a.o.rec) || a.k - b.k).map((x) => x.o);
      if (orden[0] && orden[0].rec) orden[0].primaria = true;
      return [...orden, { id: "otra", label: "Otra…", efecto: "voz, texto o imagen" }];
    }
    if (t === "sino") {
      const ops = p.opciones || [];
      if (p.permiso) {
        const esta = ops.find((o) => /esta vez/i.test(o.label)) || ops.find((o) => esSi(o.label));
        const siempre = ops.find((o) => /siempre/i.test(o.label));
        const no = ops.find((o) => esNo(o.label));
        return [
          { id: "si", label: "Sí", efecto: esta ? esta.efecto : "", i: esta ? esta.i : 0 },
          { id: "no", label: "No", efecto: no ? no.efecto : "", i: no ? no.i : 2 },
          ...(siempre ? [{ id: "siempre", label: "Sí, siempre", efecto: siempre.efecto, i: siempre.i }] : []),
        ];
      }
      const si = ops.find((o) => esSi(o.label)), no = ops.find((o) => esNo(o.label));
      return [
        { id: "si", label: "Sí", efecto: si ? si.efecto : "", rec: !!(si && si.rec), primaria: !!(si && si.rec), i: si ? si.i : 0 },
        { id: "no", label: "No", efecto: no ? no.efecto : "", rec: !!(no && no.rec), primaria: !!(no && no.rec), i: no ? no.i : 1 },
        { id: "noimporta", label: "No importa", efecto: "lo decide el equipo" },
      ];
    }
    // Hecho / Ahora no: las opciones que puso bloqueo_pc.py, como botones y sin letra. Lo demás se dice con «Comentar».
    if (t === "accion") return (p.opciones || []).map((o) => ({ id: `op${o.i}`, label: o.label, efecto: o.efecto, i: o.i, primaria: o.i === 0 }));
    if (t === "demostracion") return [{ id: "visto", label: "Visto", primaria: true }, { id: "nomeimporta", label: "No me importa" }];
    if (RESPUESTAS[t]) return RESPUESTAS[t](carta, paso || 0);
    return [];
  }

  // --- «Top 5 de hoy» y los gestos de la carta ------------------------------------------------------------------
  const TOP_N = 5;
  // Las `n` cartas de más impacto de todos los proyectos. `repartir` ya las deja ordenadas (prioridad y luego antigüedad).
  function top(cartas, n) { return (cartas || []).slice(0, n == null ? TOP_N : n); }
  // El montón del Mazo (DESIGN.md): un canto por cada carta que sigue a la de arriba, como mucho 5. Con una sola, ninguno.
  const CANTOS_MAX = 5;
  const cantos = (n) => Math.min(CANTOS_MAX, Math.max(0, (Number(n) || 0) - 1));
  // «Qué incluye» del Top 5: de qué proyectos vienen las cartas, en el orden en que aparecen (el de más prioridad primero).
  function proyectosDe(cartas) {
    const m = new Map();
    for (const c of cartas || []) m.set(c.scope, (m.get(c.scope) || 0) + 1);
    return [...m].map(([scope, n]) => ({ scope, n }));
  }

  // Una carta con dinero, algo legal o irreversible, o que el editor dejó «esperar» (no caduca: solo la decide el usuario), se contesta
  // tocando: deslizar a la derecha nunca la elige. Devuelve el motivo en llano, o "" si se puede deslizar.
  // En español y en inglés a la vez, sea cual sea el idioma de la app: el texto lo escribe Claude y puede venir en cualquiera.
  // En la duda, frena: un toque de más cuesta menos que borrar o pagar deslizando.
  const DINERO_ES = /€|\$|\busd\b|\bd[oó]lares?\b|\beur\b|\beuros?\b|\bpagar\b|\bgastar\b|\bautorizas\b|\bcompr(ar|amos|a|o|e|emos|aremos)\b|\bcontrat(ar|amos|a|o|e|emos)\b|\bsuscripci[oó]n\b/i;
  const DINERO_EN = /£|\bpag(o|os|a|an|amos|ue|uemos)\b|\b(pay|pays|paying|paid|payments?|spend|spends|spending|spent|buy|buys|buying|bought|purchas\w*|subscri(be|bes|bed|bing|ption|ptions)|charge[sd]?|charging|billing|invoic\w*|refund\w*|renew\w*|hire[sd]?|hiring|money|budget|checkout|credit ?card|dollars?|pounds?|authori[sz]\w*)\b/i;
  // Lo legal o irreversible escrito en el texto, para las cartas que el editor aún no ha clasificado (sin `por_que` ni `vence`).
  const SENSIBLE_ES = /\b(firm(ar|amos|a|o|e|emos)|present(ar|amos)\b.*\b(hacienda|registro|autoridad)|hacienda|borr(ar|amos|a|o|e|emos)|elimin(ar|amos|a|o|e|emos)|public(ar|amos|a|o|e|emos|aci[oó]n)|env[ií](ar|amos|a|o|e|emos) (el |un )?(correo|email|mensaje)|irreversible|no se puede deshacer|despleg(ar|amos|ado)|despliego|despliegue|despliega|despleguemos|(lanz(ar|amos|a|o)|lancemos) (la |las |una |los |el |un )?(campa[ñn]as?|anuncios?|a producci[oó]n)|reinici(ar|amos|a|o|e|emos)|restablec\w+|restablezc\w+|resete\w+|descart(ar|amos|a|o|e|emos)(?! (la |las |esta |esa )?(opci[oó]n|opciones|ideas?)\b)|vaci(ar|amos|emos)|vac[ií](a|o|e) (la|el|los|las|todo)|limpi\w+ (\w+ ){0,3}(datos|base|tablas?|historial|cach[eé]|registros))\b/i;
  const SENSIBLE_EN = /\b(delet(e|es|ed|ing|ion)|remov(e|es|ed|ing|al)|drop(s|ped|ping)?(?![ -]?down)|eras(e|es|ed|ing|ure)|wip(e|es|ed|ing)|destr(oy|oys|oyed|oying|uction|uctive)|purg(e|es|ed|ing)|truncat\w*|overwrit\w*|overwrote|force[ -]?push\w*|reset --hard|revok\w*|terminat\w*|shut(ting)? ?down|publish\w*|unpublish\w*|releas(e|es|ed|ing)|go(es|ing)? live|make (it |this |the repo )?public|tweet\w*|post(s|ed|ing)? (it|this|them|the|to|on)|sign(s|ed|ing)?(?![ -](in|up|out|on)\b)|signature|legal(ly)?|contracts?|tax(es)?|gdpr|personal data|submit\w*|(send|sends|sending|sent) (\w+ ){0,3}(e-?mails?|messages?|invit\w*|newsletters?|dms?)|e-?mail (the|all|our|your|my|every|them|him|her)|irreversibl\w*|permanent(ly)?|unrecoverable|(can ?not|can.?t|cannot) be (undone|reversed|recovered)|deploy(s|ed|ing|ment|ments)?|launch(es|ed|ing)? (it|this|now|today|(the |our |a )?(campaigns?|ads?))|ship(s|ped|ping)?(?! address)|reset(s|ting)?|discard\w*|clear(s|ed|ing)? (all|the|out|every\w*|my|our|your|user))\b/i;
  // La línea de una pregunta que vence sola, encima de sus respuestas: el día, relativo, va antes que el nombre de la opción,
  // así que si no cabe se corta el nombre y nunca la fecha. La opción es la del botón (`paso`, ya redactado). `""` si espera.
  function lineaVence(v, paso, ahora = new Date()) {
    const d = new Date((v && v.at) || "");
    if (!v || !["adelante_recomendada", "visto"].includes(v.alVencer) || !isFinite(d)) return "";
    const dia = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const faltan = Math.max(0, Math.round((dia(d) - dia(ahora)) / 864e5));
    const semana = d.toLocaleDateString("es-ES", { weekday: "long" }), num = d.getDate();
    if (v.alVencer === "visto") {
      if (faltan === 0) return /*tr*/"Se da por visto hoy";
      return faltan === 1 ? /*tr*/"Se da por visto mañana" : /*tr*/`Se da por visto el ${semana} ${num}`;
    }
    const rec = paso && !paso.informativo && (paso.opciones || []).find((o) => o.rec);
    if (!rec) return "";
    const op = rec.label;
    if (faltan === 0) {
      const hora = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
      return d > ahora ? /*tr*/`Si no contestas, hoy a las ${hora} sale «${op}»` : /*tr*/`Si no contestas, hoy sale «${op}»`;
    }
    return faltan === 1 ? /*tr*/`Si no contestas, mañana sale «${op}»` : /*tr*/`Si no contestas, el ${semana} ${num} sale «${op}»`;
  }
  // ¿Se puede ofrecer «Esto no me lo preguntes» para la pregunta `k` de `c`? Lo dice el PC (`regla`, con la misma lista que
  // los vencimientos y el área de la tarea); sin ese dato, no.
  function admiteRegla(c, k = 0) {
    const p = (c.pasos || [])[k];
    if (!p || p.informativo || p.permiso || (c.grupo ? tocaDe(c, k) : pideTocar(c))) return false;
    return c.grupo ? p.regla === true : ((c.dato || {}).regla || [])[k] === true;
  }
  function pideTocar(c) {
    const it = (c && c.dato) || {};
    const qs = it.questions || [];
    const q0 = qs[0] || {};
    const por = String((q0.por_que && q0.por_que.tipo) || (it.por_que && it.por_que.tipo) || "").toLowerCase();
    if (por === "legal") return "es legal";
    if (por === "irreversible") return "no se puede deshacer";
    if (c.tipo === "sino" && (c.pasos || []).some((p) => p.permiso)) return "es un permiso";
    if (it.vence && it.vence.alVencer === "esperar") return "solo la decides tú";
    // Lo original también cuenta: una redacción que suaviza las palabras no hace deslizable una carta.
    const original = [it.text, ...(it.options || []), ...qs.flatMap((q) => [q.question, ...(q.options || []).map((o) => `${o.label} ${o.description || ""}`)])];
    const texto = [...original, c.titulo, c.texto, ...(c.detalle || []), ...(c.pasos || []).flatMap((p) => [p.pregunta, ...(p.opciones || []).map((o) => `${o.label} ${o.efecto || ""}`)])].join(" ");
    if (it.legal === true) return "es legal";
    if (it.irreversible === true) return "no se puede deshacer";
    if (DINERO_ES.test(texto) || DINERO_EN.test(texto)) return /*tr*/"mueve dinero";
    if (SENSIBLE_ES.test(texto) || SENSIBLE_EN.test(texto)) return "puede ser legal o irreversible";
    return "";
  }
  // Lo que deslizar a la derecha contesta: la recomendada de una pregunta o Sí/No de un solo paso, o «Visto», «Vale» o «Correcto»
  // en las que solo se aceptan. `null` con su motivo si esa carta se contesta solo tocando.
  function gestoDerecha(c) {
    const motivo = pideTocar(c);
    if (motivo && (["pregunta", "sino", "demostracion"].includes(c.tipo) || ACEPTA.has(c.tipo))) return { r: null, motivo };
    if (c.tipo === "pregunta" || c.tipo === "sino") {
      const pasos = c.pasos || [];
      if (pasos.length !== 1 || pasos[0].multi) return { r: null, motivo: /*tr*/"tiene varias respuestas" };
      const r = respuestasDe(c, 0).find((x) => x.rec && x.id !== "otra" && x.id !== "noimporta");
      return r ? { r, motivo: "" } : { r: null, motivo: "no tiene recomendada" };
    }
    if (ACEPTA.has(c.tipo)) {
      const r = respuestasDe(c, 0).find((x) => x.primaria);
      return r ? { r, motivo: "" } : { r: null, motivo: "pide tu criterio" };
    }
    if (c.tipo === "demostracion") return { r: null, motivo: /*tr*/"pide tu valoración" };
    return { r: null, motivo: "pide tu criterio" };
  }

  // --- El feed: cada carta pendiente es un post (DESIGN.md, «Feed del Mazo») ---------------------------------
  // Lo que se enseña arriba de un post: los medios de la carta (imagen, vídeo o HTML) y, si no trae ninguno, la primera imagen de
  // las opciones de una pregunta, que hace de portada. Sin nada, `[]`.
  function mediosDePost(c) {
    const propios = ((c && c.medios) || []).filter(Boolean);
    if (propios.length) return propios;
    for (const p of (c && c.pasos) || []) {
      for (const o of p.opciones || []) {
        const m = medioDe({ clase: "imagen", id: o.imagen, titulo: o.label });
        if (m) return [m];
      }
    }
    return [];
  }
  // Un «Visto» o un «Resultado» se enseña casi siempre con su medio: si no lo trae, el post lleva una portada de relleno (el color
  // del proyecto y el sello) en vez de quedarse en texto.
  // Un aviso para leer (de una conversación o del editor) se contesta como una demostración, pero no enseña nada hecho: ni se llama
  // así ni pide una imagen que no tiene.
  const esAviso = (c) => !!c && c.tipo === "demostracion" && (c.fuente === "aviso" || ((c.pasos || []).length === 1 && !!c.pasos[0].informativo));
  const quierePortada = (c) => !!c && !esAviso(c) && (c.tipo === "demostracion" || PORTADA.has(c.tipo));
  // Un título más largo que esto (una pregunta que aún no ha redactado el editor) va en un cuerpo menor.
  const TITULO_LARGO = 48;
  // La pregunta que se enseña junto a las opciones: la de una carta redactada de un solo paso, si no repite el título ni el texto. Sin
  // redacción la pregunta ya es el título, y con varios pasos cada uno lleva la suya.
  function preguntaDePost(c) {
    const red = c && c.dato && c.dato.redaccion;
    const pasos = (c && c.pasos) || [];
    if (!red || red.fija === true || c.tipo === "accion" || pasos.length !== 1 || pasos[0].informativo) return "";
    const plano = (t) => String(t || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    const p = String(pasos[0].pregunta || "").trim();
    return p && plano(p) !== plano(c.titulo) && plano(p) !== plano(c.texto) ? p : "";
  }
  // El título de un post es la decisión («¿Autorizas 5 €?») y el nombre de la cosa pasa a `nombre`. Sin pregunta propia, el de siempre.
  function tituloDePost(c) {
    const p = preguntaDePost(c), titulo = String((c && c.titulo) || "");
    return p ? { titulo: p, nombre: titulo } : { titulo, nombre: "" };
  }
  // Dos opciones cortas caben una al lado de la otra en el móvil; con una etiqueta más larga, cada una en su fila para no cortarla.
  const ETIQUETA_CORTA = 18;
  function enDosColumnas(c) {
    const pasos = (c && c.pasos) || [];
    if (!c || c.tipo !== "pregunta" || pasos.length !== 1 || pasos[0].multi) return false;
    const ops = pasos[0].opciones || [];
    return ops.length === 2 && ops.every((o) => String(o.label || "").length <= ETIQUETA_CORTA);
  }
  // La imagen va en pequeño si solo acompaña: una decisión con una sola imagen y sin imágenes en las opciones (esas se eligen mirando).
  function conMiniatura(c, medios) {
    return !!c && (c.tipo === "pregunta" || c.tipo === "sino") && (medios || []).length === 1 && medios[0].clase === "imagen"
      && !(c.pasos || []).some((p) => (p.opciones || []).some((o) => o.imagen));
  }

  // --- los tipos de una extensión ----------------------------------------------------------------------------------------
  // `def`: `{ id, nombre, sello, detalle, respuestas: [nombres], despues?: id del tipo tras el que va en «Qué incluye»,
  //   fuentes: [{ clave, fuente, elementos?(b) }], carta(it) → la carta, respuestasDe(carta, paso) → [respuesta],
  //   acepta?: true (se acepta o se rechaza con un gesto), portada?: true }`. Registrar dos veces el mismo id lo reemplaza.
  function registrarTipo(def) {
    TIPOS[def.id] = { id: def.id, nombre: def.nombre, sello: def.sello, detalle: def.detalle || "", respuestas: def.respuestas || [] };
    if (!ORDEN.includes(def.id)) {
      const k = ORDEN.indexOf(def.despues), a = ORDEN.indexOf(def.antes); // `antes` y `despues`: su sitio entre los demás, lleguen en el orden que lleguen
      if (k >= 0) ORDEN.splice(k + 1, 0, def.id); else if (a >= 0) ORDEN.splice(a, 0, def.id); else ORDEN.push(def.id);
    }
    for (const f of def.fuentes || []) {
      if (!FUENTES.some(([clave, fuente]) => clave === f.clave && fuente === f.fuente)) FUENTES.push([f.clave, f.fuente, f.elementos]);
      CONSTRUYE[f.fuente] = def.carta;
      TIPO_DE_FUENTE[f.fuente] = def.id;
    }
    if (def.respuestasDe) RESPUESTAS[def.id] = def.respuestasDe;
    if (def.acepta) ACEPTA.add(def.id); else ACEPTA.delete(def.id);
    if (def.portada) PORTADA.add(def.id); else PORTADA.delete(def.id);
  }

  // --- el grupo de preguntas (DESIGN.md «Grupo de preguntas») ------------------
  // Varias preguntas seguidas de una conversación son una sola carta: se marcan una a una y se mandan juntas. Esta función se aplica a las
  // cartas ya repartidas, ANTES de contarlas, de agruparlas por proyecto y de pintar el feed y los montones, para que «Mazo · N cartas»
  // cuente 1. Es pura: mismo reparto, mismo grupo.
  const GRUPO_MAX = 6; // tope de preguntas por grupo: la 7.ª abre otro
  // Entra una pregunta con botones de una conversación (`chat`, tipo Pregunta o Sí/No) que se contesta eligiendo: ni un permiso (bloquea una
  // herramienta y se contesta ya) ni un aviso para leer (se da por visto).
  const entraEnGrupo = (c) => !!c && c.fuente === "chat" && !!c.sesion && (c.tipo === "pregunta" || c.tipo === "sino") && (c.pasos || []).length > 0
    && !(c.pasos || []).some((p) => p.informativo || p.permiso);
  // Si una pregunta del grupo se contesta tocando (legal, irreversible, dinero) y por qué: lo mismo que `pideTocar`, pregunta a pregunta.
  function tocaDe(c, k) {
    if (c.pasos.length === 1) return pideTocar(c);
    const p = c.pasos[k], it = c.dato || {}, q = (it.questions || [])[k];
    // lo de la carta entera (su título, su «para qué», `vence`) vale para su primera pregunta; las demás, solo lo suyo, salvo la marca `legal` o `irreversible` de la carta: una carta marcada lo está en todas sus preguntas
    const base = k === 0 ? { titulo: c.titulo, texto: c.texto, detalle: c.detalle, dato: { ...it, questions: q ? [q] : [] } } : { titulo: p.pregunta, texto: "", detalle: [], dato: { ...it, questions: q ? [q] : [], por_que: null } };
    return pideTocar({ tipo: c.tipo, pasos: [p], ...base });
  }
  const msDe = (v) => { const d = Date.parse(v || ""); return isFinite(d) ? d : Infinity; };
  function cartaGrupo(items) {
    const primera = items[0];
    const pasos = [];
    items.forEach((c, de) => c.pasos.forEach((p, k) => pasos.push({
      ...p, id: `${c.key}#${k}`, origen: c.key, de, en: k, regla: ((c.dato || {}).regla || [])[k] === true, toca: tocaDe(c, k), vence: (c.dato || {}).vence,
      // lo que se ve de cada pregunta (diapositiva): la primera de cada carta, con su título, su «para qué» y su detalle; las demás, su enunciado
      titulo: k === 0 ? c.titulo : p.pregunta, texto: k === 0 ? c.texto : "", detalle: k === 0 ? c.detalle : [], medios: k === 0 ? c.medios : [], cifras: k === 0 ? c.cifras : [],
    })));
    const motivos = [...new Set(items.flatMap((c) => c.motivos || []))];
    return {
      ...primera,
      // clave estable: la de la sesión y la de su primera pregunta (los borradores no se pierden si el grupo crece)
      // una sola carta con varias preguntas conserva su clave
      key: items.length === 1 ? primera.key : `g:${primera.sesion}:${primera.key}`,
      tipo: "pregunta", prioridad: Math.min(...items.map((c) => c.prioridad)), motivos,
      since: items.reduce((a, c) => (msDe(c.since) < msDe(a) ? c.since : a), primera.since),
      pasos, medios: [], detalle: [], cifras: [], titulo: primera.titulo, texto: primera.texto,
      grupo: {
        n: pasos.length, keys: items.map((c) => c.key), items: items.map((c) => ({ key: c.key, id: c.id, dato: c.dato, n: c.pasos.length })),
        // lo que obliga a repintar: las preguntas que lo forman, sus textos y sus opciones
        firma: JSON.stringify(items.map((c) => [c.key, c.titulo, c.texto, c.detalle, (c.dato && c.dato.version) || 0, c.pasos.map((p) => [p.pregunta, p.multi, p.opciones.map((o) => [o.label, o.efecto, o.rec])])])),
      },
    };
  }
  // `cartas`: lo repartido, en su orden. Devuelve lo mismo con cada grupo como UNA carta (la del lugar de su primera pregunta). Una pregunta
  // sola, sin varios pasos, sigue como carta normal; una carta de hoy con varios pasos es el mismo componente (sus pasos son las preguntas).
  function agruparPreguntas(cartas) {
    const lista = cartas || [];
    // por conversación y proyecto, de la más antigua a la más reciente; otra carta pendiente de esa conversación corta la racha
    const porSesion = new Map();
    for (const c of lista) if (c && c.sesion) { if (!porSesion.has(c.sesion)) porSesion.set(c.sesion, []); porSesion.get(c.sesion).push(c); }
    const grupoDe = new Map(); // clave de una carta -> el grupo (lista de cartas) en que va
    for (const delaSesion of porSesion.values()) {
      const orden = [...delaSesion].sort((a, b) => msDe(a.since) - msDe(b.since) || (a.key < b.key ? -1 : 1));
      let racha = [], pasos = 0;
      const cerrar = () => { if (racha.length) { const g = racha; racha = []; pasos = 0; if (g.reduce((n, c) => n + c.pasos.length, 0) > 1) for (const c of g) grupoDe.set(c.key, g); } };
      for (const c of orden) {
        if (!entraEnGrupo(c)) { cerrar(); continue; } // otra carta de esa conversación (una imagen, un permiso, un aviso): corta
        if (racha.length && (c.scope !== racha[0].scope || pasos + c.pasos.length > GRUPO_MAX)) cerrar(); // otro proyecto, o el tope: otro grupo
        racha.push(c); pasos += c.pasos.length;
      }
      cerrar();
    }
    const hechos = new Set();
    const out = [];
    for (const c of lista) {
      const g = c && grupoDe.get(c.key);
      if (!g) { out.push(c); continue; }
      if (hechos.has(g)) continue;
      hechos.add(g);
      out.push(cartaGrupo(g));
    }
    // el grupo ocupa el sitio de su pregunta más prioritaria y antigua: el orden del reparto (prioridad y antigüedad) se mantiene
    const ms = (v) => msDe(v);
    return out.sort((x, y) => x.prioridad - y.prioridad || ms(x.since) - ms(y.since) || (x.key < y.key ? -1 : 1));
  }

  const API = { partirDetalle, registrarTipo, registrarColores, registrarLogos, logoProyecto, TIPO_DE_FUENTE, juntar, plural, medioDe, mediosDePost, quierePortada, esAviso, preguntaDePost, tituloDePost, enDosColumnas, conMiniatura, TITULO_LARGO, TOP_N, top, cantos, proyectosDe, lineaVence, pideTocar, admiteRegla, gestoDerecha, TIPOS, ORDEN, COLORES, colorProyecto, luminancia, contraste, matiz, tintaSobre, esSiNo, esPermiso, esRec, limpia, partirOpcion, tipoDe, cartaDe, cifrasConTarea, repartir, agrupar, agruparPreguntas, GRUPO_MAX, respuestasDe, fechaCorta, FUENTES };
  root.SBC_PURO = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
