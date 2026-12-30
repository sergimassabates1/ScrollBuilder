"use strict";
// Crear un proyecto hablando (docs/diseno/proyecto-nuevo-brief.md): una pregunta, lo que se cuenta se vuelve nombre,
// colores y datos, «Crear logo y marca», la espera con el estado de cada pieza y «Crear proyecto». El borrador es del servidor (`/api/proyecto-nuevo`), así que
// recargar no pierde nada. Todo lo que viene de la persona o del modelo se pinta con textContent.
(function () {
  const { api, h, poner } = window.SBN;
  const ABIERTA = "sb.pn.abierta"; // se reabre al recargar
  const ESCRITO = "sb.pn.escrito"; // lo que aún no ha llegado al servidor
  const CREANDO = "sb.pn.creando"; // el borrador cuyo «Crear» aún no ha dado la cara
  const CONSULTA_MS = 700;
  const LINEA = 22, LINEAS_MAX = 8; // la caja de dictado (proyecto-nuevo.css)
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
    sin_sesion: "Claude Code no tiene la sesión iniciada en tu ordenador.",
    no_responde: "Claude no ha contestado. Lo que has contado está guardado.",
    no_valido: "Claude respondió algo que no puedo usar. Lo que has contado está guardado.",
    sin_datos: "No he sacado nada claro de esto. Cuéntame un poco más; lo que llevas está guardado.",
    interrumpido: "Se interrumpió al reiniciar. Lo que has contado está guardado.",
  };

  // Por qué no salió una pieza de la marca.
  const FALLOS_MARCA = {
    sin_cupo: "Claude no tiene cupo ahora.",
    sin_sesion: "Claude Code no tiene la sesión iniciada en tu ordenador.",
    no_responde: "Claude no ha contestado.",
    no_valido: "Lo que ha contestado Claude no me vale.",
    interrumpido: "Se interrumpió al reiniciar.",
  };
  const haciendo = (m) => !!m && m.piezas.some((x) => x.estado === "haciendo");
  const falladas = (m) => (m ? m.piezas.filter((x) => x.estado === "fallo") : []);
  const paso = (b) => (!b || !b.leido ? 1 : !b.marca ? 2 : !b.marca.seguida && (haciendo(b.marca) || falladas(b.marca).length) ? 3 : 4);
  const personal = () => V.b.ficha.tipo === "personal";
  // Cómo se llama cada pieza.
  function nombrePieza(id) {
    if (id === /*id*/"web") return /*tr*/"Página web";
    if (id === /*id*/"logo") return personal() ? /*tr*/"Icono" : /*tr*/"Logo";
    return personal() ? /*tr*/"Color y letra" : /*tr*/"Colores y letra";
  }

  // --- entrar y salir --------------------------------------------------------------------------

  // `alCrear(id, nombre)`: qué hacer con el proyecto creado; de serie, una conversación en él.
  function abrir({ alCrear } = {}) {
    if (V) return;
    V = { b: null, cargado: false, error: "", editando: null, hoja: null, proyectos: [], todos: false, hecho: null, ocupado: "", firma: "", reloj: 0, rev: 0, logo: null, web: null, ideas: false, confirmar: false, cambios: Promise.resolve(), fallos: 0, alCrear, antes: document.activeElement };
    guardarLocal(ABIERTA, "1");
    marco();
    document.addEventListener("keydown", escapar, true);
    V.capa = window.SBVolver ? window.SBVolver.capa(() => cerrar(true)) : null;
    pintar();
    cargar();
  }

  // En el documento: un repintado puede dejar el foco fuera de la pantalla.
  function escapar(ev) {
    if (ev.key !== "Escape" || !V) return;
    if (document.querySelector(".vis-full")) return; // la página en grande se cierra ella
    ev.stopPropagation();
    if (V.editando) { V.editando = null; pintar(); }
    else if (V.hoja) cerrarHoja();
    else cerrar();
  }

  // `porAtras`: ya lo cerró el historial. Devuelve cuándo ha salido su entrada, para quien va a navegar después.
  function cerrar(porAtras) {
    if (!V) return Promise.resolve();
    const fuera = porAtras !== true && V.capa ? V.capa.soltar() : Promise.resolve();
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
    return fuera;
  }

  const reanudar = () => {
    // La marca que se quedó a deber a un proyecto ya creado se retoma al abrir la app; si se ha dejado de pedir, se dice.
    pedir("/api/proyecto-nuevo/pendientes", {}).then((r) => {
      const sin = (r && r.sinLogo) || [];
      if (sin.length) window.SBN.avisoBreve(/*tr*/`No ha salido la marca de «${sin.join("», «")}». Puedes reintentarlo en Ajustes › Por proyecto.`);
    }).catch(() => null);
    if (leerLocal(ABIERTA)) abrir();
  };

  async function cargar() {
    const mia = V, rev = V.rev;
    try {
      const r = await pedir("/api/proyecto-nuevo");
      if (V !== mia) return;
      if (rev !== V.rev) return vigilar(); // mientras tanto se cambió algo: esto ya es viejo
      V.b = r.borrador;
      V.proyectos = r.proyectos;
      V.cargado = true;
      // Solo el aviso que puso la consulta: el de «Crear» se queda.
      if (V.deConsulta && V.error === SIN_RED) V.error = "";
      V.deConsulta = false;
      const creando = leerLocal(CREANDO);
      if (creando && r.borrador && r.borrador.id !== creando) guardarLocal(CREANDO, "");
      // Sin borrador y con un «Crear» sin respuesta (se recargó): se lleva a lo creado.
      else if (creando && !r.borrador && !V.ocupado && !V.hecho) { await recuperar(creando); return; }
    } catch (e) {
      if (V !== mia) return;
      V.error = motivoDe(e);
      V.deConsulta = true;
    }
    pintar();
    // Con ratón se puede escribir ya; con el dedo, sin sacar el teclado.
    // Con la página en grande abierta, el foco es suyo.
    if (!V.nodo.contains(document.activeElement) && !document.querySelector(".vis-full")) {
      const destino = matchMedia("(pointer: coarse)").matches ? V.cuerpo.querySelector("h1") : V.compositor.ta;
      if (destino) destino.focus({ preventScroll: true });
    }
    vigilar();
  }

  // Mientras Claude lee o dibuja (o el PC no contesta) se vuelve a preguntar.
  function vigilar() {
    if (!V) return;
    clearTimeout(V.reloj);
    if (!V.cargado || (V.b && (V.b.estado === "pensando" || haciendo(V.b.marca)))) V.reloj = setTimeout(cargar, V.cargado ? CONSULTA_MS : CONSULTA_MS * 4);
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
      V.rev += 1;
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
      V.rev += 1;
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

  // Antes de crear (la marca o el proyecto): lo que se está corrigiendo y lo escrito cuentan. Con `false`, no se
  // sigue: un cambio no entró o había algo sin enviar, que se envía y se ve primero.
  async function alDia() {
    const mia = V, { ta, voz } = V.compositor;
    if (V.ocupado) return false;
    if (V.editando && document.activeElement) document.activeElement.blur();
    V.ocupado = /*id*/"crear";
    V.error = "";
    pintar();
    const fallos = V.fallos;
    await V.cambios;
    if (V !== mia) return false;
    if (V.fallos !== fallos || voz.activo() || ta.value.trim()) {
      V.ocupado = "";
      if (V.fallos === fallos) await enviar();
      else pintar();
      return false;
    }
    return true;
  }

  // «Crear logo y marca», «Otra marca», reintentar y seguir. Todo va con el borrador (y la marca) que se ve.
  const marcar = (accionMarca) => accion("/api/proyecto-nuevo/marca", { borrador: V.b.id, accion: accionMarca, marca: V.b.marca ? V.b.marca.id : null });

  async function crearMarca() {
    const mia = V;
    if (!(await alDia())) return;
    await marcar(/*id*/"crear");
    if (V !== mia) return;
    V.ocupado = "";
    pintar();
  }

  async function crear(sinLoPendiente) {
    const mia = V;
    if (!(await alDia())) return;
    const borrador = V.b && V.b.id;
    guardarLocal(CREANDO, borrador);
    let r;
    try {
      r = await pedirCrear({ borrador, sinLoPendiente: !!sinLoPendiente });
    } catch (e) {
      if (V !== mia) return;
      V.ocupado = "";
      if (e.status) guardarLocal(CREANDO, ""); // contestó que no; sin respuesta, quizá sí se creó
      // Otra pestaña cambió algo, o no llegó la respuesta y quizá sí se creó.
      if (e.status === 409 || !e.status) await cargar();
      if (V !== mia) return;
      V.error = motivoDe(e);
      V.deConsulta = false;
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
      if (e.status === 409) { // ya se ha quitado: no queda nada que completar
        guardarLocal(CREANDO, "");
        V.hecho = null;
        await cargar();
      }
      if (V === mia) pintar();
    }
  }

  async function irAlProyecto(r) {
    const alCrear = V.alCrear || window.SBN.proyectoCreado;
    await cerrar();
    try {
      await alCrear(r.id, r.name);
    } catch (e) {
      console.error("bandeja: proyecto nuevo", e);
      window.SBN.avisoBreve(/*tr*/`«${r.name}» ya está creado, pero no se pudo abrir su conversación. Ábrela desde sus proyectos.`);
    }
  }

  function creadoAMedias() {
    const r = V.hecho;
    const que = r.faltan.map((x) => (x === /*id*/"objetivos" ? /*tr*/"los objetivos" : x === /*id*/"marca" ? /*tr*/"la marca" : x === /*id*/"web" ? /*tr*/"la página web" : /*tr*/"los colores")).join(", ");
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
        h("button", { class: "pn-enlace pn-cerrar sb-volver", type: "button", "aria-label": "Cerrar", onclick: () => cerrar() }, "‹"),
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
      // Hasta 8 líneas; si con eso la pantalla tendría que desplazarse, las que quepan (dos como poco).
      const medir = (lineas) => { ta.style.setProperty("--lineas", lineas); ta.style.height = "auto"; ta.style.height = `${ta.scrollHeight}px`; };
      medir(2);
      if (!V || !V.cuerpo) return;
      ajustarAlto();
      medir(LINEAS_MAX);
      const sobra = V.cuerpo.scrollHeight - V.cuerpo.clientHeight;
      if (sobra > 1) medir(Math.max(2, Math.round(ta.clientHeight / LINEA) - Math.ceil(sobra / LINEA)));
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
    // Al grabar la caja cambia de forma: el alto se vuelve a medir.
    new MutationObserver(ajustar).observe(voz.caja, { attributes: true, attributeFilter: ["data-voz"] });
    requestAnimationFrame(ajustar);
    return Object.assign(mio, { form, ta, voz, ajustar });
  }

  // --- pintar ----------------------------------------------------------------------------------

  const giro = (texto) => h("p", { class: "pn-estado", role: "status" }, h("span", { class: "pn-giro", "aria-hidden": "true" }), texto);

  const sinLeer = () => !!(V.b && V.b.estado === "fallo" && V.b.porLeer);

  // Sin sesión, solo la persona puede iniciarla: la orden va aparte, como en la bienvenida.
  // Lo usa también Ajustes › «Por proyecto».
  const comoEntrar = () => h("div", { class: "pn-entrar" }, h("p", {}, "Escribe esto en una terminal y vuelve aquí:"), h("code", {}, "claude auth login"));

  // Qué está pasando con lo contado: leyéndose o con un fallo que se puede reintentar.
  function estado() {
    const b = V.b;
    if (!b) return [];
    if (b.estado === "pensando") return [giro("Entendiendo lo que has contado…"), b.porLeer && !b.leido ? h("p", { class: "pn-dicho" }, b.porLeer) : null];
    if (b.estado !== "fallo") return [];
    return [h("div", { class: "pn-fallo", role: "alert" }, h("p", {}, FALLOS[b.motivo] || FALLOS.no_responde),
      b.motivo === /*id*/"sin_sesion" ? comoEntrar() : null,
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

  // El logo, siempre como imagen. Se dibuja al aparecer; repintar no lo vuelve a pedir ni a dibujar.
  function logo() {
    const url = V.b.marca && V.b.marca.logo;
    if (!url) return h("div", { class: `pn-logo pn-boceto${haciendo(V.b.marca) ? " pn-vivo" : ""}`, "aria-hidden": "true" });
    if (!V.logo || V.logo.dataset.v !== url) {
      V.logo = h("img", { class: "pn-logo pn-dibuja", src: url, alt: personal() ? "Icono del proyecto" : "Logo del proyecto", "data-v": url });
      V.logo.addEventListener("animationend", (ev) => ev.target.classList.remove("pn-dibuja"));
    }
    return V.logo;
  }

  // La página web, a escala de ordenador y sin poder tocar nada de dentro; al tocarla, en grande.
  const ANCHO_WEB = 1000, ALTO_WEB = 460, WEB_MIN = 88;
  function vistaWeb() {
    const url = V.b.marca.web;
    if (!url) return null;
    if (!V.web || V.web.dataset.v !== url) V.web = cajaWeb(url);
    return V.web;
  }
  function cajaWeb(url) {
    const marco = h("iframe", { src: url, sandbox: "", tabindex: "-1", "aria-hidden": "true", title: "Página web" });
    const caja = h("div", { class: "pn-web", "data-v": url }, marco,
      h("button", { type: "button", "data-f": /*id*/"web", "aria-label": "Ver la página web en grande",
        onclick: () => window.SBV.abrir({ clase: "html", src: url, aislada: true, titulo: /*tr*/"Página web" }) }));
    new ResizeObserver(() => {
      const ancho = caja.clientWidth, alto = caja.clientHeight;
      if (!ancho || !alto) return;
      const escala = Math.min(ancho / ANCHO_WEB, alto / ALTO_WEB);
      marco.style.cssText = `width:${ancho / escala}px;height:${alto / escala}px;transform:scale(${escala})`;
    }).observe(caja);
    return caja;
  }

  // Paso 3: el estado real de cada pieza, sin barras inventadas.
  function creando() {
    const m = V.b.marca, tarda = haciendo(m) && m.seguirEn <= 0;
    const motivos = falladas(m).map((x) => FALLOS_MARCA[x.motivo] || FALLOS_MARCA.no_responde);
    const comun = motivos.length > 1 && new Set(motivos).size === 1 ? motivos[0] : "";
    const linea = (x) => h("li", { class: "pn-pieza", "data-pieza": x.id, "data-estado": x.estado },
      h("span", { class: x.estado === /*id*/"haciendo" ? "pn-giro" : `pn-marca-estado pn-${x.estado}`, "aria-hidden": "true" }, x.estado === /*id*/"listo" ? "✓" : x.estado === /*id*/"fallo" ? "!" : ""),
      h("span", {}, nombrePieza(x.id), x.estado === /*id*/"fallo" && !comun ? h("small", {}, FALLOS_MARCA[x.motivo] || FALLOS_MARCA.no_responde) : null),
      h("span", { class: "pn-solo-lector" }, x.estado === /*id*/"listo" ? /*tr*/"terminado" : x.estado === /*id*/"fallo" ? /*tr*/"no ha salido" : /*tr*/"en marcha"));
    return [
      logo(),
      h("h1", { class: "pn-pregunta", tabindex: "-1" }, m.otra ? "Creando otra marca" : "Creando tu marca"),
      h("ul", { class: "pn-piezas", "aria-live": "polite" }, ...m.piezas.map(linea)),
      comun ? h("p", { class: "pn-nota pn-motivo", role: "status" }, comun) : null,
      falladas(m).some((x) => x.motivo === /*id*/"sin_sesion") ? comoEntrar() : null,
      !haciendo(m) ? null : h("p", { class: "pn-nota pn-tiempo", role: "status" }, tarda ? "Está tardando más de lo normal. Puedes seguir: lo que falte llega después." : /*tr*/`Unos ${m.segundos} segundos`),
    ];
  }

  // Los objetivos del paso 4: a la vista, los dichos, con sus palabras. Los propuestos van plegados tras una línea y solo
  // cuentan si se aceptan.
  function objetivos() {
    const f = V.b.ficha, dichos = V.todos ? f.objetivos : f.objetivos.slice(0, OBJETIVOS_A_LA_VISTA), ideas = V.b.propuestos;
    if (!f.objetivos.length && !ideas.length) return null;
    const fila = (dentro, rotulo, alQuitar, datos, clase) => h("li", { class: `pn-objetivo${clase}` }, ...dentro,
      h("button", { class: "pn-quitar", type: "button", "aria-label": rotulo, "data-f": datos, onclick: alQuitar }, "✕"));
    const propuesto = (x) => fila([
      h("button", { class: "pn-propuesto", type: "button", "aria-pressed": String(x.aceptado), "data-f": `propuesto-${x.id}`,
        onclick: () => cambiar({ propuesto: { id: x.id, aceptado: !x.aceptado } }) },
        h("small", {}, x.aceptado ? "Propuesto · añadido" : "Propuesto"), h("span", { class: "pn-t" }, x.texto),
        h("span", { class: "pn-mas-menos", "aria-hidden": "true" }, x.aceptado ? "✓" : "+"))],
      /*tr*/`Descartar la propuesta «${x.texto}»`, () => cambiar({ propuesto: { id: x.id, aceptado: null } }), `descartar-${x.id}`, x.aceptado ? "" : " pn-sin-aceptar");
    const anadidas = ideas.filter((x) => x.aceptado).length;
    const linea = () => h("li", { class: "pn-linea-ideas" }, h("button", { class: "pn-enlace pn-ideas", type: "button", "aria-expanded": String(V.ideas), "data-f": /*id*/"ideas",
      onclick: () => { V.ideas = !V.ideas; pintar(); if (V.ideas) verIdeas(); } },
      V.ideas ? /*tr*/"Ocultar las ideas" : ideas.length === 1 ? /*tr*/"Ver 1 idea de objetivos" : /*tr*/`Ver ${ideas.length} ideas de objetivos`,
      !V.ideas && anadidas ? h("small", {}, /*tr*/` · Añadidas: ${anadidas}`) : null));
    return h("ul", { class: "pn-objetivos", "aria-label": "Objetivos" },
      ...dichos.map((o, i) => fila([h("small", {}, "Objetivo"), editable(/*id*/"objetivos", o, "pn-p-texto", "Objetivo", i)],
        /*tr*/`Quitar el objetivo «${o}»`, () => cambiar({ objetivos: f.objetivos.filter((_, j) => j !== i) }), `quitar-${i}`, "")),
      f.objetivos.length > OBJETIVOS_A_LA_VISTA ? h("li", {}, masObjetivos()) : null,
      ideas.length ? linea() : null,
      ...(V.ideas ? ideas.map(propuesto) : []));
  }

  // Al abrir las ideas quedan enteras a la vista.
  function verIdeas() {
    const ultima = [...V.cuerpo.querySelectorAll(".pn-objetivo")].pop();
    if (ultima) ultima.scrollIntoView({ block: "nearest" });
  }

  const masObjetivos = () => h("button", { class: "chip pn-pildora pn-mas", type: "button", "aria-expanded": String(V.todos), "data-f": /*id*/"mas",
    onclick: () => { V.todos = !V.todos; pintar(); if (V.todos) aLaVista(); } }, V.todos ? "Menos" : /*tr*/`${V.b.ficha.objetivos.length - OBJETIVOS_A_LA_VISTA} más`);

  // Lo que falta de la marca en el paso 4: se dice, y si falló se puede volver a pedir.
  function loQueFalta() {
    const m = V.b.marca;
    if (haciendo(m)) {
      const falta = !m.logo ? (personal() ? "El icono llega en cuanto esté. Si creas ya, se guarda en el proyecto."
        : "El logo llega en cuanto esté. Si creas ya, se guarda en el proyecto.")
        : !personal() && !m.web && m.piezas.some((x) => x.id === /*id*/"web" && x.estado === /*id*/"haciendo")
          ? "La página web llega en cuanto esté. Si creas ya, se guarda en el proyecto." : "Sigue en marcha lo que faltaba.";
      return [giro(falta)];
    }
    const ids = falladas(m).map((x) => x.id);
    if (m.sinWeb) ids.push(/*id*/"web");
    if (!ids.length) return [];
    // Una sola línea y un solo «Reintentar», falte lo que falte: la pantalla no crece.
    return [h("p", { class: "pn-error", role: "status" }, noSalio(m, ids), " ",
      h("button", { class: "pn-enlace", type: "button", "data-f": /*id*/"otra-vez", onclick: () => marcar(/*id*/"reintentar") }, "Reintentar"))];
  }

  function noSalio(m, ids) {
    if (ids.length === 1) {
      if (ids[0] === /*id*/"web") {
        if (m.sinWeb) return "Falta la página web.";
        return m.web ? "No me ha salido otra página; se queda la de antes." : "No me ha salido la página web.";
      }
      if (ids[0] !== /*id*/"logo") return "No me ha salido la letra.";
      if (m.logo) return "No me ha salido otro; se queda el de antes.";
      return personal() ? "No me ha salido el icono." : "No me ha salido el logo.";
    }
    const nombres = ids.map((id) => (id === /*id*/"web" ? /*tr*/"página web"
      : id !== /*id*/"logo" ? /*tr*/"letra" : personal() ? /*tr*/"icono" : /*tr*/"logo"));
    const ultimo = nombres.pop(), lista = /*tr*/`${nombres.join(", ")} y ${ultimo}`;
    return m.logo || m.web ? /*tr*/`No ha salido: ${lista}. Se queda lo de antes.` : /*tr*/`No ha salido: ${lista}.`;
  }

  // Paso 4: el logo, los colores, los objetivos y «Otra marca».
  const marcaHecha = () => [
    h("div", { class: "pn-cabecera" },
      h("div", { class: "pn-firma" }, logo(), editable(/*id*/"nombre", V.b.ficha.nombre || "", "pn-nombre", "Ponle un nombre")),
      V.b.ficha.propuesto ? h("p", { class: "pn-nota" }, "Nombre propuesto") : null),
    muestras(),
    vistaWeb(),
    objetivos(),
    ...loQueFalta(),
    V.b.noCaben.length ? h("p", { class: "pn-nota pn-no-caben", role: "status" }, /*tr*/`Caben ${V.b.ficha.objetivos.length} objetivos. No he apuntado: ${V.b.noCaben.join(" · ")}`) : null,
    h("div", { class: "pn-pildoras" },
      V.b.ficha.unidoA ? quitable(h("span", { class: "pn-p-texto" }, /*tr*/`Unido a ${V.b.ficha.unidoA.name}`), "Quitar la unión", () => cambiar({ unidoA: null }), "unido") : unir(),
      h("button", { class: "pn-enlace pn-otra", type: "button", "data-f": /*id*/"otra", disabled: haciendo(V.b.marca), onclick: () => marcar(/*id*/"otra") }, "Otra marca")),
    ...estado(),
  ];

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
      f.objetivos.length > OBJETIVOS_A_LA_VISTA ? masObjetivos() : null,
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

  // Sin nada que sacar, volver a leer lo mismo no sirve: se cuenta más en la caja.
  const reintentar = () => V.b.motivo === /*id*/"sin_datos" ? null : h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"reintentar", onclick: () => accion("/api/proyecto-nuevo/reintentar", {}) }, "Reintentar");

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
    const parado = !!b.falta || V.ocupado === /*id*/"crear" || !!b.porLeer || b.estado === "pensando";
    const nota = falta ? h("p", { class: "pn-nota", role: "status" }, falta) : null;
    const principal = (texto, alPulsar) => h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"crear", onclick: alPulsar, disabled: parado },
      V.ocupado === /*id*/"crear" ? "Creando…" : texto);
    if (b.marca) return [carpeta, error, nota, principal(/*tr*/"Crear proyecto", () => crear())];
    // Lo de su carpeta que sale hacia Claude se dice antes de pulsar.
    const sale = f.origen === /*id*/"empezado" && b.carpeta ? h("p", { class: "pn-nota pn-sale" }, "Si la carpeta ya tiene colores, Claude los recibe para hacer la marca.") : null;
    // En la misma fila que el principal: no le quita alto a lo contado.
    return [carpeta, sale, error, nota, h("div", { class: "pn-acciones" },
      h("button", { class: "pn-enlace pn-sin-logo", type: "button", "data-f": /*id*/"sin-logo", disabled: parado, onclick: () => crear() },
        personal() ? "Crear sin icono" : "Crear sin logo"),
      principal(personal() ? /*tr*/"Crear icono" : /*tr*/"Crear logo y marca", crearMarca))];
  }

  // Paso 3: nada que pulsar mientras va en hora; después, seguir; si algo falló, reintentarlo.
  function pieEspera() {
    const m = V.b.marca, mal = falladas(m), error = V.error ? h("p", { class: "pn-error", role: "alert" }, V.error) : null;
    const seguir = (clase, texto) => h("button", { class: `btn pn-crear ${clase}`, type: "button", "data-f": /*id*/"seguir", onclick: () => marcar(/*id*/"seguir") }, texto);
    if (haciendo(m)) return [error, m.seguirEn <= 0 ? seguir("pri", /*tr*/"Seguir") : null];
    const solo = mal.length === 1 ? mal[0].id : "";
    return [error,
      h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"reintentar-marca", onclick: () => marcar(/*id*/"reintentar") },
        solo === /*id*/"logo" ? (personal() ? /*tr*/"Reintentar el icono" : /*tr*/"Reintentar el logo")
          : solo === /*id*/"web" ? /*tr*/"Reintentar la página web" : /*tr*/"Reintentar"),
      seguir("pn-sin", /*tr*/"Seguir sin ello")];
  }

  // Los objetivos ocupan dos líneas si sobra sitio; si la pantalla tendría que desplazarse, una.
  function ajustarAlto() {
    V.cuerpo.classList.remove("pn-justo");
    const web = V.cuerpo.querySelector(".pn-web"), sobra = () => V.cuerpo.scrollHeight - V.cuerpo.clientHeight;
    if (web) { web.style.height = ""; web.hidden = false; }
    if (sobra() > 1) V.cuerpo.classList.add("pn-justo");
    // La vista previa encoge antes que quitar lo demás.
    if (web && sobra() > 1) web.style.height = `${Math.max(WEB_MIN, web.offsetHeight - sobra())}px`;
    // Con algo que no ha salido y sin sitio ni así, se quita ella: «Reintentar» no se queda bajo la caja.
    if (web && sobra() > 1 && V.cuerpo.querySelector(".pn-error")) web.hidden = true;
  }

  // Al abrir el resto de objetivos, las opciones de la pregunta no se quedan bajo la caja.
  function aLaVista() {
    const q = V.cuerpo.querySelector(".pn-opciones") || V.cuerpo.querySelector(".pn-siguiente") || V.cuerpo.querySelector(".pn-mas");
    if (q) q.scrollIntoView({ block: "nearest" });
  }

  // El marco de la página web no se saca del documento al repintar: sacarlo la vuelve a pedir.
  function ponerDentro(partes) {
    const hijos = partes.flat(Infinity).filter(Boolean);
    let dentro = V.cuerpo.querySelector(":scope > .pn-dentro");
    if (!dentro) { dentro = h("div", { class: "pn-dentro" }); poner(V.cuerpo, dentro); }
    const fija = V.web && V.web.parentNode === dentro && hijos.includes(V.web) ? V.web : null;
    if (!fija) { poner(dentro, ...hijos); return; }
    for (const n of [...dentro.childNodes]) if (n !== fija) n.remove();
    const sitio = hijos.indexOf(fija);
    fija.before(...hijos.slice(0, sitio));
    fija.after(...hijos.slice(sitio + 1));
  }

  function pintar() {
    if (!V) return;
    const b = V.b;
    // Lo que queda para poder seguir cambia en cada consulta: solo importa si ya se puede.
    const visto = b && b.marca ? { ...b, marca: { ...b.marca, seguirEn: b.marca.seguirEn <= 0 } } : b;
    const firma = JSON.stringify([V.cargado, visto, V.error, V.editando, V.ocupado, V.confirmar, V.proyectos, V.todos, V.ideas, V.hecho]);
    if (V.hoja) { pintarHoja(); return; }
    if (firma === V.firma) return;
    V.firma = firma;
    const activo = document.activeElement, clave = activo && V.nodo.contains(activo) ? activo.getAttribute("data-f") : null;
    const en = paso(b);
    V.nodo.dataset.paso = String(en);
    V.descarte.hidden = !b;
    V.descarte.textContent = V.confirmar ? "¿Descartar? Sí" : "Descartar";
    if (!V.editando || !V.cuerpo.querySelector(".pn-editar")) {
      ponerDentro((V.hecho ? creadoAMedias() : !V.cargado && !V.error ? [giro("Cargando…")] : en === 4 ? marcaHecha() : en === 3 ? creando() : en === 2 ? marcaEmpezada() : pregunta()));
    }
    V.compositor.form.hidden = !!V.hecho;
    poner(V.bajo, ...(!V.hecho && en === 3 ? pieEspera() : pie()));
    const foco = clave && V.nodo.querySelector(`[data-f="${clave}"]`);
    if (foco) foco.focus({ preventScroll: true });
    V.compositor.ajustar(); // y con ella, el alto de lo de arriba
  }

  // --- la carpeta, con el explorador de la bienvenida (SB-74) ----------------------------------

  // `para`: «carpeta» (la del proyecto ya empezado) o «madre» (dónde se crea uno de cero).
  function abrirHoja(para) {
    const panel = h("div", { class: "pn-hoja" });
    V.hoja = { para, panel, lista: null, error: "", ruta: "", escribir: false };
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
      Object.assign(mia, { lista: r, error: "", ruta: "", escribir: false });
    } catch (e) {
      if (!V || V.hoja !== mia) return;
      mia.error = motivoDe(e);
    }
    pintarHoja(true);
  }

  // Escribir la ruta, plegado como en la bienvenida.
  function escribirRuta(s, escrita) {
    const d = h("details", { class: "bv-otra", open: s.escribir }, h("summary", { "data-f": /*id*/"escribir" }, "Escribir dónde está"),
      h("form", { class: "pn-escrita", onsubmit: (ev) => { ev.preventDefault(); if (s.ruta.trim()) usar(s.ruta.trim()); } }, escrita, h("button", { class: "btn", type: "submit" }, "Usar esta carpeta")));
    d.addEventListener("toggle", () => { s.escribir = d.open; });
    return d;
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
    const escrita = h("input", { class: "bv-ruta", type: "text", placeholder: "~/proyectos/mi-web", "aria-label": "Dónde está la carpeta", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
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
      escribirRuta(s, escrita),
      c && (madre || (c.arriba !== null && c.elegible && !c.scope))
        ? h("button", { class: "btn pri pn-crear", type: "button", "data-f": /*id*/"usar-esta", onclick: () => usar(c.ruta) }, /*tr*/`Usar ${c.corta}`) : null);
    if (nuevo) { const v = s.panel.querySelector('[data-f="volver"]'); if (v) v.focus(); }
  }

  // --- la tarjeta del proyecto recién creado, en su conversación aún vacía --------------------------

  // Devuelve su nodo, o null si el proyecto no se creó hablando. `alEmpezar(mensaje)` lo envía y decide cuándo el botón
  // vuelve a valer; `alContar()` lleva a la caja de escribir. Si la marca sigue en marcha, se completa sola al llegar.
  const CADA_MS = 4000, VECES = 45;
  async function tarjeta(id, { alEmpezar, alContar }) {
    const ruta = `/api/proyecto-nuevo/tarjeta/${encodeURIComponent(id)}`;
    let t = (await pedir(ruta)).recien, quedan = VECES;
    if (!t) return null;
    const marca = h("div", { class: "pn-t-marca" }), espera = h("p", { class: "pn-nota", role: "status" });
    const objetivo = h("p", { class: "pn-t-objetivo" });
    const empezar = h("button", { class: "btn pri pn-crear", type: "button", onclick: () => {
      empezar.disabled = true;
      alEmpezar(t.objetivo
        ? /*tr*/`Empecemos por este objetivo: «${t.objetivo}». Dime cuál es el primer paso y ponte con él.`
        : /*tr*/"Empecemos. Con lo que ya sabes de este proyecto, dime cuál es el primer paso y ponte con él.");
    } }, "Empezar por aquí");
    const nodo = h("section", { class: "pn-tarjeta", "aria-label": t.name }, marca,
      objetivo, espera, empezar, h("button", { class: "pn-enlace", type: "button", onclick: alContar }, "Prefiero contarlo yo"));
    let firma = "";
    const ponerMarca = () => {
      objetivo.textContent = t.objetivo ? /*tr*/`Objetivo: ${t.objetivo}` : ""; // el que se ve es el que se envía
      objetivo.hidden = !t.objetivo;
      espera.textContent = t.esperando && quedan > 0 ? "Claude sigue con la marca: saldrá aquí." : "";
      espera.hidden = !espera.textContent;
      const nueva = JSON.stringify([t.logo, t.web]);
      if (nueva === firma) return; // el marco no se recarga sin motivo
      firma = nueva;
      marca.replaceChildren(...[
        h("div", { class: "pn-firma" }, t.logo ? h("img", { class: "pn-logo", src: t.logo, alt: "Logo del proyecto" }) : null, h("h1", {}, t.name)),
        t.web ? cajaWeb(t.web) : null].filter(Boolean));
    };
    const seguir = () => setTimeout(async () => {
      if (!nodo.isConnected) return;
      quedan -= 1;
      if (!document.hidden) t = (await pedir(ruta).catch(() => null) || {}).recien || t;
      ponerMarca();
      if (t.esperando && quedan > 0) seguir();
    }, CADA_MS);
    ponerMarca();
    if (t.esperando) seguir();
    return nodo;
  }

  window.SBPN = { abrir, reanudar, comoEntrar, tarjeta };
})();
