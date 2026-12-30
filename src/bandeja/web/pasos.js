"use strict";
// Los pasos de una «Acción en tu PC» (bloqueo_pc.py): lo que se lee va como texto y lo que se pega en la terminal, en su bloque
// con «Copiar». Lo usan el Feed (mazo_web/cartas.js) y las tarjetas del chat y de la Bandeja (preguntas.js).
// `partir` no toca el DOM: tests/js/pasos.test.js la carga con `require`.
(function (root) {
  // Órdenes con las que puede empezar un paso escrito en prosa (los avisos sin `pasos` estructurados). Fuera las que también son una
  // palabra corriente en inglés («make», «go», «open»): en la duda, se queda como texto.
  const ORDEN = /^(?:\$ )?(?:sudo|cd|cp|mv|rm|ln|mkdir|chmod|chown|export|git|gh|npm|npx|pnpm|yarn|uv|uvx|pip3?|python3?|docker|systemctl|journalctl|loginctl|tailscale|cloudflared|claude|codex|bandeja|scrollbuilder|curl|wget|ssh|scp|rsync|brew|apt|apt-get|snap|flatpak|bash|sh) /;
  const RUTA = /^(?:~|\.{1,2})?\/\S+(?: -.*)?$/; // una ruta, si es el paso entero o lleva opciones
  // Señales de frase detrás de la orden («sudo x y luego recarga», «x (pide contraseña)»): copiarla rompería algo, así que se lee.
  const PROSA = /\s(?:y|e|o|luego|después|para|and|then|or)\s|\([\p{L}]+[\s)]|[:,]\s|[«“]/iu;
  const esOrden = (t) => (ORDEN.test(t) || RUTA.test(t)) && !PROSA.test(t);
  const sinPunto = (t) => t.trim().replace(/(\w)\.$/, "$1");
  const limpia = (t) => sinPunto(t.replace(/^\$ /, ""));

  // Un paso en prosa → `{ texto, comando }`: «`orden`» entre acentos graves, «Texto: orden» o la orden sola.
  function unPaso(t) {
    const s = String(t || "").trim();
    const g = /^([^`]*)`([^`]+)`([^`]*)$/.exec(s);
    if (g) return { texto: [g[1].trim().replace(/:$/, ""), g[3].trim().replace(/^[.:]$/, "")].filter(Boolean).join(" … "), comando: g[2].trim() };
    if (esOrden(s)) return { texto: "", comando: limpia(s) };
    const d = /^([^:]{3,90}):\s+(.+)$/.exec(s);
    if (d && esOrden(d[2])) return { texto: d[1].trim(), comando: limpia(d[2]) };
    return { texto: s, comando: "" };
  }

  // La pregunta de una «Acción en tu PC» → `{ accion, pasos: [{ texto, comando, valor? }] }`; `null` si no lo es. Manda `q.pasos`; en un aviso
  // antiguo se sacan de «acción · Cómo: 1) … 2) …». Un comando sin numerar no se parte.
  function partir(q) {
    if (!q || q.bloqueoPc !== true) return null;
    const m = /^([\s\S]+?) · Cómo: ([\s\S]+)$/.exec(String(q.question || ""));
    const accion = (m ? m[1] : String(q.question || "")).trim();
    if (Array.isArray(q.pasos)) {
      return { accion, pasos: q.pasos.filter((p) => p && (p.texto || p.comando || p.valor)).map((p) => ({ texto: String(p.texto || ""), comando: String(p.comando || ""), ...(p.valor ? { valor: String(p.valor) } : {}) })) };
    }
    if (!m) return { accion, pasos: [] };
    const t = m[2].trim();
    const trozos = /^1[).]\s/.test(t) ? t.split(/\s+(?=\d{1,2}[).]\s)/).map((x) => x.replace(/^\d{1,2}[).]\s+/, "")) : [t];
    return { accion, pasos: trozos.map(unPaso) };
  }

  // Todos los comandos de una vez, o "" si no se puede sin riesgo. Con «&&» la terminal lee el bloque entero antes de empezar (una línea
  // no se cuela como contraseña de `sudo`) y para en el primero que falla. No se ofrece con algo a mano en medio (se lo saltaría) ni
  // si un comando lleva «;», «||», «&» o «#», que cambian qué se ejecuta al encadenarlo.
  function todo(pasos) {
    const con = pasos.map((p, i) => (p.comando ? i : -1)).filter((i) => i >= 0);
    if (con.length < 2 || con[con.length - 1] - con[0] !== con.length - 1) return "";
    const cs = con.map((i) => pasos[i].comando);
    return cs.some((c) => /;|\|\||(^|[^&])&([^&]|$)|\\\s*$|(^|\s)#/.test(c)) ? "" : cs.join(" &&\n");
  }

  // Todo el proceso como texto, para pegarlo de una vez en otro sitio. Con comandos no: eso es `todo`, para la terminal.
  function entero(pasos) {
    if (pasos.some((p) => p.comando) || !pasos.some((p) => p.valor)) return "";
    return pasos.map((p, i) => [pasos.length > 1 ? `${i + 1}. ${p.texto || ""}`.trim() : p.texto, p.valor].filter(Boolean).join("\n")).join("\n\n");
  }

  // Al portapapeles. Sin HTTPS el navegador no da `navigator.clipboard`: se copia desde un campo oculto.
  async function copiar(texto) {
    try { await navigator.clipboard.writeText(texto); return true; } catch (_) { /* sin permiso o sin HTTPS */ }
    const foco = document.activeElement;
    const ta = document.createElement("textarea");
    ta.value = texto; ta.readOnly = true; ta.style.cssText = "position:fixed;top:0;left:0;opacity:0;font-size:16px";
    document.body.append(ta);
    ta.select(); ta.setSelectionRange(0, texto.length);
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) { /* no se pudo */ }
    ta.remove();
    if (foco && foco.focus) foco.focus({ preventScroll: true });
    return ok;
  }

  const nodo = (tag, clase, texto) => { const e = document.createElement(tag); if (clase) e.className = clase; if (texto) e.textContent = texto; return e; };
  const SVG = "http://www.w3.org/2000/svg";
  function icono(px, trazos) {
    const s = document.createElementNS(SVG, "svg");
    for (const [k, v] of Object.entries({ width: px, height: px, viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", "stroke-width": "1.4", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) s.setAttribute(k, v);
    const p = document.createElementNS(SVG, "path"); p.setAttribute("d", trazos); s.append(p);
    return s;
  }
  const iconoPc = (px) => icono(px, /*id*/"M2 3h12v8H2zM6 13.5h4");
  const iconoCopiar = () => icono(14, /*id*/"M6 6h7.5v7.5H6zM3.5 10H2.5V2.5H10v1");

  // Las direcciones de un texto, como enlaces que se abren en otra pestaña (las reconoce enlaces.js); lo demás, texto.
  // El enlace enseña la dirección tal como está escrita: seleccionar y copiar la tarjeta tiene que dar el mismo texto.
  function enlazar(texto) {
    const t = String(texto == null ? "" : texto), frag = document.createDocumentFragment();
    for (const c of root.SBL ? root.SBL.partir(t, {}) : [{ tipo: "txt", t }]) {
      if (c.tipo !== "url" && c.tipo !== "web") { frag.append(c.t); continue; }
      const a = nodo("a", "enlace-web", c.t);
      a.href = c.url; a.title = c.url; a.target = "_blank"; a.rel = "noopener noreferrer";
      frag.append(a);
    }
    return frag;
  }

  // «sigue» mientras quede algo por ver dentro de la lista: funde su borde de abajo para que se note que se desliza.
  function avisaSiSigue(lista) {
    const mira = () => lista.classList.toggle("sigue", lista.scrollTop + lista.clientHeight < lista.scrollHeight - 2);
    lista.addEventListener("scroll", mira, { passive: true });
    if (root.ResizeObserver) new ResizeObserver(mira).observe(lista);
  }

  // `texto`: lo que se copia, o una función que lo da al tocar (un campo que se puede editar).
  function boton(clase, etiqueta, nombre, texto) {
    const b = nodo("button", clase); b.type = "button"; b.setAttribute("aria-label", nombre);
    const t = nodo("span", "", etiqueta); t.setAttribute("aria-live", "polite");
    b.append(iconoCopiar(), t);
    let reloj = 0;
    b.addEventListener("click", async () => {
      const ok = await copiar(typeof texto === "function" ? texto() : texto);
      t.textContent = ok ? "Copiado" : "Cópialo a mano";
      b.classList.toggle("ok", ok); b.classList.toggle("no", !ok);
      clearTimeout(reloj);
      reloj = setTimeout(() => { t.textContent = etiqueta; b.classList.remove("ok", "no"); }, 2000);
    });
    return b;
  }

  // La lista numerada. Con un solo paso no hay número; con varios comandos seguidos, «Copiar todo».
  function dom(pasos) {
    if (!pasos.length) return null;
    const caja = nodo("div", "pasos-pc");
    const lista = nodo("ol", pasos.length > 1 ? "" : "uno");
    for (const p of pasos) {
      const li = nodo("li");
      const dentro = nodo("div", "pasos-pc-p");
      if (p.texto) { const t = nodo("p"); t.append(enlazar(p.texto)); dentro.append(t); }
      const pega = p.comando || p.valor; // `valor`: lo que se pega en un campo, no en la terminal
      if (pega) {
        const bloque = nodo("div", /\n/.test(pega.trim()) ? "pasos-pc-cmd varias" : "pasos-pc-cmd"); // un encargo de varias líneas no cabe en una
        const code = nodo("code"); code.append(p.valor && !p.comando ? enlazar(pega) : pega); code.translate = false;
        bloque.append(code, boton("pasos-pc-b", "Copiar", `Copiar: ${pega}`, pega));
        dentro.append(bloque);
      }
      li.append(dentro);
      lista.append(li);
    }
    caja.append(lista);
    avisaSiSigue(lista);
    const juntos = todo(pasos);
    const proceso = juntos ? "" : entero(pasos);
    if (juntos) caja.append(boton("pasos-pc-todo", "Copiar todo", "Copiar todos los comandos", juntos));
    else if (proceso && pasos.length > 1) caja.append(boton("pasos-pc-todo", "Copiar todo", "Copiar todos los pasos", proceso));
    return caja;
  }

  const API = { partir, todo, entero, dom, enlazar, iconoPc, copiar: (nombre, texto) => boton("pasos-pc-b", "Copiar", nombre, texto) };
  root.SBPASOS = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
