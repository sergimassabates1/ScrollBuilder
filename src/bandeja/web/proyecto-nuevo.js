"use strict";
// Crear un proyecto hablando (docs/diseno/proyecto-nuevo-brief.md, pasos 1 y 2): una pregunta, lo que se cuenta se
// vuelve nombre, colores y datos, y «Crear proyecto». El borrador es del servidor (`/api/proyecto-nuevo`), así que
// recargar no pierde nada. Todo lo que viene de la persona o del modelo se pinta con textContent.
(function () {
  const { api, h, poner } = window.SBN;
  const ABIERTA = "sb.pn.abierta"; // se reabre al recargar
  const ESCRITO = "sb.pn.escrito"; // lo que aún no ha llegado al servidor
  const CREANDO = "sb.pn.creando"; // el borrador cuyo «Crear» aún no ha dado la cara
  const CONSULTA_MS = 700;
  const ESPERA_MS = 20000;
  let V = null; // lo abierto; null si no está en pantalla
  let tanda = 0; // cambia al crear o descartar

  const leerLocal = (k) => { try { return localStorage.getItem(k) || ""; } catch (_) { return ""; } };
  const guardarLocal = (k, v) => { try { if (v) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch (_) { /* sin almacenamiento */ } };
  const pedir = (ruta, cuerpo) => api(ruta, cuerpo === undefined ? { limiteMs: ESPERA_MS } : { metodo: "POST", cuerpo, limiteMs: ESPERA_MS });
  const SIN_RED = "Sin conexión con tu ordenador. Lo que has contado no se pierde.";
  const motivoDe = (e) => (!e || e.status === 0 || e.status === undefined ? SIN_RED : e.message);
  const FALLOS = {
    sin_cupo: "Claude no tiene cupo ahora. Lo que has contado está guardado: reintenta más tarde.",
    sin_sesion: "Claude Code no tiene la sesión iniciada en tu ordenador. Ejecuta `claude auth login` y reintenta.",
    no_responde: "Claude no ha contestado. Lo que has contado está guardado.",
    no_valido: "Claude respondió algo que no puedo usar. Lo que has contado está guardado.",
    sin_datos: "No he sacado nada claro de esto. Cuéntame un poco más; lo que llevas está guardado.",
    interrumpido: "Se interrumpió al reiniciar. Lo que has contado está guardado.",
  };

  // --- entrar y salir --------------------------------------------------------------------------

  // `alCrear(id, nombre)`: qué hacer con el proyecto creado; de serie, una conversación en él.
  function abrir({ alCrear } = {}) {
    if (V) return;
    V = { b: null, cargado: false, error: "", editando: null, hoja: null, proyectos: [], todos: false, hecho: null, ocupado: "", firma: "", reloj: 0, confirmar: false, cambios: Promise.resolve(), fallos: 0, alCrear, antes: document.activeElement };
    guardarLocal(ABIERTA, "1");
    marco();
    document.addEventListener("keydown", escapar, true);
    pintar();
    cargar();
  }

  // En el documento: un repintado puede dejar el foco fuera de la pantalla.
  function escapar(ev) {
    if (ev.key !== "Escape" || !V) return;
    ev.stopPropagation();
    if (V.editando) { V.editando = null; pintar(); }
    else if (V.hoja) cerrarHoja();
    else cerrar();
  }

  function cerrar() {
    if (!V) return;
    document.removeEventListener("keydown", escapar, true);
    const { nodo, antes, reloj, compositor } = V;
    clearTimeout(reloj);
    if (V.hecho) guardarLocal(CREANDO, ""); // lo que faltó ya se ha visto
    if (compositor.voz.activo()) compositor.voz.acabar();
    V = null;
    guardarLocal(ABIERTA, "");
    nodo.remove();
    const root = document.getElementById("root");
    if (root) root.inert = false;
    if (antes && antes.isConnected) antes.focus();
  }

  const reanudar = () => { if (leerLocal(ABIERTA)) abrir(); };

  async function cargar() {
    const mia = V;
    try {
      const r = await pedir("/api/proyecto-nuevo");
      if (V !== mia) return;
      V.b = r.borrador;
      V.proyectos = r.proyectos;
      V.cargado = true;
      V.error = "";
      const creando = leerLocal(CREANDO);
      if (creando && r.borrador && r.borrador.id !== creando) guardarLocal(CREANDO, "");
      // Sin borrador y con un «Crear» sin respuesta (se recargó): se lleva a lo creado.
      else if (creando && !r.borrador && !V.ocupado && !V.hecho) { await recuperar(creando); return; }
    } catch (e) {
      if (V !== mia) return;
      V.error = motivoDe(e);
    }
    pintar();
    // Con ratón se puede escribir ya; con el dedo, sin sacar el teclado.
    if (!V.nodo.contains(document.activeElement)) {
      const destino = matchMedia("(pointer: coarse)").matches ? V.cuerpo.querySelector("h1") : V.compositor.ta;
      if (destino) destino.focus({ preventScroll: true });
    }
    vigilar();
  }

  // Mientras Claude lee (o el PC no contesta) se vuelve a preguntar.
  function vigilar() {
    if (!V) return;
    clearTimeout(V.reloj);
    if (!V.cargado || (V.b && V.b.estado === "pensando")) V.reloj = setTimeout(cargar, V.cargado ? CONSULTA_MS : CONSULTA_MS * 4);
  }

  // --- lo que se hace --------------------------------------------------------------------------

  async function enviar() {
    const mia = V, { ta, voz } = V.compositor;
    if (V.ocupado) return;
    V.ocupado = /*id*/"enviar";
    if (voz.activo() && !(await voz.acabar())) { if (V === mia) { V.ocupado = ""; V.error = "Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces."; pintar(); } return; }
    if (V !== mia) return;
    const texto = ta.value.trim();
    if (!texto) { V.ocupado = ""; return; }
    try {
      const r = await pedir("/api/proyecto-nuevo/contar", { texto });
      if (V !== mia) return;
      ta.value = "";
      guardarLocal(ESCRITO, "");
      V.b = r.borrador;
      V.error = "";
      V.compositor.ajustar();
    } catch (e) {
      if (V !== mia) return;
      V.error = motivoDe(e);
    }
    V.ocupado = "";
    pintar();
    vigilar();
  }

  // Lo escrito sin enviar es de este proyecto: creado o descartado, no vuelve en el siguiente.
  function olvidarEscrito() {
    tanda += 1; // un dictado que llegue tarde a la caja de antes ya no se guarda
    V.compositor.tanda = tanda;
    V.compositor.ta.value = "";
    guardarLocal(ESCRITO, "");
    V.compositor.ajustar();
  }

  async function accion(ruta, cuerpo) {
    const mia = V;
    try {
      const r = await pedir(ruta, cuerpo);
      if (V !== mia) return false;
      V.b = r.borrador;
      V.error = "";
    } catch (e) {
      if (V !== mia) return false;
      V.fallos += 1;
      V.error = motivoDe(e);
      pintar();
      return false;
    }
    pintar();
    vigilar();
    return true;
  }
  // Los cambios salen de uno en uno: «Crear» espera al último.
  const cambiar = (cambios) => {
    const mia = V;
    V.cambios = V.cambios.then(() => (V === mia ? accion("/api/proyecto-nuevo/cambiar", { cambios }) : null));
    return V.cambios;
  };

  async function crear(sinLoPendiente) {
    const mia = V, { ta, voz } = V.compositor;
    if (V.ocupado) return;
    if (V.editando && document.activeElement) document.activeElement.blur(); // lo que se está corrigiendo cuenta
    V.ocupado = /*id*/"crear";
    V.error = "";
    pintar();
    const fallos = V.fallos;
    await V.cambios;
    if (V !== mia) return;
    // Si un cambio no entró, no se crea con lo de antes. Lo escrito sin enviar se envía, y se ve antes de crear.
    if (V.fallos !== fallos || voz.activo() || ta.value.trim()) {
      V.ocupado = "";
      if (V.fallos === fallos) await enviar();
      else pintar();
      return;
    }
    const borrador = V.b && V.b.id;
    guardarLocal(CREANDO, borrador);
    let r;
    try {
      r = await pedirCrear({ borrador, sinLoPendiente: !!sinLoPendiente });
    } catch (e) {
      if (V !== mia) return;
      V.ocupado = "";
      if (e.status) guardarLocal(CREANDO, ""); // contestó que no; sin respuesta, quizá sí se creó
      if (e.status === 409) await cargar(); // otra pestaña cambió algo: se enseña
      if (V !== mia) return;
      V.error = motivoDe(e);
      pintar();
      return;
    }
    if (V !== mia) return;
    V.ocupado = "";
    olvidarEscrito();
    await creadoYa(r, borrador);
  }

  const pedirCrear = (cuerpo) => api("/api/proyecto-nuevo/crear", { metodo: "POST", cuerpo, limiteMs: ESPERA_MS * 3 });

  async function recuperar(borrador) {
    const mia = V;
    try {
      const r = await pedirCrear({ borrador });
      if (V !== mia) return;
      olvidarEscrito();
      await creadoYa(r, borrador);
    } catch (e) {
      if (V !== mia) return;
      if (e.status) guardarLocal(CREANDO, ""); // se descartó: no hay nada que recuperar
      else V.error = motivoDe(e);
      pintar();
    }
  }

  // Creado, pero algo de lo de después no entró: se dice antes de irse.
  async function creadoYa(r, borrador) {
    if (r.faltan.length) { V.hecho = { ...r, borrador }; V.b = null; pintar(); return; }
    guardarLocal(CREANDO, "");
    await irAlProyecto(r);
  }

  async function completar() {
    const mia = V, { borrador } = V.hecho;
    if (V.ocupado) return;
    V.ocupado = /*id*/"completar";
    V.error = "";
    pintar();
    try {
      const r = await api("/api/proyecto-nuevo/completar", { metodo: "POST", cuerpo: { borrador }, limiteMs: ESPERA_MS * 3 });
      if (V !== mia) return;
      V.ocupado = "";
      if (r.faltan.length) V.error = "Sigue sin poder guardarse.";
      await creadoYa(r, borrador);
    } catch (e) {
      if (V !== mia) return;
      V.ocupado = "";
      V.error = motivoDe(e);
      pintar();
    }
  }

  async function irAlProyecto(r) {
    const alCrear = V.alCrear || window.SBN.proyectoCreado;
    cerrar();
    try {
      await alCrear(r.id, r.name);
    } catch (e) {
      console.error("bandeja: proyecto nuevo", e);
      window.SBN.avisoBreve(/*tr*/`«${r.name}» ya está creado, pero no se pudo abrir su conversación. Ábrela desde sus proyectos.`);
    }
  }

  function creadoAMedias() {
    const r = V.hecho;
    const que = r.faltan.map((x) => (x === /*id*/"objetivos" ? /*tr*/"los objetivos" : /*tr*/"los colores")).join(", ");
    return [
      h("h1", { class: "pn-pregunta", tabindex: "-1" }, /*tr*/`«${r.name}» ya está creado`),
      h("p", { class: "pn-error", role: "alert" }, /*tr*/`No se han podido guardar: ${que}.`),
      r.sinGuardar.length ? h("ul", { class: "pn-sin-guardar" }, ...r.sinGuardar.map((t) => h("li", {}, t))) : null,
      V.error ? h("p", { class: "pn-nota", role: "status" }, V.error) : null,
    ];
  }

  async function descartar() {
    if (!V.confirmar) { V.confirmar = true; pintar(); return; }
    V.confirmar = false;
    V.editando = null;
    if (V.compositor.voz.activo()) await V.compositor.voz.acabar();
    olvidarEscrito();
    if (await accion("/api/proyecto-nuevo/descartar", {})) V.compositor.ta.focus();
  }

  // --- el marco y la caja de dictado (se montan una vez: repintar no corta una grabación) ------

  function marco() {
    const cuerpo = h("div", { class: "pn-cuerpo" });
    const bajo = h("div", { class: "pn-bajo" });
    const compositor = caja();
    const centro = h("div", { class: "pn-centro" }, cuerpo, h("div", { class: "pn-pie" }, compositor.form, bajo));
    const descarte = h("button", { class: "pn-enlace pn-descartar", type: "button", "data-f": /*id*/"descartar", onclick: descartar });
    const nodo = h("div", { class: "pn", role: "dialog", "aria-modal": "true", "aria-label": "Proyecto nuevo" },
      h("header", { class: "pn-cab" },
        h("button", { class: "pn-enlace pn-cerrar", type: "button", "aria-label": "Cerrar", onclick: cerrar }, "✕"),
        h("span", { class: "pn-titulo" }, "Proyecto nuevo"), descarte),
      centro);
    Object.assign(V, { nodo, cuerpo, bajo, centro, descarte, compositor });
    document.body.append(nodo);
    const root = document.getElementById("root");
    if (root) root.inert = true;
  }

  function caja() {
    const ta = h("textarea", { class: "pn-texto", rows: "1", placeholder: "Habla o escribe", "aria-label": "Habla o escribe" });
    ta.value = leerLocal(ESCRITO);
    const boton = h("button", { class: "pn-enviar", type: "submit", "aria-label": "Enviar", title: "Enviar" }, window.SBN.icono(/*id*/"enviar"));
    const voz = window.SBN.dictado(ta, () => null, { suelto: true });
    voz.caja.classList.add("en-pildora"); // el micro va al lado, no encima del texto
    const form = h("form", { class: "pn-caja", onsubmit: (ev) => { ev.preventDefault(); enviar(); } }, voz.caja, boton);
    const ajustar = () => {
      boton.hidden = !ta.value.trim() && !voz.activo();
      if (!ta.isConnected) return;
      ta.style.height = "auto";
      ta.style.height = `${ta.scrollHeight}px`;
    };
    const mio = { tanda };
    ta.addEventListener("input", () => { if (mio.tanda === tanda) guardarLocal(ESCRITO, ta.value); ajustar(); });
    // Como en el chat: Enter envía; en el móvil es salto de línea y se envía con el botón.
    ta.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" || ev.isComposing || ev.keyCode === 229 || ev.shiftKey || ev.altKey) return;
      if (matchMedia("(pointer: coarse)").matches && !ev.ctrlKey && !ev.metaKey) return;
      ev.preventDefault();
      if (!ev.repeat) form.requestSubmit();
    });
    requestAnimationFrame(ajustar);
    return Object.assign(mio, { form, ta, voz, ajustar });
  }

  // --- pintar ----------------------------------------------------------------------------------

  const giro = (texto) => h("p", { class: "pn-estado", role: "status" }, h("span", { class: "pn-giro", "aria-hidden": "true" }), texto);

  const sinLeer = () => !!(V.b && V.b.estado === "fallo" && V.b.porLeer);

  // Qué está pasando con lo contado: leyéndose o con un fallo que se puede reintentar.
  function estado() {
    const b = V.b;
    if (!b) return [];
    if (b.estado === "pensando") return [giro("Entendiendo lo que has contado…"), b.porLeer && !b.leido ? h("p", { class: "pn-dicho" }, b.porLeer) : null];
    if (b.estado !== "fallo") return [];
    return [h("div", { class: "pn-fallo", role: "alert" }, h("p", {}, FALLOS[b.motivo] || FALLOS.no_responde),
      b.porLeer ? h("p", { class: "pn-dicho" }, b.porLeer) : null)];
  }

  const pregunta = () => [
    h("h1", { class: "pn-pregunta", tabindex: "-1" }, "¿Qué quieres crear?"),
    h("p", { class: "pn-apoyo" }, "Cuéntame la idea, para quién es y qué quieres conseguir."),
    ...estado(),
  ];

  // Un texto que se toca para corregirlo.
  function editable(campo, valor, clase, vacio, i) {
    const e = V.editando;
    if (e && e.campo === campo && e.i === i) {
      const entrada = h(campo === /*id*/"idea" ? /*id*/"textarea" : /*id*/"input", { class: `pn-editar ${clase}`, "aria-label": vacio, rows: "2", "data-f": /*id*/"editar" });
      entrada.value = valor;
      let hecho = false;
      const guardar = () => {
        if (hecho || !V || V.editando !== e) return;
        hecho = true;
        V.editando = null;
        const texto = entrada.value.trim();
        if (texto === valor) { pintar(); return; }
        if (campo !== /*id*/"objetivos") { cambiar({ [campo]: texto }); return; }
        const lista = [...V.b.ficha.objetivos];
        lista.splice(i, 1, texto);
        cambiar({ objetivos: lista.filter(Boolean) });
      };
      entrada.addEventListener("blur", guardar);
      entrada.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); guardar(); } });
      requestAnimationFrame(() => { entrada.focus(); entrada.select(); });
      return entrada;
    }
    return h("button", { class: `${clase}${valor ? "" : " pn-vacio"}`, type: "button", "data-f": `${campo}-${i || 0}`, title: "Toca para cambiarlo",
      onclick: () => { V.editando = { campo, i }; pintar(); } }, h("span", { class: "pn-t" }, valor || vacio));
  }

  function muestras() {
    const colores = V.b.colores; // uno solo en lo personal
    if (!colores.length) return null;
    return h("div", { class: "pn-muestras", role: "group", "aria-label": "Colores de la marca" }, ...colores.map((c, i) => {
      const elegir = h("input", { type: "color", value: c, "aria-label": /*tr*/`Color ${i + 1}: ${c}`, "data-f": `color-${i}` });
      elegir.addEventListener("change", () => cambiar({ colores: colores.map((x, j) => (j === i ? elegir.value : x)) }));
      return h("label", { class: "pn-muestra", style: `background:${window.SBN.colorCss(c)}` }, elegir);
    }));
  }

  // La píldora de un dato de dos valores: se cambia tocándola y, si es un supuesto, lo dice.
  function pildora(campo, textos, otro) {
    const f = V.b.ficha, supuesto = f[`${campo}Supuesto`];
    return h("button", { class: `chip pn-pildora${supuesto ? " pn-supuesto" : ""}`, type: "button", "data-f": campo, title: "Toca para cambiarlo",
      onclick: () => cambiar({ [campo]: otro[f[campo]] }) }, textos[f[campo]], supuesto ? h("small", {}, /*tr*/"supuesto") : null);
  }

  const quitable = (dentro, rotulo, alQuitar, f) => h("span", { class: "chip pn-pildora pn-quitable" }, dentro,
    h("button", { class: "pn-quitar", type: "button", "aria-label": rotulo, "data-f": f, onclick: alQuitar }, "✕"));

  // Unir a mano: el selector del sistema, sobre su píldora. Solo si hay a qué unirlo.
  function unir() {
    if (!V.proyectos.length) return null;
    const elegir = h("select", { "aria-label": "Unir a otro proyecto", "data-f": /*id*/"unir" },
      h("option", { value: "" }, "Unir a otro proyecto"), ...V.proyectos.map((s) => h("option", { value: s.id }, s.name)));
    elegir.addEventListener("change", () => { if (elegir.value) cambiar({ unidoA: elegir.value }); });
    return h("label", { class: "chip pn-pildora pn-unir" }, h("span", { "aria-hidden": "true" }, "Unir a otro proyecto"), elegir);
  }

  const OBJETIVOS_A_LA_VISTA = 2;

  function pildoras() {
    const f = V.b.ficha;
    // El dato que se está preguntando sale abajo, en sus dos opciones: no se repite aquí.
    const preguntado = V.b.estado === "listo" && V.b.pregunta && V.b.pregunta.id;
    return h("div", { class: "pn-pildoras" },
      preguntado === /*id*/"tipo" ? null : pildora(/*id*/"tipo", { empresa: "Empresa", personal: "Personal" }, { empresa: /*id*/"personal", personal: /*id*/"empresa" }),
      preguntado === /*id*/"origen" ? null : pildora(/*id*/"origen", { cero: "De cero", empezado: "Ya empezado" }, { cero: /*id*/"empezado", empezado: /*id*/"cero" }),
      ...(V.todos ? f.objetivos : f.objetivos.slice(0, OBJETIVOS_A_LA_VISTA)).map((o, i) => quitable(
        h("span", { class: "pn-p-objetivo" }, h("small", {}, "Objetivo"), editable(/*id*/"objetivos", o, "pn-p-texto", "Objetivo", i)),
        /*tr*/`Quitar el objetivo «${o}»`, () => cambiar({ objetivos: f.objetivos.filter((_, j) => j !== i) }), `quitar-${i}`)),
      f.objetivos.length > OBJETIVOS_A_LA_VISTA ? h("button", { class: "chip pn-pildora pn-mas", type: "button", "aria-expanded": String(V.todos), "data-f": /*id*/"mas",
        onclick: () => { V.todos = !V.todos; pintar(); if (V.todos) aLaVista(); } }, V.todos ? "Menos" : /*tr*/`${f.objetivos.length - OBJETIVOS_A_LA_VISTA} más`) : null,
      f.unidoA ? quitable(h("span", { class: "pn-p-texto" }, /*tr*/`Unido a ${f.unidoA.name}`), "Quitar la unión", () => cambiar({ unidoA: null }), "unido") : unir());
  }

  function siguiente() {
    const p = V.b.pregunta;
    if (V.b.estado !== "listo" || !p) return estado();
    const elegir = (campo, valor, texto) => h("button", { class: "chip pn-pildora", type: "button", "data-f": `opcion-${valor}`, onclick: () => cambiar({ [campo]: valor }) }, texto);
    const opciones = p.id === /*id*/"tipo" ? [elegir(/*id*/"tipo", /*id*/"empresa", "Empresa"), elegir(/*id*/"tipo", /*id*/"personal", "Personal")]
      : p.id === /*id*/"origen" ? [elegir(/*id*/"origen", /*id*/"cero", "De cero"), elegir(/*id*/"origen", /*id*/"empezado", "Ya empezado")] : null;
    return [h("h2", { class: "pn-pregunta pn-siguiente", "aria-live": "polite" }, p.texto), opciones ? h("div", { class: "pn-pildoras pn-opciones" }, ...opciones) : null];
  }

  const marcaEmpezada = () => [
    editable(/*id*/"nombre", V.b.ficha.nombre || "", "pn-nombre", "Ponle un nombre"),
    V.b.ficha.propuesto ? h("p", { class: "pn-nota" }, "Nombre propuesto") : null,
    editable(/*id*/"idea", V.b.ficha.idea || "", "pn-idea", "Cuenta de qué va"),
    muestras(),
    pildoras(),
    V.b.noCaben.length ? h("p", { class: "pn-nota pn-no-caben", role: "status" }, /*tr*/`Caben ${V.b.ficha.objetivos.length} objetivos. No he apuntado: ${V.b.noCaben.join(" · ")}`) : null,
    ...siguiente(),
  ];

  // Dónde quedará la carpeta nueva, con palabras. Si no cabe, se recorta el nombre y no la frase.
  function destino(madre, nombre) {
    const enCasa = madre === "~";
    const frase = !nombre ? (enCasa ? "Se guardará en tu carpeta personal" : /*tr*/`Se guardará en ${madre}`)
      : enCasa ? "Se guardará en tu carpeta personal, en “" : /*tr*/`Se guardará en ${madre}, en “`;
    return [h("span", { class: "pn-c-frase" }, frase), ...(nombre ? [h("span", { class: "pn-c-nombre" }, nombre), h("span", {}, "”")] : [])];
  }

  const reintentar = () => h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"reintentar", onclick: () => accion("/api/proyecto-nuevo/reintentar", {}) }, "Reintentar");

  // Debajo de la caja: la carpeta, lo que falte y el botón.
  function pie() {
    const b = V.b;
    if (V.hecho) return [
      h("button", { class: "btn pn-crear pn-sin", type: "button", "data-f": /*id*/"abrir", onclick: () => irAlProyecto(V.hecho) }, "Abrir el proyecto"),
      h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"completar", onclick: completar, disabled: V.ocupado === /*id*/"completar" }, "Reintentar")];
    const error = V.error ? h("p", { class: "pn-error", role: "alert" }, V.error) : null;
    if (!b || !b.leido) return [error, sinLeer() ? reintentar() : null];
    const f = b.ficha;
    if (sinLeer()) {
      return [error,
        b.falta ? null : h("button", { class: "btn pn-crear pn-sin", type: "button", "data-f": /*id*/"sin", onclick: () => crear(true), disabled: V.ocupado === /*id*/"crear" }, "Crear sin esto"),
        reintentar()];
    }
    let carpeta;
    if (f.origen === /*id*/"cero") {
      carpeta = h("button", { class: "pn-enlace pn-carpeta", type: "button", "data-f": /*id*/"carpeta", onclick: () => abrirHoja(/*id*/"madre") }, ...destino(b.madreCorta, f.nombre));
    } else if (b.carpeta) {
      carpeta = h("button", { class: "pn-enlace pn-carpeta", type: "button", "data-f": /*id*/"carpeta", onclick: () => abrirHoja(/*id*/"carpeta") }, /*tr*/`Carpeta: ${b.carpetaCorta}`);
    } else {
      carpeta = h("button", { class: "btn pn-elegir", type: "button", "data-f": /*id*/"carpeta", onclick: () => abrirHoja(/*id*/"carpeta") }, "Elegir carpeta");
    }
    const falta = { nombre: "Falta el nombre.", idea: "Falta contar de qué va.", carpeta: "Falta elegir su carpeta." }[b.falta];
    // SB-623 y SB-627: aquí el botón principal pasa a ser «Crear logo y marca» y «Crear proyecto» va al final.
    const crearlo = h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"crear", onclick: () => crear(),
      disabled: !!b.falta || V.ocupado === /*id*/"crear" || !!b.porLeer || b.estado === "pensando" }, V.ocupado === /*id*/"crear" ? "Creando…" : "Crear proyecto");
    return [carpeta, error, falta ? h("p", { class: "pn-nota", role: "status" }, falta) : null, crearlo];
  }

  // Los objetivos ocupan dos líneas si sobra sitio; si la pantalla tendría que desplazarse, una.
  function ajustarAlto() {
    V.cuerpo.classList.remove("pn-justo");
    if (V.cuerpo.scrollHeight > V.cuerpo.clientHeight + 1) V.cuerpo.classList.add("pn-justo");
  }

  // Al abrir el resto de objetivos, las opciones de la pregunta no se quedan bajo la caja.
  function aLaVista() {
    const q = V.cuerpo.querySelector(".pn-opciones") || V.cuerpo.querySelector(".pn-siguiente");
    if (q) q.scrollIntoView({ block: "nearest" });
  }

  function pintar() {
    if (!V) return;
    const b = V.b;
    const firma = JSON.stringify([V.cargado, b, V.error, V.editando, V.ocupado, V.confirmar, V.proyectos, V.todos, V.hecho]);
    if (V.hoja) { pintarHoja(); return; }
    if (firma === V.firma) return;
    V.firma = firma;
    const activo = document.activeElement, clave = activo && V.nodo.contains(activo) ? activo.getAttribute("data-f") : null;
    const paso = b && b.leido ? 2 : 1;
    V.nodo.dataset.paso = String(paso);
    V.descarte.hidden = !b;
    V.descarte.textContent = V.confirmar ? "¿Descartar? Sí" : "Descartar";
    if (!V.editando || !V.cuerpo.querySelector(".pn-editar")) {
      poner(V.cuerpo, h("div", { class: "pn-dentro" }, ...(V.hecho ? creadoAMedias() : !V.cargado && !V.error ? [giro("Cargando…")] : paso === 2 ? marcaEmpezada() : pregunta())));
    }
    V.compositor.form.hidden = !!V.hecho;
    poner(V.bajo, ...pie());
    V.compositor.ajustar();
    const foco = clave && V.nodo.querySelector(`[data-f="${clave}"]`);
    if (foco) foco.focus({ preventScroll: true });
    ajustarAlto();
  }

  // --- la carpeta, con el explorador de la bienvenida (SB-74) ----------------------------------

  // `para`: «carpeta» (la del proyecto ya empezado) o «madre» (dónde se crea uno de cero).
  function abrirHoja(para) {
    const panel = h("div", { class: "pn-hoja" });
    V.hoja = { para, panel, lista: null, error: "", ruta: "" };
    V.centro.hidden = true;
    V.nodo.append(panel);
    mirar(para === /*id*/"madre" ? V.b.madre : null);
  }

  function cerrarHoja() {
    V.hoja.panel.remove();
    V.hoja = null;
    V.centro.hidden = false;
    V.firma = "";
    pintar();
    const volver = V.nodo.querySelector('[data-f="carpeta"]');
    if (volver) volver.focus();
  }

  async function mirar(ruta) {
    const mia = V.hoja;
    try {
      const r = await api("/api/bienvenida/carpetas", { metodo: "POST", cuerpo: ruta ? { ruta } : {}, limiteMs: ESPERA_MS });
      if (!V || V.hoja !== mia) return;
      Object.assign(mia, { lista: r, error: "", ruta: "" });
    } catch (e) {
      if (!V || V.hoja !== mia) return;
      mia.error = motivoDe(e);
    }
    pintarHoja(true);
  }

  async function usar(ruta) {
    const para = V.hoja.para;
    const hoja = V.hoja;
    if (await cambiar({ [para]: ruta })) { if (V && V.hoja === hoja) cerrarHoja(); return; }
    if (V && V.hoja === hoja) { hoja.error = V.error; V.error = ""; pintarHoja(true); }
  }

  let ultimaHoja = "";
  function pintarHoja(nuevo) {
    const s = V.hoja, c = s.lista, madre = s.para === /*id*/"madre";
    const firma = JSON.stringify([s.para, c, s.error]);
    if (!nuevo && firma === ultimaHoja && s.panel.firstChild) return;
    ultimaHoja = firma;
    const fila = (x, n) => {
      const sirve = !madre && x.elegible && !x.scope;
      return h("li", { class: "bv-dos" },
        h("button", { class: "bv-proyecto bv-fila-carpeta", type: "button", "data-f": `c-${n}`, onclick: () => (sirve ? usar(x.ruta) : mirar(x.ruta)) },
          h("span", { class: "bv-p-nombre" }, h("b", {}, x.nombre), x.scope ? h("small", {}, "Ya es un proyecto") : null)),
        x.dentro && sirve ? h("button", { class: "pn-enlace", type: "button", "aria-label": /*tr*/`Ver dentro de ${x.nombre}`, onclick: () => mirar(x.ruta) }, "Ver dentro ›") : null);
    };
    const escrita = h("input", { class: "bv-ruta", type: "text", placeholder: "~/proyectos/mi-web", "aria-label": "Ruta de la carpeta", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
    escrita.value = s.ruta;
    escrita.addEventListener("input", () => { s.ruta = escrita.value; });
    poner(s.panel,
      h("div", { class: "pn-hoja-cab" },
        h("button", { class: "pn-enlace", type: "button", "data-f": /*id*/"volver", onclick: cerrarHoja }, /*tr*/"‹ Volver"),
        h("h2", {}, madre ? "¿Dónde la creo?" : "¿Dónde está tu proyecto?")),
      c && c.arriba !== null ? h("div", { class: "bv-lugar" },
        h("button", { class: "pn-enlace", type: "button", onclick: () => mirar(c.arriba) }, /*tr*/"‹ Subir"),
        h("span", { class: "bv-camino" }, c.corta)) : null,
      s.error ? h("p", { class: "pn-error", role: "alert" }, s.error) : null,
      !c ? (s.error ? h("button", { class: "btn", type: "button", onclick: () => mirar(null) }, "Reintentar") : giro("Mirando tus carpetas…"))
        : c.carpetas.length ? h("ul", { class: "bv-filas pn-carpetas" }, ...c.carpetas.map(fila)) : h("p", { class: "pn-nota" }, "Aquí no hay más carpetas."),
      h("form", { class: "pn-escrita", onsubmit: (ev) => { ev.preventDefault(); if (s.ruta.trim()) usar(s.ruta.trim()); } }, escrita, h("button", { class: "btn", type: "submit" }, "Usar esta ruta")),
      c && (madre || (c.arriba !== null && c.elegible && !c.scope))
        ? h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"usar-esta", onclick: () => usar(c.ruta) }, /*tr*/`Usar ${c.corta}`) : null);
    if (nuevo) { const v = s.panel.querySelector('[data-f="volver"]'); if (v) v.focus(); }
  }

  window.SBPN = { abrir, reanudar };
})();
