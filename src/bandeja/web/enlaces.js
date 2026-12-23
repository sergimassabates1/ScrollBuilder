"use strict";
// Referencias clicables del chat: en el texto de un mensaje, el id de una tarea del tablero
// (PRJ-12, ABC-10…) abre su ficha sin salir del chat; un PR (`#123` con repo conocido, o su URL
// de GitHub) enlaza a GitHub; cualquier otra URL (con o sin https://) es un enlace normal. Solo se enlaza lo que
// existe en los datos: un id inventado se queda como texto.
//
// `partir(texto, ctx)` es puro (se prueba en node): devuelve trozos {tipo, t, ...}. `nodos(texto)` los
// pinta como nodos DOM, siempre con textContent (nunca HTML), y es lo que usa el markdown del chat
// (app.js: enLinea). El código en línea y los bloques de código no pasan por aquí.
//
// Enganche para extensiones: `proveedor(fn)` registra una función
// `fn(texto, ctx) -> [{ini, fin, nodo: () => Node|string}]` y sus coincidencias se mezclan con las de
// tareas y PRs (gana la más temprana; las que se pisan se descartan).
(function () {
  const raiz = typeof window !== "undefined" ? window : globalThis;

  const ESTADOS = {
    pending: "Bloqueada", frontier: "Por hacer", running: "En marcha",
    "blocked-question": "Con pregunta", done: "Hecha", failed: "Fallida", cancelled: "Cancelada",
  };
  const proveedores = [];
  const escapaRe = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const palabra = (c) => !!c && /[\w-]/.test(c);

  // Solo https://github.com/<dueño>/<repo> con su ruta (pull, blob, tree, commit…), `?consulta` y `#ancla`: la URL
  // entera es el enlace. Los caracteres permitidos son los de una URL segura (sin comillas, espacios ni <>), y el
  // último no es puntuación, para que «…/pull/56.» deje el punto fuera.
  const URL_GH = /https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]*[A-Za-z0-9_-](?:\/[A-Za-z0-9_.~%+@=:,-]*(?:\/[A-Za-z0-9_.~%+@=:,-]*)*)?(?<![.,:\/])(?:\?[A-Za-z0-9_.~%+@=&:,\/-]*[A-Za-z0-9_~%+@=&\/-])?(?:#[A-Za-z0-9_.~%+@=&:,-]*[A-Za-z0-9_~%+@=&-])?/g;
  // Cualquier otra URL suelta: con http(s):// hasta el primer espacio, comilla o paréntesis/corchete, o un dominio sin
  // esquema ni www («midominio.com», «x.es/ayuda») si acaba en una terminación conocida (en minúsculas: así «README.md»,
  // «app.py» o «next.js» no cuentan). La puntuación final se queda fuera («…/ayuda.» deja el punto fuera). Las URLs de
  // GitHub siguen su propio camino (etiqueta corta, estilo de PR).
  const TLD = "com|es|cat|co|org|net|io|eu|dev|app|ai|tv|xyz|online|site|tech|shop|cloud|edu|gov|biz|uk|fr|mx|us|nl|ch|ca|be|ar|eus|gal";
  const RESTO = "[^\\s<>\"'`()\\[\\]{}]";
  // Con el flag u, para que una letra con acento («españa.es») cuente como letra y no se empiece a mitad de palabra.
  const URL_WEB = new RegExp(
    `https?:\\/\\/${RESTO}+|(?<![\\p{L}\\p{M}\\p{N}_@./:-])(?![A-Z][A-Z0-9]*-\\d+\\.)(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\\.)+(?:${TLD})(?![\\p{L}\\p{N}_@-]|\\.[\\p{L}\\p{N}])(?::\\d{1,5})?(?:[/?#]${RESTO}*)?`, "gu");
  const PUNTUACION_FINAL = /[.,;:!?*_]+$/;
  // Un #N solo es un PR si la palabra PR va justo delante («PR #56»): sin ella, «la opción #2» no se enlaza.
  const PR_LISTO = /\b(?:PRs?|pull requests?)[\s:]*$/i;
  const REGEX_ID = new Map(); // prefijos → regex compilada (una vez, no en cada trozo de texto)
  const ID_GENERICO = /\b[A-Z][A-Z0-9]*-\d+/g; // antes de que lleguen los datos aún no se sabe qué prefijos hay

  function dePrefijos(ctx) {
    const ps = [...new Set((ctx.prefijos || []).filter((p) => /^[A-Z][A-Z0-9]*$/.test(p)))];
    if (!ps.length) return ctx.pendiente ? ID_GENERICO : null;
    const clave = ps.join("|");
    let re = REGEX_ID.get(clave);
    if (!re) {
      if (REGEX_ID.size > 20) REGEX_ID.clear();
      re = new RegExp(`(?:${ps.map(escapaRe).join("|")})-\\d+`, "g");
      REGEX_ID.set(clave, re);
    }
    return re;
  }

  function coincidencias(texto, ctx) {
    const out = [];
    for (const m of texto.matchAll(URL_GH)) {
      if (/[\w.\/-]/.test(texto[m.index - 1] || "")) continue; // «evilgithub.com/…», «x.es/?u=https://…» no
      const pr = m[0].match(/^https:\/\/github\.com\/([^/]+\/[^/]+)\/(?:pull|issues)\/(\d+)$/);
      out.push({ ini: m.index, fin: m.index + m[0].length, tipo: "url", url: m[0], etiqueta: pr ? `${pr[1]}#${pr[2]}` : m[0].slice("https://github.com/".length) });
    }
    for (const m of texto.matchAll(URL_WEB)) {
      if (/[\p{L}\p{M}\p{N}_.\/@-]/u.test(texto[m.index - 1] || "")) continue; // «evil.es/x?u=a.com», «yo@example.com»: no
      if (out.some((o) => o.tipo === "url" && o.ini === m.index)) continue; // ya es una URL de GitHub
      const visto = m[0].replace(PUNTUACION_FINAL, "");
      const url = /^https?:\/\//.test(visto) ? visto : `https://${visto}`; // sin esquema, https
      if (!/^https?:\/\/[^/?#]*[A-Za-z0-9]/.test(url) || url.length <= url.indexOf("//") + 2) continue;
      out.push({ ini: m.index, fin: m.index + visto.length, tipo: "web", url });
    }
    const reTarea = dePrefijos(ctx);
    if (reTarea) {
      let finIdAnterior = -1; // «ABC-117/ABC-123»: tras un id suelto, la barra los une; en una ruta («a/ABC-1») no
      for (const m of texto.matchAll(reTarea)) {
        const ini = m.index, fin = ini + m[0].length;
        if (palabra(texto[ini - 1]) || (texto[ini - 1] === "/" && finIdAnterior !== ini - 1) || palabra(texto[fin])) continue; // «feat/ABC-12-x», «XABC-1»
        finIdAnterior = fin;
        // Un id con prefijo conocido que aún no existe se queda pendiente: puede ser una tarea recién creada que
        // llegue en el siguiente sondeo (resolver() lo convierte entonces en enlace, sin recargar).
        if (ctx.existe && ctx.existe(m[0])) out.push({ ini, fin, tipo: /*id*/"tarea", id: m[0] });
        else out.push({ ini, fin, tipo: "pendiente", id: m[0] });
      }
    }
    for (const m of texto.matchAll(/#(\d{1,6})(?!\w)/g)) {
      const ini = m.index;
      if (palabra(texto[ini - 1])) continue;
      if (!ctx.pr || !PR_LISTO.test(texto.slice(Math.max(0, ini - 24), ini))) continue;
      const pr = ctx.pr(+m[1], true);
      if (pr && pr.url) out.push({ ini, fin: ini + m[0].length, tipo: "pr", url: pr.url, n: +m[1], titulo: pr.titulo || "", repo: pr.repo || "" });
    }
    for (const p of proveedores) {
      let extra = [];
      try { extra = p(texto, ctx) || []; } catch (_) { extra = []; }
      for (const e of extra) if (e && e.fin > e.ini) out.push({ ini: e.ini, fin: e.fin, tipo: "ext", nodo: e.nodo });
    }
    out.sort((a, b) => a.ini - b.ini || b.fin - a.fin);
    const libres = [];
    let hasta = 0;
    for (const c of out) { if (c.ini >= hasta) { libres.push(c); hasta = c.fin; } }
    return libres;
  }

  function partir(texto, ctx) {
    texto = String(texto == null ? "" : texto);
    const trozos = [];
    let i = 0;
    for (const c of coincidencias(texto, ctx || {})) {
      if (c.ini > i) trozos.push({ tipo: "txt", t: texto.slice(i, c.ini) });
      trozos.push({ ...c, t: texto.slice(c.ini, c.fin) });
      i = c.fin;
    }
    if (i < texto.length) trozos.push({ tipo: "txt", t: texto.slice(i) });
    return trozos;
  }

  // --- DOM (solo en el navegador) -------------------------------------------------------

  // El contexto (prefijos, tareas, PRs) se calcula una vez y se reutiliza durante toda la tarea síncrona en
  // curso: un mensaje de 300 líneas llama a nodos() cientos de veces seguidas y los datos no cambian entre ellas.
  // La caché caduca al terminar esa tarea (microtarea) y al llegar datos nuevos (resolver).
  let cache = null;
  function contexto() {
    if (cache) return cache;
    const T = raiz.SBT && raiz.SBT.refs ? raiz.SBT.refs() : null;
    const N = raiz.SBN || {};
    if (!T) return { prefijos: [], existe: () => false, pendiente: true };
    const scope = N.scopeChat ? N.scopeChat() : null;
    cache = {
      prefijos: T.prefijos(), existe: T.existe, pendiente: !T.listo(), info: T.info,
      pr: (n, explicito) => T.pr(n, scope, explicito), scope,
    };
    Promise.resolve().then(() => { cache = null; });
    return cache;
  }

  function nodoTarea(id, info) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = `sb-ref st-${info ? info.estado : "frontier"}`;
    el.dataset.open = id; // el clic lo recoge el de tablero.js (openTaskSheet)
    el.dataset.ref = id;
    const punto = document.createElement("i");
    punto.setAttribute("aria-hidden", "true");
    const txt = document.createElement("span");
    txt.textContent = id;
    el.append(punto, txt);
    if (info) {
      const e = ESTADOS[info.estado] || info.estado;
      el.title = `${id} · ${e}${info.titulo ? " · " + info.titulo : ""}`;
      el.setAttribute("aria-label", `Abrir la tarea ${id}, ${e}`);
    }
    return el;
  }

  function enlaceGh(url, texto, titulo) {
    const a = document.createElement("a");
    a.className = "sb-ref sb-pr";
    a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
    a.textContent = texto;
    if (titulo) a.title = titulo;
    return a;
  }

  function nodo(c, ctx) {
    if (c.tipo === "txt") return document.createTextNode(c.t);
    if (c.tipo === "tarea") return nodoTarea(c.id, ctx.info ? ctx.info(c.id) : null);
    if (c.tipo === "pendiente") {
      const s = document.createElement("span");
      s.className = "sb-ref-pend"; s.dataset.id = c.id; s.textContent = c.t;
      return s;
    }
    if (c.tipo === "pr") return enlaceGh(c.url, c.t, `PR ${c.repo ? c.repo + " " : ""}#${c.n}${c.titulo ? " · " + c.titulo : ""}`);
    if (c.tipo === "url") return enlaceGh(c.url, c.etiqueta, c.url);
    if (c.tipo === "web") {
      const a = document.createElement("a");
      a.className = "sb-url";
      a.href = c.url; a.target = "_blank"; a.rel = "noopener noreferrer";
      a.textContent = c.t;
      return a;
    }
    try { const n = c.nodo(); return n instanceof Node ? n : document.createTextNode(String(n)); } catch (_) { return document.createTextNode(c.t); }
  }

  function nodos(texto) {
    const frag = document.createDocumentFragment();
    const ctx = contexto();
    for (const c of partir(texto, ctx)) frag.append(nodo(c, ctx));
    return frag;
  }

  // Ids pintados antes de que existieran (los datos aún no habían llegado, o la tarea se creó después de pintar
  // el mensaje): cada vez que llegan datos se resuelven los que ya existen. Los que siguen sin existir esperan,
  // salvo los de un prefijo desconocido, que ya no pueden ser tareas y vuelven a ser texto.
  function resolver() {
    cache = null;
    const ctx = contexto();
    if (ctx.pendiente) return;
    const conocidos = new Set(ctx.prefijos);
    for (const s of document.querySelectorAll(".sb-ref-pend")) {
      const id = s.dataset.id;
      if (ctx.existe(id)) s.replaceWith(nodoTarea(id, ctx.info(id)));
      else if (!conocidos.has(id.slice(0, id.lastIndexOf("-")))) s.replaceWith(document.createTextNode(s.textContent));
    }
  }
  if (typeof window !== "undefined") window.addEventListener("sb-datos", resolver);

  raiz.SBL = { partir, nodos, resolver, proveedor: (fn) => { if (typeof fn === "function") proveedores.push(fn); }, ESTADOS };
})();
