"use strict";
// Vista interna «Afinar las llamadas» (`/#llamadas-afinar`, sin menú; el registro que ve la persona es llamadas-registro.js): lo que pasó en cada llamada, mientras pasaba. Ahora
// el centro son los turnos: lo que dijo la persona, lo que se decidió (acción, motor, confianza, ruta, ms),
// lo que contestó la voz y un «Bien»/«Mal» con motivo por turno; «Exportar valorados» baja el JSONL para afinar.
// En una llamada a un tercero no se enseña ni se exporta lo dicho. Abajo: a la izquierda (o arriba
// en el móvil) la lista con fecha, duración, motor, turnos, encargos, errores, mejoras y latencia; al
// elegir una, la línea de tiempo con quién habló, las herramientas (args y resultado), las latencias,
// los errores y las mejoras resaltados. Arriba, el audio de la llamada y las mejoras anotadas. Cada
// evento se puede valorar «Bien»/«Mal» con un comentario, y la llamada lleva una nota general. El
// botón «Exportar para el juez» descarga el Markdown (prompt, línea de tiempo, latencias, votos y
// mejoras) y el JSON con todo. Las llamadas antiguas (por tarjetas) se enseñan con sus `turnos`.
(function () {
  const { api, h } = BandejaExt;
  const AQUI = document.currentScript && document.currentScript.src;
  const S = { lista: [], mejoras: [], sel: null, detalle: null, cargando: false, error: "", audio: null };
  let nodo = null;

  const puro = () => window.SBLLLIVE_PURO;
  const fm = (iso) => {
    const d = new Date(iso || "");
    if (!iso || Number.isNaN(d.getTime())) return String(iso || "");
    try { return d.toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" }); } catch (_) { return d.toISOString(); }
  };
  const dur = (s) => {
    const n = Math.max(0, Math.round(Number(s) || 0));
    return `${String(Math.floor(n / 60)).padStart(2, "0")}:${String(n % 60).padStart(2, "0")}`;
  };
  const mmss = (t) => {
    const p = puro();
    if (p && p.mmss) return p.mmss(t);
    return dur((Number(t) || 0) / 1000);
  };
  const num = (n) => (Number(n) || 0).toLocaleString("es-ES");
  const eur = (v) => `${(Number(v) || 0).toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;

  function asegurarPuro() {
    if (window.SBLLLIVE_PURO) return Promise.resolve(window.SBLLLIVE_PURO);
    return new Promise((ok) => {
      const el = document.createElement("script");
      el.src = "/ext/llamada/llamada-live-puro.js"; // del paquete; normalmente ya está cargado
      el.addEventListener("load", () => ok(window.SBLLLIVE_PURO || null));
      el.addEventListener("error", () => ok(null));
      document.head.append(el);
    });
  }

  function descargar(nombre, texto, tipo) {
    const url = URL.createObjectURL(new Blob([texto], { type: tipo }));
    const a = h("a", { href: url, download: nombre });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => { try { URL.revokeObjectURL(url); } catch (_) { /* nada */ } }, 1500);
  }

  // --- lista --------------------------------------------------------------------------------------

  function pintarMejoras() {
    if (!S.mejoras.length) {
      S.nodos.mejoras.replaceChildren(h("p", { class: "llv-vacio" }, "No hay mejoras anotadas."));
      return;
    }
    S.nodos.mejoras.replaceChildren(...S.mejoras.map((m) => {
      const hecha = m.estado === "hecha";
      return h("div", { class: `llv-mejora${hecha ? " hecha" : ""}` },
        h("span", { class: "llv-mejora-t" }, m.texto || ""),
        h("span", { class: "llv-mejora-m" }, `${fm(m.at)}${m.llamada ? ` · ${m.llamada}` : ""}${hecha ? /*tr*/" · hecha" : ""}`),
        h("button", {
          class: "btn sm", type: "button",
          onclick: () => marcarMejora(m),
        }, hecha ? "Reabrir" : "Hecha"));
    }));
  }

  async function marcarMejora(m) {
    const estado = m.estado === "hecha" ? "nueva" : "hecha";
    try {
      const r = await api(`/api/llamadas/mejoras/${encodeURIComponent(m.id)}`, { metodo: "POST", cuerpo: { estado } });
      const nueva = r && r.mejora ? r.mejora : { ...m, estado };
      S.mejoras = S.mejoras.map((x) => (x.id === m.id ? nueva : x));
      if (S.detalle && S.detalle.mejoras) S.detalle.mejoras = S.detalle.mejoras.map((x) => (x.id === m.id ? nueva : x));
      pintarMejoras();
      if (S.detalle) pintarDetalle();
    } catch (e) { S.error = `No pude marcar la mejora: ${(e && e.message) || "error"}`; pintar(); }
  }

  function resumenVotos(v) {
    const bien = (v && v.bien) || 0;
    const mal = (v && v.mal) || 0;
    if (!bien && !mal) return h("span", { class: "llv-sinvotos" }, "sin valorar");
    return h("span", {}, h("span", { class: "llv-bien" }, /*tr*/`${bien} bien`), " · ", h("span", { class: "llv-mal" }, /*tr*/`${mal} mal`));
  }

  function contarVotos(vals) {
    const out = { bien: 0, mal: 0 };
    Object.values(vals || {}).forEach((v) => { if (v && out[v.valor] !== undefined) out[v.valor] += 1; });
    return out;
  }

  function pintarLista() {
    if (!S.lista.length) {
      S.nodos.lista.replaceChildren(h("p", { class: "llv-vacio" }, "Todavía no hay llamadas."));
      return;
    }
    S.nodos.lista.replaceChildren(...S.lista.map((x) => h("button", {
      class: `llv-item${x.id === S.sel ? " sel" : ""}`, type: "button", onclick: () => abrir(x.id),
      "aria-pressed": x.id === S.sel ? "true" : "false",
    },
    h("span", { class: "llv-item-f" }, fm(x.inicio)),
    h("span", { class: "llv-item-d" }, `${dur(x.segundos)} · ${x.motor || ""}`),
    h("span", { class: "llv-item-n" },
      /*tr*/`${num(x.turnos)} turnos · ${num(x.encargos)} encargos · ${num(x.errores)} errores · ${num(x.mejoras)} mejoras`),
    h("span", { class: "llv-item-l" }, (x.coste_eur ? /*tr*/`coste ${eur(x.coste_eur)} · ` : "") + (x.latencia_mediana ? /*tr*/`latencia ${x.latencia_mediana} ms` : (x.nueva ? "sin latencia" : /*tr*/"llamada antigua"))),
    h("span", { class: "llv-item-v" }, resumenVotos(x.valoradas), x.tercero ? h("span", { class: "llv-chip" }, "tercero") : null))));
  }

  // --- detalle: línea de tiempo -------------------------------------------------------------------

  // Quién usa la bandeja lo dice el núcleo en el detalle (`usuario {nombre, tipo}`): sus turnos llevan ese `tipo`.
  const yo = () => (S.detalle && S.detalle.usuario) || { nombre: "Tú", tipo: "usuario" };
  const nombreDe = (tipo) => ({ [yo().tipo]: yo().nombre, ia: "Scroll Builder", herramienta: "Herramienta", error: "Error", mejora: "Mejora", uso: "Tokens", turno_fin: `Fin de ${yo().nombre}`, primer_audio: "Primer audio", inicio: "Inicio", fin: "Fin", interrupcion: "Interrupción", reconexion: "Reconexión", goaway: "goAway", audio_modo: "Modo de audio", hablar: "Hablar", corte_voz: "Corte con la voz", evento_store: "Aviso de Scroll Builder", consulta_tarde: "Consulta que llegó tarde", sin_respuesta: "Turno sin respuesta" }[tipo] || tipo);

  function textoEvento(ev) {
    if (ev.tipo === yo().tipo || ev.tipo === "ia") return ev.texto || "";
    if (ev.tipo === "herramienta") return [`${ev.nombre || ""}`, ev.args ? `args: ${ev.args}` : "", ev.resultado ? `→ ${ev.resultado}` : "", `${ev.ms || 0} ms${ev.enviada === false ? " (sin contestar)" : ""}`].filter(Boolean).join(" · ");
    if (ev.tipo === "error") return ev.mensaje || ev.texto || "";
    if (ev.tipo === "mejora") return ev.texto || "";
    if (ev.tipo === "evento_store") return ev.texto || "";
    if (ev.tipo === "consulta_tarde") return /*tr*/`tardó ${num(Math.round((ev.ms || 0) / 1000))} s`;
    if (ev.tipo === "sin_respuesta") return /*tr*/`${num(Math.round((ev.ms || 0) / 1000))} s callada: se le recordó que contestara`;
    if (ev.tipo === "uso" && ev.uso) return /*tr*/`entrada ${num(ev.uso.entrada_audio)} audio + ${num(ev.uso.entrada_texto)} texto · salida ${num(ev.uso.salida_audio)} audio + ${num(ev.uso.salida_texto)} texto`;
    if (ev.tipo === "inicio") return `${ev.modelo || ""} · ${ev.voz || ""} · ${ev.idioma || ""} · prompt ${ev.instrucciones_hash || ""}`;
    if (ev.tipo === "audio_modo") return ev.texto || "";
    if (ev.tipo === "hablar") return `${yo().nombre} pulsa «Hablar»: corta a la IA y abre el micro`;
    if (ev.tipo === "corte_voz") return `${yo().nombre} corta a la IA hablando (${ev.texto || ""})`;
    if (ev.tipo === "fin") return ev.segundos == null ? "" : `${ev.segundos} s`;
    return "";
  }

  function filaEvento(ev, i, d) {
    const val = (d.valoraciones || {})[String(i)];
    const comentario = h("input", { type: "text", class: "llv-comentario", placeholder: "Comentario (opcional)", "aria-label": `Comentario del evento ${i + 1}` });
    comentario.value = val && val.comentario ? val.comentario : "";
    const boton = (v, texto) => h("button", {
      class: `btn sm${val && val.valor === v ? " pri" : ""}`, type: "button",
      onclick: () => valorar(i, v, comentario.value),
    }, texto);
    const sello = val ? h("span", { class: `llv-voto ${val.valor}` }, val.valor === "bien" ? "Bien" : "Mal") : null;
    return h("div", { class: `llv-ev llv-ev-${ev.tipo}`, "data-indice": String(i), onclick: (e) => { if (!e.target.closest("button,input")) saltarAudio(ev); } },
      h("span", { class: "llv-t" }, mmss(ev.t)),
      h("span", { class: "llv-quien" }, nombreDe(ev.tipo)),
      h("span", { class: "llv-texto" }, textoEvento(ev)),
      ev.tipo === yo().tipo ? null : h("span", { class: "llv-vot" }, sello, boton("bien", "Bien"), boton("mal", "Mal"), comentario));
  }

  const num1 = (n) => (Number(n) || 0).toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const chip = (texto, clase) => h("span", { class: `llv-chip${clase ? ` llv-c-${clase}` : ""}` }, texto);
  const hora = (iso) => {
    const d = new Date(iso || "");
    return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  };

  function chipsDecision(f) {
    const out = [chip(`acción: ${f.accion || "—"}`)];
    if (f.motor) out.push(chip(/*tr*/`motor: ${f.motor}`));
    if (f.confianza !== null && f.confianza !== undefined) out.push(chip(/*tr*/`confianza ${num1(f.confianza)}`));
    if (f.ruta) out.push(chip(/*tr*/`ruta: ${f.ruta}`, f.ruta === "auto" ? "ok" : "aviso"));
    if (f.ms !== null && f.ms !== undefined) out.push(chip(`${num(f.ms)} ms`, "mono"));
    out.push(chip(f.ejecutado ? "ejecutado" : "sin ejecutar", f.ejecutado ? "ok" : ""));
    return out;
  }

  function filaTurno(f) {
    const val = f.valoracion;
    const motivo = h("input", { type: "text", class: "llv-comentario", placeholder: "Motivo (opcional)", "aria-label": "Motivo de la valoración" });
    motivo.value = (val && val.comentario) || "";
    let fila = null;
    const votar = (v) => {
      const valor = val && val.valor === v ? "quitar" : v;
      votarTurno(f, valor, motivo.value, () => fila);
    };
    const boton = (v, texto) => h("button", {
      class: `btn sm llv-voto-b${val && val.valor === v ? ` marcado ${v}` : ""}`, type: "button", "aria-pressed": val && val.valor === v ? "true" : "false",
      onclick: () => votar(v),
    }, texto);
    motivo.addEventListener("change", () => { if (val) votarTurno(f, val.valor, motivo.value, () => fila); });
    fila = h("div", { class: `llv-turno${val ? ` ${val.valor}` : ""}`, "data-clave": f.clave },
      h("span", { class: "llv-t" }, f.t !== null && f.t !== undefined ? mmss(f.t) : hora(f.at)),
      h("div", { class: "llv-turno-c" },
        h("p", { class: "llv-dijo" }, f.privada ? h("em", {}, "Llamada a un tercero: no se guarda lo dicho") : `«${f.texto || ""}»`),
        h("div", { class: "llv-chips" }, ...chipsDecision(f)),
        f.decir ? h("p", { class: "llv-respuesta" }, f.decir) : null,
        f.motivo ? h("p", { class: "llv-fallo" }, f.motivo) : null,
        val ? h("div", { class: "llv-motivo" }, motivo) : null),
      h("span", { class: "llv-turno-v" }, boton("bien", "Bien"), boton("mal", "Mal")));
    return fila;
  }

  async function votarTurno(f, valor, comentario, nodoFila) {
    if (!S.detalle) return;
    try {
      const r = await api(`/api/llamadas/${encodeURIComponent(S.detalle.id)}/valorar`, { metodo: "POST", cuerpo: { clave: f.clave, valor, comentario } });
      S.detalle.valoraciones = (r && r.valoraciones) || S.detalle.valoraciones || {};
      const nueva = S.detalle.valoraciones[f.clave];
      f.valoracion = nueva ? { valor: nueva.valor, comentario: nueva.comentario || "" } : null;
      const fila = nodoFila();
      if (fila) fila.replaceWith(filaTurno(f));
      const item = S.lista.find((x) => x.id === S.detalle.id);
      if (item) { item.valoradas = contarVotos(S.detalle.valoraciones); pintarLista(); }
    } catch (e) { S.error = `No pude guardar la valoración: ${(e && e.message) || "error"}`; pintar(); }
  }

  function saltarAudio(ev) {
    if (!S.audio) return;
    S.audio.currentTime = Math.max(0, (Number(ev.t) || 0) / 1000);
    S.audio.play().catch(() => null);
  }

  function pintarLatencias(d) {
    const lat = d.latencias || {};
    if (!lat.turnos || !lat.turnos.length) return h("p", { class: "llv-vacio" }, "Sin latencias medidas.");
    return h("div", { class: "llv-latencias" },
      h("div", { class: "llv-lat-cab" }, `Mediana: ${lat.mediana} ms`),
      ...lat.turnos.map((t, i) => h("div", { class: "llv-lat" }, `Turno ${i + 1}: ${mmss(t.turno_fin)} → ${mmss(t.primer_audio)} · ${t.ms} ms`)));
  }

  function pintarDetalle() {
    const d = S.detalle;
    const caja = S.nodos.detalle;
    if (!d) { caja.replaceChildren(h("p", { class: "llv-vacio" }, "Elige una llamada de la lista.")); return; }
    const eventos = Array.isArray(d.eventos) ? d.eventos : [];
    const turnos = Array.isArray(d.turnos) ? d.turnos : [];
    const registro = Array.isArray(d.registro) ? d.registro : [];
    const transcripcion = Array.isArray(d.transcripcion) ? d.transcripcion : [];
    const nota = h("textarea", { class: "llv-nota", rows: "3", placeholder: "Nota general de la llamada", "aria-label": "Nota general de la llamada" });
    nota.value = d.nota || "";
    S.audio = d.audio ? h("audio", { class: "llv-audio", controls: true, preload: "metadata", src: `/api/llamada/live/audio/${encodeURIComponent(d.id)}` }) : null;
    const linea = eventos.length
      ? eventos.map((ev, i) => filaEvento(ev, i, d))
      : turnos.length
        ? turnos.map((t) => h("div", { class: "llv-ev llv-ev-turno" }, h("span", { class: "llv-t" }, fm(t.at)), h("span", { class: "llv-texto" }, t.texto || t.decir || t.evento || "")))
        : transcripcion.length
          ? transcripcion.map((t) => h("div", { class: "llv-ev llv-ev-turno" }, h("span", { class: "llv-t" }, fm(t.at)), h("span", { class: "llv-quien" }, t.quien === "Bandeja" ? "Scroll Builder" : t.quien || ""), h("span", { class: "llv-texto" }, t.texto || "")))
          : [h("p", { class: "llv-vacio" }, "Sin eventos.")];
    caja.replaceChildren(...[
      h("div", { class: "llv-det-cab" },
        h("h3", {}, d.id),
        h("span", { class: "llv-det-m" }, `${fm(d.inicio)} · ${dur(d.segundos)} · ${d.motor || ""}${d.coste_eur ? /*tr*/` · coste ${eur(d.coste_eur)}` : ""}${eventos.length ? /*tr*/` · ${eventos.length} eventos` : turnos.length ? /*tr*/` · ${turnos.length} turnos` : ""}`),
        h("span", { class: "spacer" }),
        h("a", { class: "btn sm", href: `/api/llamadas/exportar.jsonl?llamada=${encodeURIComponent(d.id)}&todas=1`, download: "" }, "JSONL de esta llamada"),
        h("button", { class: "btn sm", type: "button", onclick: exportarMd }, "Exportar para el juez"),
        h("button", { class: "btn sm", type: "button", onclick: exportarJson }, "JSON")),
      d.tercero ? h("p", { class: "llv-estado" }, "Llamada a un tercero: no se guarda lo dicho, ni el audio, ni notas ni comentarios, y no sale en el JSONL.") : null,
      S.audio,
      h("h4", { class: "llv-sec" }, "Turnos y decisiones"),
      registro.length
        ? h("div", { class: "llv-turnos" }, ...registro.map(filaTurno))
        : h("p", { class: "llv-vacio" }, `Esta llamada no tiene turnos de ${yo().nombre}.`),
      h("details", { class: "llv-tecnico" },
        h("summary", {}, `Todos los eventos (${linea.length})`),
        h("div", { class: "llv-linea" }, ...linea)),
      h("h4", { class: "llv-sec" }, "Latencias"),
      pintarLatencias(d),
      d.tercero ? null : h("h4", { class: "llv-sec" }, "Nota general"),
      d.tercero ? null : nota,
      d.tercero ? null : h("div", { class: "llv-acciones" }, h("button", { class: "btn", type: "button", onclick: () => guardarNota(nota.value) }, "Guardar nota")),
      d.mejoras && d.mejoras.length ? h("div", { class: "llv-det-mejoras" }, h("h4", { class: "llv-sec" }, "Mejoras de esta llamada"), ...d.mejoras.map((m) => h("div", { class: `llv-mejora${m.estado === "hecha" ? " hecha" : ""}` }, h("span", {}, m.texto || ""), h("small", {}, `${mmss(m.t)} · ${m.estado || "nueva"}`)))) : null].filter(Boolean));
  }

  async function valorar(indice, valor, comentario) {
    if (!S.detalle) return;
    try {
      const r = await api(`/api/llamadas/${encodeURIComponent(S.detalle.id)}/valorar`, { metodo: "POST", cuerpo: { indice, valor, comentario } });
      S.detalle.valoraciones = (r && r.valoraciones) || S.detalle.valoraciones || {};
      pintarDetalle();
    } catch (e) { S.error = `No pude guardar la valoración: ${(e && e.message) || "error"}`; pintar(); }
  }

  async function guardarNota(texto) {
    if (!S.detalle) return;
    try {
      const r = await api(`/api/llamadas/${encodeURIComponent(S.detalle.id)}/valorar`, { metodo: "POST", cuerpo: { nota: texto } });
      S.detalle.nota = (r && r.nota) || texto;
      pintarDetalle();
    } catch (e) { S.error = `No pude guardar la nota: ${(e && e.message) || "error"}`; pintar(); }
  }

  async function exportarMd() {
    await asegurarPuro();
    const p = puro();
    const md = p && p.markdownJuez ? p.markdownJuez(S.detalle) : JSON.stringify(S.detalle, null, 2);
    descargar(`${/*tr*/"llamada"}-${S.detalle.id}.md`, md, "text/markdown");
  }

  function exportarJson() {
    if (!S.detalle) return;
    descargar(`${/*tr*/"llamada"}-${S.detalle.id}.json`, JSON.stringify(S.detalle, null, 2), "application/json");
  }

  // --- cargar -------------------------------------------------------------------------------------

  async function abrir(id) {
    S.sel = id;
    if (!S.nodos) return;
    pintarLista();
    try {
      S.detalle = await api(`/api/llamadas/${encodeURIComponent(id)}`);
      S.error = "";
    } catch (e) {
      S.detalle = null;
      S.error = (e && e.status === 404) ? "Esa llamada ya no existe." : "No pude leer la llamada.";
    }
    pintar();
  }

  async function cargar() {
    if (S.cargando) return;
    S.cargando = true;
    try {
      const d = await api("/api/llamadas");
      S.lista = d.llamadas || [];
      S.mejoras = d.mejoras || [];
      if (!S.sel && S.lista[0]) S.sel = S.lista[0].id;
      S.error = "";
    } catch (e) {
      S.error = (e && e.status === 401) ? "" : "No pude leer las llamadas.";
    } finally { S.cargando = false; }
    pintar();
    if (S.sel) await abrir(S.sel);
  }

  function pintar() {
    if (!nodo) return;
    const primera = S.cargando && !S.leidas;
    if (!S.cargando && !S.error) S.leidas = true;
    S.nodos.estado.className = primera ? "loading" : "llv-estado";
    S.nodos.estado.textContent = S.cargando ? "Cargando…" : S.error;
    S.nodos.estado.hidden = !S.cargando && !S.error;
    S.nodos.recargar.disabled = S.cargando;
    pintarMejoras();
    pintarLista();
    pintarDetalle();
  }

  function montar(donde) {
    if (!donde) return;
    S.nodos = {
      estado: h("div", { class: "llv-estado", role: "status" }),
      recargar: h("button", { class: "btn sm", type: "button", onclick: () => cargar() }, "Recargar"),
      mejoras: h("div", { class: "llv-mejoras-lista" }),
      lista: h("div", { class: "llv-lista" }),
      detalle: h("div", { class: "llv-detalle" }),
    };
    nodo = h("section", { class: "llv", "aria-label": "Afinar las llamadas" },
      h("header", { class: "llv-cab" },
        h("div", {}, h("h2", { class: "llv-tit" }, "Afinar las llamadas"), h("p", { class: "llv-sub" }, "Qué dijiste y qué se decidió en cada turno. Marca los buenos y los malos y exporta para afinar.")),
        h("span", { class: "spacer" }),
        (window.SBLLAMADAS_ENLACES || []).map((x) => h("a", { class: "btn sm", href: x.href }, x.texto)),
        S.nodos.recargar,
        h("a", { class: "btn sm pri", href: "/api/llamadas/exportar.jsonl", download: "", title: "Solo los turnos que has marcado Bien o Mal, de todas las llamadas" }, "Exportar valorados")),
      S.nodos.estado,
      h("h3", { class: "llv-sec" }, "Mejoras anotadas"),
      S.nodos.mejoras,
      h("div", { class: "llv-cuerpo" }, S.nodos.lista, S.nodos.detalle));
    donde.replaceWith(nodo);
    asegurarPuro().catch(() => null);
    cargar();
  }

  BandejaExt.vista("llamadas-afinar", {
    montar,
    refrescar() { if (S.sel) cargar(); },
  });
})();
