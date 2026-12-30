"use strict";
// Tarjeta de pregunta con botones: lo que Claude Code del PC enseña con AskUserQuestion,
// aquí para la herramienta `mcp__bandeja__preguntar` del núcleo. La usan el chat (en el hilo, en
// lugar de la fila de herramienta) y la Bandeja (las que siguen sin contestar).
// Todo se pinta con textContent (las preguntas las escribe Claude) y sin nada inline por la CSP.
// El nodo es de quien lo pide; aquí solo se guarda el borrador de cada pregunta, para que un
// repintado de la bandeja o del hilo no borre lo que el usuario ya marcó.
// En las preguntas de gusto cada opción trae una imagen (`imagen`, el id del almacén de
// visuales, que llega con el resultado de la herramienta): miniatura encima del texto, que se
// abre a pantalla completa (visuales.js) sin marcar la opción.
// Cada pregunta trae su contexto para decidir entre el título y las opciones, en filas fijas
// (ES TUYA, DESBLOQUEA, SI NO CONTESTAS) y, si ayuda, un adjunto (imagen o HTML). Las tareas que
// cuelgan de la decisión y los días que llevan paradas los pone el servidor (`colgadas`, `dias`),
// no el modelo. Una pregunta antigua sin esos campos se pinta como siempre.
(function () {
  const { h, controlAdjuntos, dictado } = window.SBN;
  const enl = (t) => (window.SBL && typeof t === "string" ? window.SBL.nodos(t) : t); // URLs, tareas y PRs clicables (enlaces.js)

  // «Azul (Recomendada)»: la marca va al final del label; se enseña como etiqueta, no en el texto.
  const REC = /\s*\((?:recomendada|recommended)\)\s*$/i;
  const esRec = (label) => REC.test(String(label));
  const nbsp = (t) => String(t).replace(/(\d) ?€/g, "$1\u00a0€"); // «17 €» no se parte entre líneas
  const limpia = (label) => String(label).replace(REC, "").trim() || String(label);

  const BORRADORES = new Map(); // id de la pregunta → [{ sel: [índices u "otra"], otra, nota }]
  const ADJUNTOS = new Map(); // id de la pregunta → [las imágenes de «Otra…» de cada una], también entre repintados
  const PASOS = new Map(); // id de la pregunta → paso en el que se quedó el carrusel (un repintado de la lista no lo devuelve al 1/3)
  let contador = 0;

  const ESTADOS = { pendiente: "Pregunta para ti", respondida: "Respondida", caducada: "Sin responder" };
  const ID = /^[0-9a-f]{32}$/;

  // La miniatura de una opción: un botón dentro del label (tocarlo no marca la opción).
  function miniatura(o, texto) {
    const marco = h("button", { class: "pq-img", type: "button", "data-estado": "preparando", disabled: true, "aria-label": `Ver en grande: ${texto}` },
      h("span", { class: "pq-img-espera" }, "Preparando la imagen…"));
    const m = { el: marco, id: null, sello: null };
    // De dónde sale la imagen, en una esquina de la miniatura (llega con su id).
    m.origen = (d) => {
      if (m.sello || !d || !window.SBV || !window.SBV.sello) return;
      m.sello = window.SBV.sello(d);
      if (m.sello) { m.sello.classList.add("pq-sello"); marco.append(m.sello); }
    };
    marco.addEventListener("click", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      if (m.id && window.SBV) window.SBV.abrir({ id: m.id, clase: "imagen", titulo: texto });
    });
    m.poner = (id) => {
      if (!ID.test(String(id || "")) || m.id === id) return;
      m.id = id;
      const img = h("img", { src: `/api/visuales/${id}`, alt: texto, loading: "lazy", decoding: "async" });
      img.addEventListener("error", () => { marco.dataset.estado = "fallo"; marco.disabled = true; marco.replaceChildren(h("span", { class: "pq-img-espera" }, "No se pudo cargar la imagen.")); });
      marco.dataset.estado = /*id*/"lista";
      marco.disabled = false;
      marco.replaceChildren(img);
      if (m.sello) marco.append(m.sello);
    };
    m.fallo = () => {
      if (m.id) return;
      marco.dataset.estado = "fallo";
      marco.replaceChildren(h("span", { class: "pq-img-espera" }, "Sin imagen."));
    };
    m.origen(o);
    if (o.imagen) m.poner(o.imagen);
    return m;
  }

  const TIPOS = { legal: "Legal", irreversible: "Irreversible", estrategia: "Estrategia", gusto: "Gusto", pc: "Acción en tu PC" };
  const FILAS_MAX = 6; // bloques de tareas visibles; el resto, «+N»

  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  const paradas = (dias) => (dias > 0 ? `paradas desde hace ${plural(dias, "día", "días")}` : "paradas desde hoy");

  // El adjunto de la pregunta: una imagen sale como miniatura; un HTML, como un marco 16:10
  // que lo abre aislado en el visor. Se pinta dos veces con el mismo estado: pequeño junto al
  // contador (móvil) y grande en la columna derecha (PC, desde 960 px); el CSS enseña uno.
  // Su id llega con el resultado de `preguntar`, como el de las opciones.
  function marcoHtml(clase) {
    const marco = h("button", { class: `pq-adj pq-adj-html ${clase}`, type: "button", disabled: true, "aria-label": "Ver el adjunto de la pregunta" },
      h("span", { class: "pq-adj-t" }, "Preparando el adjunto…"));
    const m = { el: marco, id: null };
    marco.addEventListener("click", () => { if (m.id && window.SBV) window.SBV.abrir({ id: m.id, clase: "html", titulo: "Adjunto de la pregunta" }); });
    m.poner = (id) => {
      if (!ID.test(String(id || "")) || m.id === id) return;
      m.id = id; marco.disabled = false; marco.replaceChildren(h("span", { class: "pq-adj-t" }, "Ver el adjunto"));
    };
    m.fallo = () => { if (!m.id) { marco.disabled = true; marco.replaceChildren(h("span", { class: "pq-adj-t" }, "Sin adjunto")); } };
    return m;
  }

  function unAdjunto(v, clase) {
    if (v.clase === "imagen") {
      const m = miniatura({ imagen: v.id, origen: v.origen }, "Adjunto de la pregunta");
      m.el.classList.add("pq-adj", clase);
      return m;
    }
    const m = marcoHtml(clase);
    if (v.id) m.poner(v.id);
    return m;
  }

  function adjunto(v) {
    const mini = unAdjunto(v, "pq-adj-mini");
    const grande = unAdjunto(v, "pq-adj-grande");
    return {
      mini: mini.el, grande: grande.el,
      poner: (id) => { mini.poner(id); grande.poner(id); },
      fallo: () => { mini.fallo(); grande.fallo(); },
    };
  }

  // Las tres filas de contexto (<dl>: etiqueta y valor) y el adjunto grande, que va a la derecha en
  // PC. Sin ninguno de los campos, no hay nada.
  function contexto(q, extra) {
    const pq = q.por_que;
    if (!pq && !q.desbloquea && !q.si_no) return { el: null, adjunto: null };
    const fila = (cls, etiqueta, ...valor) => h("div", { class: `pq-fila ${cls}` }, h("dt", {}, etiqueta), h("dd", {}, ...valor));
    const adj = q.visual && typeof q.visual === "object" ? adjunto(q.visual) : null;
    const colgadas = (extra && extra.colgadas) || [];
    const total = Math.max(Number((extra && extra.total) || 0), colgadas.length); // el recorte de la lista no es la cuenta
    const suelo = colgadas.length ? h("div", { class: "pq-suelo" },
      h("ul", { class: "pq-bloques" },
        ...colgadas.slice(0, FILAS_MAX).map((t) => h("li", {}, h("button", { class: "pq-bloque", type: "button", "data-open": t.id, title: t.title || t.id, "aria-label": `${t.id}, abre la tarea` }, t.id))),
        total > FILAS_MAX ? h("li", { class: "pq-mas" }, `+${total - FILAS_MAX}`) : null),
      h("p", { class: "pq-cuenta" }, `${plural(total, "tarea", "tareas")} · ${paradas(Number((extra && extra.dias) || 0))}`)) : null;
    const cuelga = suelo || adj ? h("div", { class: "pq-cuelga" }, suelo, adj ? adj.mini : null) : null;
    const el = h("dl", { class: "pq-ctx" },
      pq ? fila("pq-tuya", "ES TUYA", h("span", { class: "pq-txt" }, enl(pq.texto)), h("span", { class: `pq-sello t-${pq.tipo}` }, TIPOS[pq.tipo] || pq.tipo)) : null,
      q.desbloquea || cuelga ? fila("pq-desb", "Desbloquea", q.desbloquea ? h("span", { class: "pq-txt" }, enl(q.desbloquea)) : null, cuelga) : null,
      q.si_no ? fila("pq-sino", "SI NO CONTESTAS", h("span", { class: "pq-txt" }, enl(q.si_no))) : null);
    return { el, adjunto: adj };
  }

  // «Que decida el equipo» junto a «Otra…». En una pregunta de conversación no hay
  // tarea que marcar con `delegated`: la respuesta es esta etiqueta en `elegidas` (así la tarjeta la vuelve a
  // marcar al recargar) y el modelo recibe lo mismo que la tarea (`DELEGADA`, bandeja.py): decide con tu criterio.
  const TU_DECIDES = "Que decida el equipo";
  const TU_DECIDES_PARA_CLAUDE = "Decide tú con tu criterio y apúntalo.";

  // El mensaje que recibe el modelo: legible, una línea por pregunta.
  function textoRespuestas(datos) {
    const lineas = datos.map((d) => {
      const partes = d.elegidas.map((e) => (e === TU_DECIDES ? `${TU_DECIDES}: ${TU_DECIDES_PARA_CLAUDE}` : e));
      if (d.otra) partes.push(`Otra: ${d.otra}`);
      return `- ${d.header}: ${partes.join(", ")}${d.nota ? ` — ${d.nota}` : ""}`;
    });
    return `Respuestas del usuario:\n${lineas.join("\n")}`;
  }

  // Las opciones con imagen van en un carrusel (de izquierda a derecha, una a la vista) y debajo,
  // las opciones A, B, C… con su botón. Tocar una opción la marca y lleva el carrusel a su imagen; deslizar
  // el carrusel solo cambia lo que se ve (marcar es siempre explícito: «Elegir la B» o la opción de abajo).
  // `ops` es la lista de opciones: la fila de la imagen que se ve queda resaltada.
  function carruselOpciones(q, opciones, ops) {
    const letra = window.SBC.letra;
    const nombre = h("b", { class: "pq-carr-nombre" });
    const rec = window.SBPIEZAS.estrella();
    const elegir = h("button", { class: "btn sm pq-elegir", type: "button", "aria-pressed": "false" });
    const pie = h("div", { class: "pq-carr-pie" }, h("span", { class: "pq-carr-cual" }, nombre, rec), elegir);
    const c = window.SBC.carrusel({
      nombre: `Imágenes de las opciones: ${q.header}`,
      diapositivas: opciones.map((o) => h("div", { class: "pq-diapo" }, o.mini ? o.mini.el : null)),
      pie,
      alCambiar: () => sincronizar(),
    });
    function sincronizar() {
      const k = c.actual(), o = opciones[k];
      if (!o) return;
      nombre.textContent = `${letra(k)} · ${o.texto}`;
      rec.hidden = !o.rec;
      const marcada = o.input.checked;
      elegir.setAttribute("aria-pressed", String(marcada));
      elegir.textContent = marcada ? `✓ Elegida: la ${letra(k)}` : `Elegir la ${letra(k)}`;
      elegir.classList.toggle("elegida", marcada);
      opciones.forEach((x, j) => { x.label.classList.toggle("actual", j === k); });
      [...c.el.querySelectorAll(".carr-letra")].forEach((l, j) => { l.classList.toggle("elegida", !!opciones[j] && opciones[j].input.checked); });
    }
    // Tras restaurar un borrador o cerrar con la respuesta, el carrusel enseña la primera opción marcada.
    const aLaMarcada = () => { const k = opciones.findIndex((o) => o.input.checked); if (k >= 0) c.ir(k, false); sincronizar(); };
    elegir.addEventListener("click", () => { opciones[c.actual()].input.click(); });
    // Marcar una opción de la lista (también con el teclado) lleva el carrusel a su imagen.
    ops.addEventListener("change", (ev) => {
      const k = opciones.findIndex((o) => o.input === ev.target);
      if (k >= 0 && k !== c.actual()) c.ir(k, true);
      sincronizar();
    });
    sincronizar();
    return { el: c.el, elegir, sincronizar, aLaMarcada, ir: c.ir };
  }

  // --- la pregunta como post del Feed (en el hilo del chat) ---------------------------------------------------------
  // El mismo post que en el Feed (DESIGN.md §5): quién, título, por qué, «Ver más», respuestas y «Comentar», con el
  // logo del proyecto. Colores, logo y nombre del tipo salen de cartas-puro.js; sin el Feed instalado, neutros.
  const TITULO_LARGO = 48;
  const PURO = () => window.SBC_PURO || null;
  const esPermiso = (q) => !!q.permiso;
  // Sí / No (y los permisos): botones en fila, sin letra, como en el Feed.
  function enPildoras(q) {
    if (q.multiSelect || (q.options || []).some((o) => "imagen" in o)) return false;
    return esPermiso(q) || q.bloqueoPc === true || q.informativo === true || !!(PURO() && PURO().esSiNo(q.options || []));
  }
  function tipoPost(preguntas) {
    const P = PURO();
    return P ? P.TIPOS[P.tipoDe("chat", { questions: preguntas })].nombre : "Pregunta";
  }
  function iconoMic() {
    const NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: "16", height: "16", fill: "none", stroke: "currentColor", "stroke-width": "1.6", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) s.setAttribute(k, v);
    p.setAttribute("d", /*id*/"M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21");
    s.append(p);
    return s;
  }
  // Quién: el logo del proyecto (o su inicial), su nombre y una línea.
  function quienPost(post, meta) {
    const ruta = window.BandejaExt && BandejaExt.logoScope(post.scope);
    const inicial = (String(post.nombre || "").match(/[\p{L}\p{N}]/u) || ["·"])[0];
    const logo = h("span", { class: `pq-post-av${ruta ? "" : " inicial"}`, "aria-hidden": "true" }, ruta ? h("img", { src: ruta, alt: "" }) : inicial);
    if (ruta) logo.firstElementChild.addEventListener("error", () => { logo.classList.add("inicial"); logo.replaceChildren(inicial); });
    return [logo, h("span", { class: "pq-post-quien" }, h("b", {}, post.nombre), h("small", {}, meta))];
  }
  function cabeceraPost(post, preguntas, insignia) {
    const q0 = preguntas[0] || {};
    const sello = preguntas.length === 1 && q0.por_que && TIPOS[q0.por_que.tipo]; // con varias, cada una lleva el suyo
    const meta = [post.hace, ...(preguntas.length === 1 ? [q0.header] : []), sello].filter((t, k, l) => t && l.indexOf(t) === k).join(" · ");
    return h("header", { class: "pq-post-cab" }, ...quienPost(post, meta),
      h("span", { class: "pq-post-der" }, q0.bloqueoPc === true && window.SBPASOS
        ? h("span", { class: "pq-post-tipo pc" }, window.SBPASOS.iconoPc(13), tipoPost(preguntas))
        : h("span", { class: "pq-post-tipo" }, tipoPost(preguntas)), insignia));
  }
  function estiloPost(post) {
    const P = PURO();
    if (!P) return "";
    const k = P.colorProyecto(post.scope, window.BandejaExt && BandejaExt.colorScope(post.scope));
    return `--a:${k.a};--b:${k.b};--c:${k.c};--on-b:${P.tintaSobre(k.b)}`;
  }
  // El texto (por qué) a la vista; lo demás (qué desbloquea, qué pasa si no contestas, el efecto de cada botón), tras «Ver más».
  function cuerpoPost(q, extra, pc, i) {
    const por = q.por_que && q.por_que.texto;
    const colgadas = (extra && extra.colgadas) || [], total = Math.max(Number((extra && extra.total) || 0), colgadas.length);
    const fila = (k, ...v) => [{ k, v }];
    const filas = [
      ...(pc && por ? fila("Por qué", enl(por)) : []),
      ...(q.desbloquea ? fila("Desbloquea", enl(q.desbloquea)) : []),
      ...(colgadas.length ? fila("Esperan tu respuesta", h("span", { class: "pq-post-tareas" }, ...colgadas.slice(0, FILAS_MAX).map((t) => h("button", { class: "tlink", type: "button", "data-open": t.id, title: t.title || t.id, "aria-label": `${t.id}, abre la tarea` }, t.id)), total > FILAS_MAX ? `+${total - FILAS_MAX}` : null),
        h("span", { class: "pq-cuenta" }, `${plural(total, "tarea", "tareas")} · ${paradas(Number((extra && extra.dias) || 0))}`)) : []),
      ...(q.si_no ? fila("Si no contestas", enl(q.si_no)) : []),
      ...(enPildoras(q) ? (q.options || []).filter((o) => o.description).flatMap((o) => fila(limpia(o.label), o.description)) : []),
    ];
    // como en el Feed (piezas.js): «Ver más» al final del texto y, hasta que se toca, nada más; sin texto a la vista, en su línea
    const PZ = window.SBPIEZAS, texto = por && !pc ? h("p", { class: "pq-post-texto" }, enl(por)) : null;
    const lamina = PZ.lamina([PZ.tabla(filas)], { fija: true });
    if (!lamina) return [texto];
    lamina.hidden = true;
    const mas = PZ.verMas((abierta) => { lamina.hidden = !abierta; }, `detalle-${i}`);
    return [texto ? PZ.texto(texto, mas) : mas, lamina];
  }

  function bloque(q, i, uid, extra, conAdjuntos, post, varias, adj) {
    const multi = !!q.multiSelect;
    const nombre = `pq-${uid}-${i}`;
    const tipo = multi ? "checkbox" : "radio";
    const conImagen = (q.options || []).some((o) => "imagen" in o);
    const pildoras = !!post && enPildoras(q);
    const opciones = (q.options || []).map((o, k) => {
      const rec = esRec(o.label);
      const input = h("input", { type: tipo, name: nombre, value: String(k) });
      const mini = "imagen" in o ? miniatura(o, limpia(o.label)) : null;
      const label = h("label", { class: `dc-op pq-op${rec ? " rec" : ""}` }, input,
        (post && !pildoras) || (conImagen && window.SBC) ? h("b", { class: "pq-letra", "aria-hidden": "true" }, String.fromCharCode(65 + k)) : null,
        h("span", { class: "dc-txt" }, window.SBC ? null : mini ? mini.el : null, h("b", { class: "pq-lbl" }, limpia(o.label)),
          o.description && !pildoras ? h("small", { class: "pq-desc" }, o.description) : null),
        rec ? window.SBPIEZAS.estrella() : null);
      return { input, label, texto: limpia(o.label), mini, rec };
    });
    // Un aviso informativo: «Entendido» ya viene marcada, y «Otra…» es «Comentar…».
    if (q.informativo && opciones[0]) opciones[0].input.checked = true;
    const otraIn = h("input", { type: tipo, name: nombre, value: "otra" });
    const otraLabel = h("label", { class: "dc-op pq-op" }, otraIn, h("span", { class: "dc-txt" }, h("b", { class: "pq-lbl" }, q.informativo ? "Comentar…" : "Otra…")));
    const tuIn = h("input", { type: tipo, name: nombre, value: "tu" });
    const tuLabel = h("label", { class: "dc-op pq-op pq-tu" }, tuIn, h("span", { class: "dc-txt" }, h("b", { class: "pq-lbl" }, TU_DECIDES)));
    otraLabel.classList.add("pq-otra-op");
    const otra = h("textarea", { class: "dc-otra pq-otra", "data-borrador": "", rows: "2", placeholder: "Escribe tu respuesta", "aria-label": `Otra respuesta: ${q.header}`, hidden: true });
    const nota = h("input", { class: "pq-nota", "data-borrador": "", type: "text", placeholder: "Nota opcional", "aria-label": `Nota para ${q.header}`, autocomplete: "off" });
    // Las imágenes de «Otra…», con el mismo control que el chat (galería o cámara en el móvil).
    let chipsAdj = null, cajaAdj = null, ctl = null;
    if (conAdjuntos && controlAdjuntos) {
      chipsAdj = h("div", { class: "c-adj pq-adj-chips" });
      ctl = controlAdjuntos({ adj, pintar: () => { chipsAdj.replaceChildren(...ctl.chips()); chipsAdj.hidden = !adj.length; verOtra(); }, soloImagenes: true });
      cajaAdj = h("div", { class: "pq-adjuntos", hidden: true },
        h("button", { class: "btn sm pq-adjuntar", type: "button", "aria-label": `Adjuntar imágenes a la respuesta: ${q.header}`, onclick: ctl.abrir }, /*tr*/"＋ Imagen"),
        ctl.entrada, chipsAdj);
      otra.addEventListener("paste", (ev) => {
        const fs = [...((ev.clipboardData && ev.clipboardData.files) || [])];
        if (fs.length) { ev.preventDefault(); ctl.anadir(fs); }
      });
    }
    const verOtra = () => { otra.hidden = !otraIn.checked; if (cajaAdj) cajaAdj.hidden = !otraIn.checked && !adj.length; };
    if (ctl && adj.length) { chipsAdj.replaceChildren(...ctl.chips()); verOtra(); }
    const ctx = post ? { el: null, adjunto: q.visual && typeof q.visual === "object" ? adjunto(q.visual) : null } : contexto(q, i === 0 ? extra : null); // las tareas que cuelgan son de la decisión: una vez
    // Una «Acción en tu PC»: el título es la acción y los pasos van debajo, con sus comandos para copiar (pasos.js).
    const pc = window.SBPASOS ? window.SBPASOS.partir(q) : null;
    // «Que decida el equipo» solo en la pregunta con contexto para decidir; la antigua se pinta como hoy. Lo que se hace a mano en el PC no lo decide nadie.
    const ops = h("div", { class: `pq-ops${conImagen ? " con-carr" : ""}` }, ...opciones.map((o) => o.label), ...(post ? [] : [otraLabel]), ...(ctx.el && !pc ? [tuLabel] : []));
    const carr = conImagen && window.SBC ? carruselOpciones(q, opciones, ops) : null;
    const enunciado = [h("p", { class: "pq-t" }, nbsp(pc ? pc.accion : q.question)), window.SBPASOS ? window.SBPASOS.dom(pc ? pc.pasos : q.pasos || []) : null];
    const cab = h("div", { class: "pq-cab" }, h("span", { class: "pill pq-h" }, q.header), multi ? h("span", { class: "pq-multi" }, /*tr*/"varias opciones") : null, q.informativo ? h("span", { class: "pq-multi" }, /*tr*/"informativo") : null);
    // Con contexto, lo de decidir (adjunto, opciones, notas) va aparte: en PC es la columna derecha.
    const der = ctx.el ? h("div", { class: "pq-der" }, ctx.adjunto ? ctx.adjunto.grande : null, carr ? carr.el : null, ops, otra, cajaAdj, nota) : null;
    if (post) {
      ops.classList.toggle("pildoras", pildoras);
      enunciado[0].classList.toggle("largo", enunciado[0].textContent.length > TITULO_LARGO);
      otraLabel.querySelector(".pq-lbl").replaceChildren(iconoMic(), "Comentar");
      const suyo = varias && q.por_que && TIPOS[q.por_que.tipo];
      if (suyo && suyo !== q.header) cab.append(h("span", { class: "pq-multi" }, suyo));
      if (!varias) cab.firstElementChild.remove(); // con una sola pregunta, su tema ya va en la cabecera del post
    }
    const el = post
      ? h("div", { class: "pq-q", role: "group", "aria-label": pc ? pc.accion : q.question }, cab.childElementCount ? cab : null, ...enunciado, ...cuerpoPost(q, i === 0 ? extra : null, pc, i),
        ctx.adjunto ? ctx.adjunto.grande : null, carr ? carr.el : null, ops, nota, esPermiso(q) || q.informativo === true || pc ? null : tuLabel, h("div", { class: "pq-post-pie" }, otraLabel), otra, cajaAdj)
      : ctx.el
      ? h("div", { class: "pq-q con-ctx", role: "group", "aria-label": pc ? pc.accion : q.question }, cab, ...enunciado, ctx.el, der)
      : h("div", { class: "pq-q", role: "group", "aria-label": pc ? pc.accion : q.question }, cab, ...enunciado, carr ? carr.el : null, ops, otra, cajaAdj, nota);
    return {
      q, el, der, opciones, otraIn, tuIn, otra, nota, verOtra, adj, ctl, cajaAdj,
      // Los ids de las imágenes, que llegan con el resultado de `preguntar`.
      imagenes: (q2) => {
        (q2 && q2.options || []).forEach((o, k) => { if (opciones[k] && opciones[k].mini && o.imagen) { opciones[k].mini.origen(o); opciones[k].mini.poner(o.imagen); } });
        if (ctx.adjunto && q2 && q2.visual && q2.visual.id) { if (ctx.adjunto.origen) ctx.adjunto.origen(q2.visual); ctx.adjunto.poner(q2.visual.id); }
      },
      sinImagenes: () => { opciones.forEach((o) => { if (o.mini) o.mini.fallo(); }); if (ctx.adjunto) ctx.adjunto.fallo(); },
      inputs: () => [...opciones.map((o) => o.input), otraIn, tuIn, otra, nota, ...(ctl ? [ctl.entrada] : []), ...(carr ? [carr.elegir] : [])],
      // Lo marcado se ha cambiado por código (borrador, respuesta del servidor): el carrusel lo refleja.
      sincronizar: () => { if (carr) carr.aLaMarcada(); },
      // Lo que ha marcado el usuario en esta pregunta (con los textos de las opciones, sin la marca).
      leer: () => ({
        header: q.header,
        elegidas: opciones.filter((o) => o.input.checked).map((o) => o.texto).concat(tuIn.checked ? [TU_DECIDES] : []),
        otra: otraIn.checked ? otra.value.trim() : "",
        nota: nota.value.trim(),
        usaOtra: otraIn.checked,
        delegada: tuIn.checked,
        adjuntos: otraIn.checked ? adj.filter((a) => a.id).map((a) => a.id) : [],
      }),
      borrador: () => ({ sel: [...opciones.keys()].filter((k) => opciones[k].input.checked).concat(otraIn.checked ? ["otra"] : [], tuIn.checked ? ["tu"] : []), otra: otra.value, nota: nota.value }),
      poner: (b) => {
        if (!b) return;
        for (const k of b.sel || []) { if (k === "otra") otraIn.checked = true; else if (k === "tu") tuIn.checked = true; else if (opciones[k]) opciones[k].input.checked = true; }
        otra.value = b.otra || ""; nota.value = b.nota || ""; verOtra();
        if (carr) carr.aLaMarcada();
      },
    };
  }

  // opts: { id, preguntas, enviar(texto, respuestas) → promesa, colgadas?, total?, dias?, objetivos? }. Devuelve { el, marcar, caducar, estado }.
  // `hoja`: la tarjeta dentro de la hoja móvil a pantalla completa. Cada pregunta es una
  // diapositiva (deslizar en horizontal) y «Enviar» solo sale en la última; antes, «Siguiente».
  // `hoja.alSlide(i, n)` avisa de en cuál está.
  // Fuera de la hoja, varias preguntas seguidas de una misma consulta (2 a 4) van igual: un
  // carrusel de pasos, una pregunta a la vista, un contador «1/3» con sus puntos y una sola respuesta («Siguiente»
  // hasta la última; «Enviar» envía todas juntas). Con una sola pregunta, la tarjeta es la de siempre.
  // `post`: { scope, nombre, hace } la pinta como un post del Feed (el hilo del chat).
  function tarjeta({ id, sesion, preguntas, enviar, colgadas, total, dias, objetivos, hoja, conAdjuntos, post }) {
    const uid = ++contador;
    // La foto de los objetivos, como en el Feed: una vez, encima de las preguntas (`objetivos` la calcula el servidor)
    const fotoDe = (o) => (o && !hoja && PURO() ? window.SBPIEZAS.metas({ titulo: /*tr*/"Así están los objetivos", ...o }, { fecha: PURO().fechaCorta, color: (s) => PURO().colorProyecto(s).a, notas: notasDe() }) : null);
    // Lo que se comente de cada objetivo va con la respuesta; con una sola pregunta también puede ir solo.
    const claveNotas = id ? ((preguntas || []).length > 1 ? `chat:${id}` : id) : null;
    let soloNotas = false;
    const notasDe = () => (claveNotas ? {
      clave: claveNotas, dictado: dictado ? (ta) => dictado(ta, sesion) : null, sola: (preguntas || []).length > 1 ? "Van con tu respuesta." : "O elige una respuesta: van con ella.",
      enviar: (preguntas || []).length > 1 ? null : () => { soloNotas = true; boton.click(); soloNotas = false; },
    } : null);
    let foto = fotoDe(objetivos);
    const adjs = (id && ADJUNTOS.get(id)) || [];
    if (id) ADJUNTOS.set(id, adjs);
    const bloques = (preguntas || []).map((q, i) => bloque(q, i, uid, { colgadas, total, dias }, conAdjuntos, post, preguntas.length > 1, (adjs[i] ||= [])));
    const pasos = !hoja && bloques.length > 1;
    const deslizable = !!hoja || pasos;
    const insignia = h("span", { class: "pq-estado" }, ESTADOS.pendiente);
    const aviso = h("p", { class: "dc-estado pq-aviso", role: "status" });
    const nota = h("p", { class: "pq-texto", hidden: true });
    const boton = h("button", { class: "btn pri", type: "button" }, "Enviar");
    const acts = h("div", { class: "dc-acts pq-acts" }, boton);
    // Con contexto, «Enviar» (y su aviso) van dentro de la columna derecha de la última pregunta:
    // el separador de 1 px llega hasta el botón. En la hoja móvil, «Enviar» es el pie de la hoja y va debajo de las diapositivas.
    const ultimaDer = deslizable ? null : bloques.map((b) => b.der).filter(Boolean).pop();
    const pie = [nota, acts, aviso];
    const slides = h("div", { class: "pq-slides" }, ...bloques.map((b) => b.el));
    // El indicador de los pasos (solo fuera de la hoja, que ya tiene el suyo en la cabecera): «1/3» y un punto por pregunta.
    const cuenta = pasos ? h("span", { class: "pq-cuenta-pasos", "aria-live": "polite" }) : null;
    const puntos = pasos ? bloques.map((b, k) => h("button", { class: "pq-punto", type: "button", "aria-label": `Ir a la pregunta ${k + 1}: ${b.q.header}`, onclick: () => irA(k, true) })) : [];
    const indicador = pasos ? h("div", { class: "pq-pasos", role: "group", "aria-label": "Preguntas" }, cuenta, h("span", { class: "pq-puntos" }, ...puntos)) : null;
    const anterior = pasos ? h("button", { class: "btn", type: "button", hidden: true, onclick: () => { aviso.textContent = ""; irA(idx - 1, true); } }, /*tr*/"‹ Anterior") : null;
    if (anterior) acts.prepend(anterior);
    const el = h("section", { class: `pq${bloques.some((b) => b.el.classList.contains("con-ctx")) ? " con-ctx" : ""}${hoja ? " pq-modo-hoja" : ""}${pasos ? " pq-modo-pasos" : ""}${post ? " pq-post" : ""}`, style: post ? estiloPost(post) : null, "data-estado": "pendiente", "aria-label": "Pregunta con opciones" },
      post ? cabeceraPost(post, preguntas || [], insignia) : h("div", { class: "pq-barra" }, h("b", {}, "Claude te pregunta"), h("span", { class: "spacer" }), insignia),
      ...(foto ? [foto] : []), ...(indicador ? [indicador] : []), slides, ...(ultimaDer ? [] : pie));
    if (ultimaDer) ultimaDer.append(...pie);
    let estado = "pendiente";
    const quieto = () => !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
    let idx = pasos && id && PASOS.has(id) ? Math.min(PASOS.get(id), bloques.length - 1) : 0;
    const siguiente = () => deslizable && idx < bloques.length - 1;
    const etiquetaBoton = () => { boton.textContent = siguiente() ? "Siguiente" : "Enviar"; };
    // Quien mira el paso en el que está: la cabecera de la hoja, o el indicador de la tarjeta.
    function alPaso() {
      if (hoja && hoja.alSlide) hoja.alSlide(idx, bloques.length);
      if (!pasos) return;
      cuenta.textContent = `${idx + 1}/${bloques.length}`;
      puntos.forEach((p, k) => { p.setAttribute("aria-current", k === idx ? "step" : "false"); });
      anterior.hidden = idx === 0 || estado !== "pendiente";
      bloques.forEach((b, k) => { b.el.inert = k !== idx; }); // lo que no se ve, ni se enfoca ni se lee
      if (id && estado === "pendiente") PASOS.set(id, idx);
    }
    let tocado = 0; // la última vez que la persona usó la pista (dedo, rueda, teclado)
    let guiadoHasta = Date.now() + 400; // al montarse, la primera colocación de la pista tampoco cuenta como que la persona deslizó
    // mientras la animación de «Siguiente» corre, sus eventos de scroll no devuelven el paso al anterior
    function irA(i, suave) {
      idx = Math.max(0, Math.min(bloques.length - 1, i));
      guiadoHasta = Date.now() + (suave && !quieto() ? 700 : 120);
      slides.scrollTo({ left: idx * slides.clientWidth, behavior: suave && !quieto() ? "smooth" : "auto" });
      etiquetaBoton();
      alPaso();
    }
    if (pasos && typeof ResizeObserver === "function") {
      // Al cambiar el ancho, el paso que se ve se queda en su sitio (solo el ancho: una nota que crece no lo mueve).
      let anchoVisto = 0;
      new ResizeObserver(() => { const w = slides.clientWidth; if (!w) { anchoVisto = 0; return; } if (w !== anchoVisto) { guiadoHasta = Date.now() + 250; slides.scrollLeft = idx * w; anchoVisto = w; } }).observe(slides);
    }
    if (deslizable) {
      etiquetaBoton();
      alPaso();
      let espera = 0;
      for (const ev of ["pointerdown", "touchstart", "touchmove", "wheel", "keydown"]) slides.addEventListener(ev, () => { tocado = Date.now(); }, { passive: true });
      slides.addEventListener("scroll", () => {
        cancelAnimationFrame(espera);
        espera = requestAnimationFrame(() => {
          if (Date.now() < guiadoHasta) return;
          if (pasos && Date.now() - tocado > 1500) return; // sin dedo, rueda ni teclado, el scroll es del layout (un repintado, un cambio de ancho), no de quien deslizó
          const i = Math.round(slides.scrollLeft / Math.max(1, slides.clientWidth));
          if (i !== idx && i >= 0 && i < bloques.length) { idx = i; etiquetaBoton(); alPaso(); }
        });
      }, { passive: true });
    }

    const guardar = () => { if (estado === "pendiente" && id) BORRADORES.set(id, bloques.map((b) => b.borrador())); };
    for (const b of bloques) {
      b.el.addEventListener("change", (ev) => {
        // «Que decida el equipo» no se mezcla con elegir: en una pregunta de varias opciones, marcarla desmarca el resto y al revés.
        if (b.q.multiSelect && ev.target instanceof HTMLInputElement && ev.target.checked) {
          const resto = ev.target === b.tuIn ? [...b.opciones.map((o) => o.input), b.otraIn] : [b.tuIn];
          const habia = resto.some((x) => x.checked);
          for (const x of resto) x.checked = false;
          // Solo si se ha desmarcado algo: sincronizar lleva el carrusel a la primera marcada y no debe
          // quitárselo a quien acaba de marcar otra opción.
          if (habia) b.sincronizar();
        }
        b.verOtra(); if (b.otraIn.checked && !b.otra.value) b.otra.focus(); guardar();
        if (post && /^(radio|checkbox)$/.test(ev.target.type)) acts.scrollIntoView({ block: "nearest" }); }); // «Enviar» acaba de salir: que se vea
      b.el.addEventListener("input", guardar);
    }
    const guardado = id && BORRADORES.get(id);
    if (guardado) bloques.forEach((b, i) => b.poner(guardado[i]));

    function cerrar(nuevo, dato) {
      estado = nuevo;
      el.dataset.estado = nuevo;
      insignia.textContent = ESTADOS[nuevo];
      for (const b of bloques) for (const i of b.inputs()) i.disabled = true;
      boton.hidden = true;
      if (anterior) anterior.hidden = true;
      aviso.textContent = "";
      if (dato) { nota.textContent = dato; nota.hidden = false; }
      // Con la pregunta cerrada, lo que no se eligió no hace falta: solo lo marcado y lo escrito.
      for (const b of bloques) {
        b.otra.hidden = !b.otraIn.checked || !b.otra.value;
        b.nota.hidden = !b.nota.value;
        if (b.cajaAdj) { const sinQuitar = b.cajaAdj.querySelectorAll(".c-adj-x"); sinQuitar.forEach((x) => x.remove()); b.cajaAdj.querySelector(".pq-adjuntar").hidden = true; b.cajaAdj.hidden = !b.adj.length; }
      }
    }

    // Marca la tarjeta como respondida con lo que se eligió (`respuestas`, del servidor) o, si no
    // se sabe, con el texto del mensaje que la contestó.
    function marcar(respuestas, texto) {
      if (id) { BORRADORES.delete(id); PASOS.delete(id); ADJUNTOS.delete(id); window.SBPIEZAS.olvidarNotas(claveNotas); }
      const lista = Array.isArray(respuestas) ? respuestas : [];
      bloques.forEach((b, i) => {
        const r = lista[i] && lista[i].header === b.q.header ? lista[i] : lista.find((x) => x.header === b.q.header);
        if (!r) return;
        for (const o of b.opciones) o.input.checked = (r.elegidas || []).includes(o.texto);
        b.otraIn.checked = !!r.otra;
        b.tuIn.checked = (r.elegidas || []).includes(TU_DECIDES);
        b.otra.value = r.otra || "";
        b.nota.value = r.nota || "";
        b.sincronizar();
      });
      cerrar("respondida", lista.length ? "" : texto || "");
    }

    function caducar() {
      if (estado !== "pendiente") return; // ni la ya contestada ni la que se está enviando
      if (id) PASOS.delete(id);
      cerrar("caducada", "Quedó sin responder: escribiste otra cosa antes.");
    }

    const b_esperando = () => bloques.some((b) => b.ctl && b.ctl.esperando());
    boton.addEventListener("click", async () => {
      if (siguiente()) { aviso.textContent = ""; irA(idx + 1, true); return; }
      const datos = bloques.map((b) => b.leer());
      if (claveNotas && window.SBPIEZAS.dictandoNotas(claveNotas)) {
        aviso.className = "dc-estado pq-aviso mal";
        aviso.textContent = "Tu dictado aún se está escribiendo. Contesta en cuanto acabe.";
        return;
      }
      const notas = claveNotas ? window.SBPIEZAS.notasDe(claveNotas) : "";
      if (notas) {
        const d = datos[0];
        if (soloNotas && !d.elegidas.length && !d.otra && !d.adjuntos.length) d.otra = notas;
        else d.nota = [d.nota, notas].filter(Boolean).join("\n");
      }
      for (const [k, d] of datos.entries()) {
        const falta = b_esperando() ? "Espera a que acaben de subirse las imágenes."
          : d.usaOtra && !d.otra && !d.adjuntos.length ? `Escribe tu respuesta en «${d.header}».`
          : !d.elegidas.length && !d.otra && !d.adjuntos.length ? `Elige una opción en «${d.header}».` : "";
        if (falta) {
          aviso.className = "dc-estado pq-aviso mal";
          aviso.textContent = falta;
          if (deslizable && k !== idx) irA(k, true); // la pregunta que falta, a la vista
          return;
        }
      }
      for (const d of datos) if (d.usaOtra && !d.otra && d.adjuntos.length) d.otra = /*tr*/"(solo imagen)";
      const respuestas = datos.map(({ header, elegidas, otra, nota: n }) => ({ header, elegidas, otra, nota: n }));
      const adjuntos = datos.flatMap((d) => d.adjuntos); // las imágenes de «Otra…» viajan con el mensaje
      estado = "enviando"; // caducar() no la toca mientras el mensaje va
      // La firma: una onda sale del centro del botón. Se quita sola al acabar (con «reducir movimiento»
      // es un destello sin desplazamiento). En una tarjeta de la Bandeja (.dcard) la onda es la de su
      // suelo (app.js): una sola, no dos.
      if (!boton.closest(".dcard")) {
        boton.classList.remove("onda"); void boton.offsetWidth; boton.classList.add("onda");
        boton.addEventListener("animationend", () => boton.classList.remove("onda"), { once: true });
      }
      boton.disabled = true;
      aviso.className = "dc-estado pq-aviso";
      aviso.textContent = "Enviando…";
      try {
        await enviar(textoRespuestas(respuestas), respuestas, adjuntos);
        marcar(respuestas);
      } catch (e) {
        estado = "pendiente";
        boton.disabled = false;
        aviso.className = "dc-estado pq-aviso mal";
        if (e && e.status === 409 && e.body && e.body.error === "respondida") {
          cerrar("respondida", "Esta pregunta ya se contestó desde otro sitio.");
          return;
        }
        aviso.textContent = (e && e.message) || "No se pudo enviar.";
      }
    });

    // Las imágenes de cada opción llegan después que la pregunta (o nunca, si el turno acabó).
    const imagenes = (lista) => bloques.forEach((b, i) => b.imagenes((lista || [])[i]));
    const sinImagenes = () => bloques.forEach((b) => b.sinImagenes());

    // Si la tarjeta se pintó antes de que llegaran los datos de la Bandeja (al recargar), la foto se añade sin rehacer lo marcado.
    const ponerObjetivos = (o) => { if (foto || estado !== "pendiente" || !(foto = fotoDe(o))) return; (indicador || slides).before(foto); };
    return { el, marcar, caducar, ponerObjetivos, imagenes, sinImagenes, estado: () => estado, slides, irA, indice: () => idx, bloques };
  }

  // ¿Alguna pregunta trae contexto para decidir? Solo esas tienen fila corta y hoja en el móvil.
  const conContexto = (preguntas) => (preguntas || []).some((q) => q && (q.por_que || q.desbloquea || q.si_no));

  // La hoja móvil. La pregunta es una fila corta en la lista y, al tocarla, esto: una hoja a
  // pantalla completa que se mide SIN scroll. Si el contenido no cabe, cede paso a paso,
  // en este orden y solo lo que haga falta (de una fila en una fila, no todas a la vez):
  // 1) el adjunto pasa a un botón «Ver imagen» en la fila de arriba; 2) «SI NO CONTESTAS» se queda en
  // 1 línea (el resto, al tocarla); 3) lo mismo «DESBLOQUEA»; 4) y la última, «ES TUYA»; 5) las descripciones
  // de las opciones, a 2 líneas; 6) «Otra…» y «Que decida el equipo» comparten fila (6b: si aun así no cabe,
  // la nota vacía se esconde, una con texto nunca).
  // Con 3 o 4 opciones, a 375×667 eso no basta: seis cesiones más:
  // 7) las descripciones de las no recomendadas, a 1 línea; 8) también la recomendada; 9) a 12) letra y espacios un
  // poco más ajustados (el título y las filas, 9; las opciones, 10; los márgenes, 11; el título a 16 px y «Otra…» más baja, 12).
  // Ninguna esconde una descripción: todas las opciones conservan al menos 1 línea.
  // Nunca se esconden el título, las etiquetas de las opciones, la marca «Recomendada» ni el botón de enviar.
  // El sello y el contador no cambian de sitio con la cesión: siempre en la línea de su etiqueta (CSS).
  // Una pregunta con imágenes en las opciones (elegir concepto) no cabe nunca: ahí la hoja scrollea.
  // opts: { id, preguntas, enviar, colgadas, total, dias, meta, alCerrar }. Devuelve { el, cerrar, tarjeta }.
  const CEDER_MAX = 12;
  const FILAS_CEDEN = { 2: "pq-sino", 3: "pq-desb", 4: "pq-tuya" }; // el nivel desde el que cada fila se pliega
  function hoja(o) {
    const raiz = document.getElementById("root");
    const inertPrevio = !!(raiz && raiz.inert);
    const previo = document.activeElement;
    const n = (o.preguntas || []).length;
    let cerrada = false;
    const cuenta = h("span", { class: "ph-n", "aria-live": "polite" });
    const ver = h("button", { class: "ph-ver", type: "button", hidden: true });
    const volver = h("button", { class: "ph-x", type: "button", "aria-label": "Volver a la lista de preguntas" }, h("span", { "aria-hidden": "true" }, "‹"), " Volver");
    const cab = h("header", { class: "ph-cab" }, volver, h("span", { class: "ph-meta" }, o.meta || ""), ver, cuenta);
    let t = null;

    // El botón de arriba abre el adjunto de la pregunta que se ve (el mismo visor de siempre).
    const adjuntoActual = () => { const b = t && t.bloques[t.indice()]; return b ? b.q.visual : null; };
    const verAdjunto = () => { const s = t && t.bloques[t.indice()].el.querySelector(".pq-adj-grande"); if (s && !s.disabled) s.click(); };
    ver.addEventListener("click", verAdjunto);
    const ponerVer = () => {
      const v = adjuntoActual();
      ver.hidden = !v || typeof v !== "object";
      if (!ver.hidden) ver.textContent = v.clase === "imagen" ? "Ver imagen" : "Ver adjunto";
    };

    const alSlide = (i, total) => {
      cuenta.textContent = total > 1 ? `${i + 1} de ${total}` : "";
      ponerVer();
    };
    t = tarjeta({
      id: o.id, preguntas: o.preguntas, colgadas: o.colgadas, total: o.total, dias: o.dias,
      hoja: { alSlide }, conAdjuntos: true,
      enviar: async (texto, respuestas, adjuntos) => {
        await o.enviar(texto, respuestas, adjuntos);
        setTimeout(() => cerrar(false), 650); // que se vea la firma de «Enviar» antes de volver a la lista
      },
    });
    const el = h("div", { class: "pq-hoja pq-b", role: "dialog", "aria-modal": "true", "aria-label": `Pregunta${n > 1 ? `s (${n})` : ""}`, "data-ceder": "0", "data-n": String(n) }, cab, h("div", { class: "ph-cuerpo" }, t.el));
    // Una fila de contexto, plegada a 1 línea, se abre al tocarla.
    const alternar = (f) => { f.classList.toggle("abierta"); if (f.hasAttribute("aria-expanded")) f.setAttribute("aria-expanded", String(f.classList.contains("abierta"))); };
    el.addEventListener("click", (ev) => {
      const f = ev.target.closest && ev.target.closest(".pq-fila");
      if (f && !ev.target.closest("button")) alternar(f);
      // Abrir la ficha de una tarea desde un bloque: la hoja se cierra antes (la ficha queda a la vista, no debajo).
      if (ev.target.closest && ev.target.closest("[data-open]")) cerrar("ficha");
    });
    el.addEventListener("keydown", (ev) => {
      const f = ev.target.classList && ev.target.classList.contains("pq-fila") ? ev.target : null;
      if (f && f.hasAttribute("tabindex") && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); alternar(f); }
    });

    const hayImagenes = () => (o.preguntas || []).some((q) => (q.options || []).some((op) => "imagen" in op));
    const cabe = () => t.bloques.every((b) => b.el.scrollHeight <= b.el.clientHeight + 1);
    let nivel = 0;
    // 6b: la nota vacía se esconde solo si, ya unida la fila «Otra…» + «Que decida el equipo», sigue sin caber.
    // Una nota con texto nunca se esconde: lo que se envía tiene que verse.
    const sinNota = (si) => { for (const b of t.bloques) b.el.classList.toggle("sin-nota", si && b.el.classList.contains("con-ctx") && !b.nota.value.trim()); };
    // Sube el nivel de cesión hasta que todas las diapositivas caben; nunca lo baja mientras se usa.
    // Con las filas plegadas (cesión 2), se abren también con el teclado.
    const filas = () => [...el.querySelectorAll(".pq-fila")];
    const poner = (nv) => {
      el.dataset.ceder = String(nv);
      for (const f of filas()) {
        const plegada = Object.entries(FILAS_CEDEN).some(([desde, cls]) => nv >= Number(desde) && f.classList.contains(cls));
        if (plegada) { f.tabIndex = 0; f.setAttribute("role", "button"); f.setAttribute("aria-expanded", String(f.classList.contains("abierta"))); }
        else { f.removeAttribute("tabindex"); f.removeAttribute("role"); f.removeAttribute("aria-expanded"); }
      }
      for (let k = 1; k <= CEDER_MAX; k++) el.classList.toggle(`c${k}`, k <= nv); // cada nivel incluye los anteriores
    };
    function ajustar(desde) {
      if (cerrada) return;
      if (hayImagenes()) { poner(CEDER_MAX); sinNota(true); return; }
      for (nivel = desde || 0; nivel <= CEDER_MAX; nivel++) {
        poner(nivel);
        sinNota(false);
        if (cabe()) break;
        if (nivel >= 6) { sinNota(true); if (cabe()) break; } // 6b; en 7-12 se vuelve a probar con la nota
      }
      if (nivel > CEDER_MAX) { poner(CEDER_MAX); sinNota(true); }
    }
    // Con «Otra…» elegida entran el cuadro de texto y «＋ Imagen»; con un aviso, el aviso: se vuelve a ajustar (solo
    // hacia ceder más) y, si aun así no cabe, «＋ Imagen» se lleva a la vista sin scrollear a mano.
    const imagenALaVista = () => {
      for (const q of el.querySelectorAll(".pq-slides > .pq-q")) {
        const a = q.querySelector(".pq-adjuntos:not([hidden]) .pq-adjuntar");
        if (!a) continue;
        const sobra = a.getBoundingClientRect().bottom + 8 - q.getBoundingClientRect().bottom;
        if (sobra > 0) q.scrollTop += sobra;
      }
    };
    let pendiente = 0;
    const reajustar = (desde) => { cancelAnimationFrame(pendiente); pendiente = requestAnimationFrame(() => { ajustar(desde); imagenALaVista(); }); };
    const alRedimensionar = () => reajustar(0);
    window.addEventListener("resize", alRedimensionar);
    el.addEventListener("change", () => reajustar(Number(el.dataset.ceder) || 0));
    // Lo que cambia la altura de las diapositivas (el aviso de «Elige una opción…», la nota, el teclado) también reajusta.
    const observador = window.ResizeObserver ? new ResizeObserver(() => reajustar(Number(el.dataset.ceder) || 0)) : null;
    if (observador) observador.observe(t.slides);

    // Deja su entrada en el historial y atrás la cierra (como el visor): el gesto de atrás del
    // iPhone no cambia la vista de debajo.
    let empujada = false;
    function cerrar(desdeAtras) {
      if (cerrada) return;
      cerrada = true;
      window.removeEventListener("resize", alRedimensionar);
      if (observador) observador.disconnect();
      window.removeEventListener("popstate", alAtras);
      document.removeEventListener("keydown", tecla, true);
      el.remove();
      if (raiz) raiz.inert = inertPrevio;
      // Si la Bandeja se repintó con la hoja abierta, la fila de antes ya no existe: la de la misma pregunta.
      // Atrás hace que tablero.js vuelva a montar la vista (y el foco se pierde): se devuelve después.
      const volver = () => {
        const f = previo && previo.isConnected ? previo : document.querySelector(`[data-pregunta="${CSS.escape(String(o.id))}"] .pq-abrir`);
        if (f && f.focus) f.focus();
      };
      if (desdeAtras === "ficha") {
        // La ficha de la tarea toma el foco. La entrada sbHoja no se deja en el historial: se
        // marca como huérfana y navPush (tablero.js) la sustituye por la de la ficha, así que un solo atrás
        // vuelve a la Bandeja. Si la ficha no llega a abrirse, se limpia la marca justo después del clic.
        if (empujada) {
          try {
            const { sbHoja, ...resto } = history.state || {};
            history.replaceState({ ...resto, sbHojaHuerfana: 1 }, "");
            setTimeout(() => {
              try {
                if (history.state && history.state.sbHojaHuerfana) { const { sbHojaHuerfana, ...r } = history.state; history.replaceState(r, ""); }
              } catch (_) { /* sin historial */ }
            }, 0);
          } catch (_) { /* sin historial */ }
        }
      }
      else if (empujada && desdeAtras !== true) {
        let hecho = false;
        const una = () => { if (!hecho) { hecho = true; setTimeout(volver, 0); } };
        window.addEventListener("popstate", una, { once: true });
        setTimeout(una, 400);
        try { history.back(); } catch (_) { una(); }
      } else { volver(); setTimeout(volver, 0); }
      if (o.alCerrar) o.alCerrar();
    }
    // Atrás con la hoja abierta: solo la cierra. Con el visor del adjunto encima, atrás cierra el visor y
    // la hoja sigue (el estado del historial vuelve a ser el de la hoja).
    function alAtras() { if (!(history.state && history.state.sbHoja)) cerrar(true); }
    function tecla(ev) {
      if (ev.key === "Escape") { if (!document.querySelector(".vis-full")) { ev.preventDefault(); cerrar(false); } return; }
      if (ev.key !== "Tab" || document.querySelector(".vis-full")) return;
      const foco = [...el.querySelectorAll("button, input, textarea, select, [tabindex]")].filter((x) => !x.disabled && !x.hidden && x.getClientRects().length && x.tabIndex >= 0);
      if (!foco.length) return;
      const [a, z] = [foco[0], foco[foco.length - 1]];
      if (ev.shiftKey && document.activeElement === a) { ev.preventDefault(); z.focus(); }
      else if (!ev.shiftKey && document.activeElement === z) { ev.preventDefault(); a.focus(); }
    }
    volver.addEventListener("click", () => cerrar(false));
    document.addEventListener("keydown", tecla, true);
    try { history.pushState({ ...(history.state || {}), sbHoja: 1 }, ""); empujada = true; } catch (_) { /* sin historial */ }
    window.addEventListener("popstate", alAtras);

    document.body.append(el);
    if (raiz) raiz.inert = true; // lo de detrás no se ve ni se enfoca
    alSlide(0, n);
    ajustar(0);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => reajustar(0));
    volver.focus({ preventScroll: true });
    return { el, cerrar: () => cerrar(false), tarjeta: t, ajustar: () => ajustar(0) };
  }

  // Un proyecto recién creado desde el chat (`crear_proyecto`): el mismo post, con el botón que lleva a él.
  function proyectoCreado(p, abrir) {
    const limite = p.limite ? /*tr*/`Proyecto creado · ${Number(p.limite).toLocaleString("es-ES")} % de la semana` : "Proyecto creado";
    return h("section", { class: "pq pq-post pq-creado", style: estiloPost({ scope: p.proyecto }), "aria-label": `Proyecto creado: ${p.nombre}` },
      h("header", { class: "pq-post-cab" }, ...quienPost({ scope: p.proyecto, nombre: p.nombre }, limite)),
      h("p", { class: "pq-post-texto" }, p.encargo),
      h("button", { class: "btn pri", type: "button", onclick: abrir }, "Abrir conversación"));
  }

  // Una carta del Feed (o una tarea) enseñada en un chat: el mismo post que allí. Aquí no se
  // responde: tocar una opción o el botón la abre. `c` es la ficha de `plataforma_mcp.py`; `abrir` la lleva a donde se contesta.
  function cartaEnsenada(c, abrir) {
    const opciones = (c.opciones || []).map((label, i) => window.SBPIEZAS.opcion({ label, rec: i === c.recomendada, attrs: { onclick: abrir } }));
    return h("section", { class: "pq pq-post pq-ensenada", style: estiloPost({ scope: c.proyecto }), "aria-label": /*tr*/"Tarjeta del Feed" },
      h("header", { class: "pq-post-cab" }, ...quienPost({ scope: c.proyecto, nombre: c.nombre }, [c.tarea, c.estado].filter(Boolean).join(" · ")),
        h("span", { class: "pq-post-der" }, h("span", { class: "pq-post-tipo" }, c.key ? /*tr*/"En el Feed" : /*tr*/"Tarea"))),
      h("h3", { class: "pq-t" }, c.titulo),
      c.texto && c.texto !== c.titulo ? window.SBPIEZAS.lamina([h("p", { class: "pq-texto" }, c.texto)]) : null,
      opciones.length ? h("div", { class: "pq-ensenada-ops" }, ...opciones) : null,
      h("div", { class: "dc-acts pq-acts" }, h("button", { class: "btn pri", type: "button", onclick: abrir }, c.key ? /*tr*/"Abrir en el Feed" : /*tr*/"Abrir la tarea")));
  }

  window.SBP = { cartaEnsenada, tarjeta, proyectoCreado, textoRespuestas, limpia, esRec, conContexto, hoja };
})();
