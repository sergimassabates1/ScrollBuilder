"use strict";
// Vista «Terminal» de la bandeja: una shell real en el equipo, con xterm.js. La salida llega por SSE
// (`/api/terminal/<id>/salida`, que repite lo último al reconectar) y lo que se teclea va por POST.
// El nodo es persistente: la web repinta el menú y vuelve a montar la vista, y las terminales siguen vivas.
// Todo texto con textContent (CSP); xterm.js y su addon van en este mismo directorio, sin CDN.
(function () {
  const { api, h, poner } = window.SBN;
  const RAIZ = "/ext/terminal/";
  const SOLO_TAILSCALE = "La terminal solo se abre por Tailscale"; // texto fijo: por el túnel de Cloudflare el servidor da 403
  const S = { listo: false, cargando: null, error: "", terminales: [], activa: null, carpetas: [], maximo: 4, carpeta: "casa", ctrl: false };

  const nodo = h("section", { class: "tm", "aria-label": "Terminal" });
  const barra = h("div", { class: "tm-barra" });
  const cuerpo = h("div", { class: "tm-cuerpo" });
  const teclas = h("div", { class: "tm-teclas", role: "toolbar", "aria-label": "Teclas especiales" });
  const estado = h("p", { class: "tm-estado", role: "status" });
  const acciones = h("div", { class: "tm-acciones" });
  const panel = h("div", { class: "tm-panel", hidden: true, role: "dialog", "aria-label": "Texto de la terminal" });
  cuerpo.append(panel);
  nodo.append(barra, cuerpo, acciones, teclas, estado);

  function script(src) {
    return new Promise((ok, mal) => {
      const s = document.createElement("script");
      s.src = src; s.onload = ok; s.onerror = () => mal(new Error(`no cargó ${src}`));
      document.head.append(s);
    });
  }
  function cargarXterm() {
    if (window.Terminal && window.FitAddon) return Promise.resolve();
    if (!S.cargando) S.cargando = script(RAIZ + "xterm.js").then(() => script(RAIZ + "addon-fit.js"));
    return S.cargando;
  }

  const colores = () => {
    const css = getComputedStyle(document.documentElement), v = (n, d) => css.getPropertyValue(n).trim() || d;
    return { background: v("--bg", "#0f1012"), foreground: v("--text", "#e7e8eb"), cursor: v("--accent", "#7c86ea"), selectionBackground: v("--accent-soft", "rgba(124,134,234,.3)") };
  };

  // --- una terminal ------------------------------------------------------------------------
  function conectar(t) {
    t.fuente = new EventSource(`/api/terminal/${t.id}/salida?desde=${t.pos || 0}`);
    t.fuente.onmessage = (ev) => {
      let d; try { d = JSON.parse(ev.data); } catch (_) { return; }
      const bin = atob(d.d), bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      t.pos = d.n; t.xterm.write(bytes);
    };
    // Si el servidor se reinició (un despliegue) o la sesión caducó, el navegador no reconecta solo:
    // se mira si la terminal sigue existiendo y, si no, se marca como terminada.
    t.fuente.onerror = () => { if (t.fuente.readyState === EventSource.CLOSED) comprobar(t); };
    t.fuente.addEventListener("fin", (ev) => {
      let c = null; try { c = JSON.parse(ev.data).codigo; } catch (_) { /* sin código */ }
      t.vivo = false; t.fuente.close();
      t.xterm.write(`\r\n\x1b[2m[la shell terminó${c === null ? "" : ` con código ${c}`}]\x1b[0m\r\n`);
      pintarBarra();
    });
  }

  async function comprobar(t) {
    if (!t.vivo) return;
    try {
      const r = await api("/api/terminal");
      const info = r.terminales.find((x) => x.id === t.id);
      if (info) { t.fuente.close(); conectar(t); return; } // aunque ya terminó: el flujo trae lo último y el aviso de fin
    } catch (e) { if (e.status !== 404) { setTimeout(() => comprobar(t), 5000); return; } }
    t.vivo = false; if (t.fuente) t.fuente.close();
    t.xterm.write("\r\n\x1b[2m[la terminal ya no existe: el servidor se reinició o se cerró. Abre una nueva con «+ Nueva»]\x1b[0m\r\n");
    pintarBarra();
  }

  // Lo tecleado va en orden: una petición detrás de otra, y lo que llega mientras tanto se junta.
  function enviar(t, texto) {
    t.cola = (t.cola || "") + texto;
    if (t.enviando) return;
    t.enviando = true;
    (async () => {
      while (t.cola) {
        const d = t.cola; t.cola = "";
        try { await api(`/api/terminal/${t.id}/entrada`, { metodo: "POST", cuerpo: { d } }); }
        catch (e) { t.cola = ""; if (e.status === 404) comprobar(t); else if (e.status !== 409) fallo(e); }
      }
      t.enviando = false;
    })();
  }

  function tecleado(t, d) {
    // Cada Enter con algo escrito marca la línea del comando: de ahí sale «copiar el último comando».
    if (d === "\r") { if (t.escrito) marcar(t); t.escrito = false; } else t.escrito = true;
    if (S.ctrl && d.length === 1) { // Ctrl pulsado en la barra: Ctrl+letra
      const c = d.toUpperCase().charCodeAt(0);
      if (c >= 64 && c <= 95) d = String.fromCharCode(c - 64);
      ponerCtrl(false);
    }
    enviar(t, d);
  }

  function ajustar(t) {
    if (!t.fit || !t.host.isConnected || !t.host.offsetWidth) return;
    try { t.fit.fit(); } catch (_) { return; }
    const { rows, cols } = t.xterm;
    if (rows === t.filas && cols === t.cols) return;
    t.filas = rows; t.cols = cols;
    api(`/api/terminal/${t.id}/tamano`, { metodo: "POST", cuerpo: { filas: rows, columnas: cols } }).catch(() => null);
  }

  function abrirEnPantalla(t) {
    if (t.xterm) return;
    t.host = h("div", { class: "tm-host", hidden: true });
    cuerpo.append(t.host);
    t.xterm = new window.Terminal({ cursorBlink: true, fontFamily: '"JetBrains Mono", ui-monospace, monospace', fontSize: 13, scrollback: 5000, theme: colores(), allowProposedApi: false });
    t.fit = new window.FitAddon.FitAddon();
    t.xterm.loadAddon(t.fit);
    t.xterm.open(t.host);
    t.xterm.onData((d) => tecleado(t, d));
    t.ro = new ResizeObserver(() => { clearTimeout(t.espera); t.espera = setTimeout(() => ajustar(t), 80); });
    t.ro.observe(t.host);
    conectar(t);
  }

  function activar(id) {
    if (S.activa !== id && !panel.hidden) { panel.hidden = true; panel.replaceChildren(); }
    S.activa = id;
    for (const t of S.terminales) { if (t.host) t.host.hidden = t.id !== id; }
    const t = S.terminales.find((x) => x.id === id);
    if (t) { requestAnimationFrame(() => { ajustar(t); t.xterm.focus(); }); }
    pintarBarra();
  }

  function anadir(info) {
    const t = { id: info.id, titulo: info.titulo, vivo: info.vivo, pos: 0 };
    S.terminales.push(t);
    abrirEnPantalla(t);
    return t;
  }

  function fallo(e) { estado.textContent = e && e.message ? e.message : "No se pudo."; }

  async function nueva() {
    estado.textContent = SOLO_TAILSCALE;
    try {
      const info = await api("/api/terminal", { metodo: "POST", cuerpo: { carpeta: S.carpeta, filas: 24, columnas: 80 } });
      const t = anadir(info);
      activar(t.id);
    } catch (e) { fallo(e); }
  }

  async function cerrar(t) {
    try { await api(`/api/terminal/${t.id}/cerrar`, { metodo: "POST", cuerpo: {} }); } catch (e) { if (e.status !== 404) { fallo(e); return; } }
    if (t.fuente) t.fuente.close();
    if (t.ro) t.ro.disconnect();
    if (t.xterm) t.xterm.dispose();
    if (t.host) t.host.remove();
    S.terminales = S.terminales.filter((x) => x !== t);
    if (S.activa === t.id) { if (S.terminales.length) activar(S.terminales[S.terminales.length - 1].id); else { S.activa = null; pintarBarra(); } }
    else pintarBarra();
  }

  // --- copiar y seleccionar texto ----------------------------------------------------------
  // Seleccionar a mano en el lienzo de xterm es casi imposible en el móvil: se copia con un botón o se abre
  // el texto como texto normal, donde la selección nativa del móvil sí funciona.
  function marcar(t) {
    const m = t.xterm.registerMarker(0);
    if (!m) return;
    (t.marcas = t.marcas || []).push(m);
    if (t.marcas.length > 50) t.marcas.shift();
  }

  // Las líneas [desde, hasta] del buffer como texto; las partidas por el ancho se vuelven a juntar.
  function texto(t, desde, hasta) {
    const b = t.xterm.buffer.active, out = [];
    for (let i = desde; i <= hasta; i++) {
      const l = b.getLine(i); if (!l) continue;
      const sig = b.getLine(i + 1), s = l.translateToString(!(sig && sig.isWrapped && i < hasta));
      if (l.isWrapped && out.length) out[out.length - 1] += s; else out.push(s);
    }
    while (out.length && !out[out.length - 1].trim()) out.pop();
    return out.join("\n");
  }
  const inicioLinea = (b, i) => { while (i > 0 && b.getLine(i) && b.getLine(i).isWrapped) i--; return i; };
  const prefijo = (a, c) => { let n = 0; while (n < a.length && n < c.length && a[n] === c[n]) n++; return n; };

  // El último comando con su salida: desde la última marca (o, tras recargar la página, desde la anterior línea
  // que empieza como el prompt de ahora) hasta lo último escrito, sin el prompt nuevo que espera en la última línea.
  function ultimoComando(t) {
    const b = t.xterm.buffer.active, cur = b.baseY + b.cursorY, curIni = inicioLinea(b, cur);
    const pc = texto(t, curIni, cur).trimEnd();
    const parecePrompt = (otra) => pc && prefijo(pc, otra) >= Math.min(pc.length, 4);
    const m = (t.marcas || []).filter((x) => !x.isDisposed && x.line >= 0 && x.line < curIni).pop();
    let ini = -1;
    if (m) ini = inicioLinea(b, m.line);
    else if (pc.length >= 3) {
      for (let i = curIni - 1; i >= 0 && ini < 0; i--) { if (!b.getLine(i).isWrapped && parecePrompt(texto(t, i, i))) ini = i; }
    }
    if (ini < 0) return "";
    const nuevoPrompt = parecePrompt(texto(t, ini, ini));
    return texto(t, ini, nuevoPrompt ? curIni - 1 : cur);
  }
  const todoElTexto = (t) => { const b = t.xterm.buffer.active; return texto(t, 0, b.length - 1); };

  async function copiarTexto(txt) {
    try { await navigator.clipboard.writeText(txt); return true; } catch (_) { /* cae al método antiguo */ }
    const ta = h("textarea", { readonly: true, style: "position:fixed;opacity:0;top:0;left:0" });
    ta.value = txt; document.body.append(ta); ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) { /* sin permiso */ }
    ta.remove();
    return ok;
  }
  let avisoT = null;
  function avisar(msg) { estado.textContent = msg; clearTimeout(avisoT); avisoT = setTimeout(() => { estado.textContent = SOLO_TAILSCALE; }, 2500); }
  async function copiar(txt, vacio) {
    if (!txt) { avisar(vacio); return false; }
    const ok = await copiarTexto(txt);
    avisar(ok ? `Copiado ✓ (${txt.split("\n").length} líneas)` : "No se pudo copiar: abre «Texto» y selecciónalo a mano.");
    return ok;
  }
  const activa = () => S.terminales.find((x) => x.id === S.activa);

  const SIN_COMANDO = "Aún no hay ningún comando que copiar.";
  function abrirTexto(modo) {
    const t = activa(); if (!t) return;
    t.xterm.blur();
    const pre = h("pre", { class: "tm-texto", tabindex: "0" });
    const ver = (m) => {
      const txt = m === "ultimo" ? ultimoComando(t) : todoElTexto(t);
      pre.textContent = txt || (m === "ultimo" ? SIN_COMANDO : "La terminal está vacía.");
      panel.dataset.modo = m;
      for (const b of panel.querySelectorAll("[data-modo]")) b.setAttribute("aria-pressed", b.dataset.modo === m ? "true" : "false");
      pre.scrollTop = m === "ultimo" ? 0 : pre.scrollHeight;
    };
    const btn = (txt, extra, fn) => h("button", { class: "tm-tecla", type: "button", onclick: fn, ...extra }, txt);
    const seleccionar = () => { const r = document.createRange(); r.selectNodeContents(pre); const s = getSelection(); s.removeAllRanges(); s.addRange(r); };
    poner(panel,
      h("div", { class: "tm-panel-barra" },
        btn("Último comando", { "data-modo": "ultimo", "aria-pressed": "false" }, () => ver("ultimo")),
        btn("Todo", { "data-modo": /*id*/"todo", "aria-pressed": "false" }, () => ver(/*id*/"todo")),
        btn("Seleccionar todo", {}, seleccionar),
        btn("Copiar", {}, () => copiar(pre.textContent === SIN_COMANDO ? "" : pre.textContent, SIN_COMANDO)),
        btn("Cerrar", { class: "tm-tecla tm-cerrar" }, cerrarTexto)),
      pre);
    panel.hidden = false;
    ver(modo);
  }
  function cerrarTexto() { panel.hidden = true; panel.replaceChildren(); const t = activa(); if (t) t.xterm.focus(); }

  // Los botones no quitan el foco al terminal (en el móvil, el teclado se queda) salvo «Texto», que lo baja.
  const accion = (txt, titulo, fn) => h("button", { class: "tm-tecla", type: "button", title: titulo, onmousedown: (ev) => ev.preventDefault(), onclick: fn }, txt);
  acciones.append(
    accion("Copiar último comando", "Copia el último comando y su salida", () => { const t = activa(); if (t) copiar(ultimoComando(t), SIN_COMANDO); }),
    accion("Texto…", "Abre el texto para seleccionarlo a mano", () => abrirTexto(/*id*/"todo")));

  // --- barra y teclas ----------------------------------------------------------------------
  function pintarBarra() {
    const pestanas = S.terminales.map((t) => h("span", { class: `tm-tab${t.id === S.activa ? " on" : ""}${t.vivo ? "" : " muerta"}` },
      h("button", { class: "tm-tab-b", type: "button", onclick: () => activar(t.id), "aria-pressed": t.id === S.activa ? "true" : "false" }, t.titulo),
      h("button", { class: "tm-x", type: "button", title: "Cerrar esta terminal", "aria-label": `Cerrar ${t.titulo}`, onclick: () => cerrar(t) }, "×")));
    const lleno = S.terminales.length >= S.maximo;
    const sel = h("select", { class: "tm-sel", "aria-label": "Carpeta de la terminal nueva", onchange: (ev) => { S.carpeta = ev.target.value; } },
      ...S.carpetas.map((c) => h("option", { value: c.id, selected: c.id === S.carpeta }, c.nombre)));
    poner(barra, h("div", { class: "tm-tabs" }, ...pestanas), sel,
      h("button", { class: "btn sm pri", type: "button", disabled: lleno, title: lleno ? `Máximo ${S.maximo} terminales` : "Abrir otra terminal", onclick: nueva }, "+ Nueva"));
  }

  function ponerCtrl(v) { S.ctrl = v; const b = teclas.querySelector("[data-k=ctrl]"); if (b) { b.setAttribute("aria-pressed", v ? "true" : "false"); b.classList.toggle("on", v); } }
  const TECLAS = [["Esc", "\x1b"], ["Tab", "\t"], ["Ctrl", null], ["↑", "\x1b[A"], ["↓", "\x1b[B"], ["←", "\x1b[D"], ["→", "\x1b[C"], ["Ctrl+C", "\x03"]];
  for (const [nombre, seq] of TECLAS) {
    teclas.append(h("button", {
      class: "tm-tecla", type: "button", "data-k": nombre === "Ctrl" ? "ctrl" : null, "aria-pressed": nombre === "Ctrl" ? "false" : null,
      // mousedown no quita el foco al terminal (en el móvil, el teclado se queda)
      onmousedown: (ev) => ev.preventDefault(),
      onclick: () => {
        if (nombre === "Ctrl") { ponerCtrl(!S.ctrl); return; }
        const t = S.terminales.find((x) => x.id === S.activa);
        if (t) { enviar(t, seq); t.xterm.focus(); }
      },
    }, nombre));
  }

  // --- arranque ---------------------------------------------------------------------------
  async function iniciar() {
    S.error = ""; estado.className = "loading"; estado.textContent = "Abriendo la terminal…";
    try {
      await cargarXterm();
      const r = await api("/api/terminal");
      S.carpetas = r.carpetas || []; S.maximo = r.maximo || 4;
      if (!S.carpetas.some((c) => c.id === S.carpeta)) S.carpeta = (S.carpetas[0] || {}).id || "casa";
      for (const info of r.terminales) if (!S.terminales.some((t) => t.id === info.id)) anadir(info);
      S.listo = true; estado.className = "tm-estado"; estado.textContent = SOLO_TAILSCALE;
      if (!S.terminales.length) await nueva(); else activar(S.activa || S.terminales[0].id);
      pintarBarra();
    } catch (e) {
      S.cargando = null; estado.className = "tm-estado";
      if (e && e.status === 403) { estado.textContent = e.message || SOLO_TAILSCALE; return; } // por el túnel de Cloudflare: el servidor lo dice claro
      poner(estado, "No se pudo abrir la terminal. ", h("button", { class: "btn sm", type: "button", onclick: iniciar }, "Reintentar"));
      if (e && e.message) estado.title = e.message;
    }
  }

  function montar(donde) {
    donde.replaceWith(nodo);
    if (!S.listo) { if (!S.iniciando) { S.iniciando = true; iniciar().finally(() => { S.iniciando = false; }); } return; }
    const t = S.terminales.find((x) => x.id === S.activa);
    if (t) requestAnimationFrame(() => { ajustar(t); t.xterm.focus(); });
  }
  const refrescar = () => { const t = S.terminales.find((x) => x.id === S.activa); if (t) ajustar(t); };

  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { for (const t of S.terminales) if (t.xterm) t.xterm.options.theme = colores(); });
  window.BandejaExt.vista("terminal", { montar, refrescar });
})();
