"use strict";
// La pantalla de la llamada: el botón «Llamar» (encima del Mazo y en la cabecera de una conversación), el selector del
// modelo de voz y la carga de la llamada en directo (llamada-live.js, que pinta la hoja) y de sus herramientas
// (llamada-live-herramientas.js). Otros motores de llamada se apuntan a `window.SBLLLIVE_EXT` con
// `live.motores({id, llamar(), colgar(), cerrar(), fase()})`: mientras uno dura, el botón dice «En llamada».
(function () {
  const { h, api } = BandejaExt;
  const NS = "http://www.w3.org/2000/svg";
  const AQUI = document.currentScript && document.currentScript.src;
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const botones = new Set();
  const live = () => window.SBLLLIVE;
  const enDirecto = () => !!(live() && live().activa && live().activa());
  const motores = () => (live() && live().motores ? live().motores() : []);
  // «reposo», «fin» y «error» no ocupan la llamada; con los dos últimos su hoja sigue a la vista y se puede volver a llamar.
  const fases = () => motores().map((m) => m.fase()).filter((f) => f !== "reposo");
  const terminada = (f) => f === "fin" || f === "error";
  const enLlamada = () => enDirecto() || fases().length > 0;
  const ocupada = () => enDirecto() || (fases().length > 0 && !fases().some(terminada));

  function icono(trazos) {
    const s = document.createElementNS(NS, "svg");
    for (const [k, v] of [["viewBox", "0 0 24 24"], ["width", "15"], ["height", "15"], ["aria-hidden", "true"], ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "1.7"], ["stroke-linecap", "round"], ["stroke-linejoin", "round"]]) s.setAttribute(k, v);
    for (const d of trazos) { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.append(p); }
    return s;
  }
  const telefono = () => icono(["M6.6 4h2.6l1.4 3.6-1.8 1.2a10 10 0 0 0 5.4 5.4l1.2-1.8 3.6 1.4v2.6A2.2 2.2 0 0 1 16.8 18.6 13.8 13.8 0 0 1 5.4 7.2 2.2 2.2 0 0 1 6.6 4z"]);

  // --- el modelo de voz, junto a «Llamar» -----------------------------------------------------------------------
  // Los da el núcleo (`proveedores("llamada")`). Se recuerda en el dispositivo (llamada-live.js lo lee al llamar) y
  // todos los selectores abiertos se mantienen iguales.
  const CLAVES_MODELO = ["sb.llamada.modelo", "bandeja.llamada.modelo"]; // la primera es su nombre anterior, y manda
  const selectores = new Set();
  let modelos = [];
  const guardado = () => { try { return CLAVES_MODELO.map((k) => localStorage.getItem(k)).find((v) => v !== null && v !== undefined) || ""; } catch (_) { return ""; } };
  const elegido = () => (modelos.some((m) => m.id === guardado()) ? guardado() : (modelos[0] && modelos[0].id) || "");
  const recordar = (id) => {
    for (const k of CLAVES_MODELO) { try { localStorage.setItem(k, id); } catch (_) { /* sin almacenamiento: vale hasta recargar */ } }
  };
  function llenarSelector(sel) {
    sel.replaceChildren(...modelos.map((m) => h("option", { value: m.id }, m.nombre)));
    sel.value = elegido();
    sel.hidden = !modelos.length;
  }
  function cargarModelos() {
    return api("/api/llamada/motores").then((r) => {
      modelos = Array.isArray(r) ? r : [];
      for (const s of selectores) llenarSelector(s);
    }).catch((e) => console.error("llamada: no se pudieron leer los modelos de voz", e));
  }
  function selectorModelo() {
    const sel = h("select", { class: "ll-modelo", "aria-label": "Modelo de voz de la llamada", title: "Modelo de voz de la llamada" });
    llenarSelector(sel);
    sel.addEventListener("change", () => {
      recordar(sel.value);
      for (const o of selectores) { if (o.isConnected) o.value = sel.value; else selectores.delete(o); }
    });
    selectores.add(sel);
    if (!modelos.length) cargarModelos();
    return sel;
  }

  // --- el botón «Llamar» (el Mazo lo monta encima de sus tarjetas) ----------------------------------------------
  function boton(clase, rotulo, alPulsar) {
    const b = h("button", { class: clase, type: "button", title: rotulo.titulo || null, "aria-label": rotulo.etiqueta });
    const poner = () => {
      const dentro = enLlamada();
      b.disabled = ocupada();
      b.classList.toggle("en-llamada", dentro);
      b.replaceChildren(telefono(), h("span", {}, dentro ? "En llamada" : "Llamar"));
    };
    b.addEventListener("click", alPulsar);
    b.actualizar = poner; poner();
    botones.add(b);
    return b;
  }
  function montarBoton(caja) {
    if (!caja) return null;
    const b = boton("btn ll-llamar", { etiqueta: "Llamar a Scroll Builder y resolver el Feed hablando" }, () => llamar());
    caja.append(b, selectorModelo());
    return b;
  }
  const actualizarBotones = () => { for (const b of botones) { if (b.isConnected) b.actualizar(); else botones.delete(b); } };

  // El gesto del botón desbloquea el audio (iOS no deja sonar nada antes): contexto Web Audio en marcha, un silencio de
  // un instante y la voz del navegador despertada con un texto vacío.
  let ctx = null;
  function desbloquearAudio() {
    try {
      if (!ctx && AudioCtx) ctx = new AudioCtx();
      if (ctx) {
        if (ctx.state === "suspended") ctx.resume().catch(() => null);
        const s = ctx.createBufferSource();
        s.buffer = ctx.createBuffer(1, 1, 22050);
        s.connect(ctx.destination);
        s.start(0);
      }
    } catch (_) { /* sin Web Audio: solo la voz del navegador */ }
    try { if (window.speechSynthesis) { const u = new SpeechSynthesisUtterance(""); u.volume = 0; speechSynthesis.speak(u); } } catch (_) { /* nada */ }
  }

  function avisar(texto) {
    if (BandejaExt.avisoBreve) BandejaExt.avisoBreve(texto); // el breve no lo borra la respuesta de otra petición
  }
  const CARGANDO = "La llamada todavía no ha cargado: prueba otra vez en unos segundos.";

  // Antes de una llamada nueva: la hoja de otra ya terminada no se queda debajo.
  function preparar() {
    if (ocupada()) return false;
    desbloquearAudio(); // antes de cualquier await: el gesto del toque se pierde después
    if (modelos.length) recordar(elegido()); // se llama con el que enseña el selector, aunque nunca se haya tocado
    for (const m of motores()) m.cerrar();
    return true;
  }

  async function llamar() {
    if (!preparar()) return;
    let tomada = false;
    try { tomada = !!live() && await live().llamar(); }
    catch (e) { console.error("llamada: en directo", e); }
    if (!tomada) avisar(live() ? "Para llamar, pon la clave de tu modelo de voz en Ajustes › Integraciones." : CARGANDO);
    actualizarBotones();
  }

  window.addEventListener("sb-llamada-live-estado", actualizarBotones);

  // --- la llamada desde una conversación: el botón va en la cabecera del chat y la voz nace con su contexto ----
  // El servidor le da a la voz el título y lo último de esa conversación, y lo que se encargue por voz se escribe en ella.
  // Sin modelo en directo (sin clave) no hay llamada con contexto, y se avisa.
  const sesionAbierta = () => { const c = window.SBN && window.SBN.conversacion && window.SBN.conversacion(); return c && c !== "+" ? String(c) : null; };
  async function llamarDesdeChat() {
    const sesion = sesionAbierta();
    if (!sesion || !preparar()) return;
    let tomada = false;
    if (live()) {
      const scope = window.SBN && window.SBN.scopeChat ? window.SBN.scopeChat() : null;
      try { tomada = await live().llamar({ sesion, scope: scope || "" }); }
      catch (e) { console.error("llamada: desde la conversación", e); }
    }
    if (!tomada) avisar(live() ? "La llamada desde una conversación necesita la clave de Gemini (Ajustes › Integraciones)." : CARGANDO);
    actualizarBotones();
  }
  function montarBotonChat(cab) {
    cab.append(boton("btn sm ll-llamar ll-chat", { titulo: "Llamar hablando de esta conversación", etiqueta: "Llamar hablando de esta conversación" }, llamarDesdeChat), selectorModelo());
  }
  // La cabecera del chat se repinta entera al abrir otra conversación: se vuelve a poner el botón (y se quita si ya no hay una abierta).
  let pendiente = false;
  function ponerBotonesChat() {
    pendiente = false;
    const hay = !!sesionAbierta();
    for (const cab of document.querySelectorAll(".c-cab")) {
      const b = cab.querySelector(".ll-chat");
      if (b && !hay) { b.nextElementSibling?.classList.contains("ll-modelo") && b.nextElementSibling.remove(); b.remove(); }
      else if (!b && hay) montarBotonChat(cab);
    }
  }
  new MutationObserver(() => { if (!pendiente) { pendiente = true; requestAnimationFrame(ponerBotonesChat); } })
    .observe(document.body, { childList: true, subtree: true });
  ponerBotonesChat();

  window.SBLLAMADA = {
    montarBoton,
    llamar: () => llamar(),
    colgar: () => { if (live()) live().colgar(); for (const m of motores()) m.colgar(); },
    estado: () => (live() ? live().estado() : { fase: "reposo" }),
  };

  // La llamada en directo y las herramientas de la voz que mueven la pantalla, con la misma `?v=` que este script.
  for (const [nombre, falta] of [["llamada-live.js", !window.SBLLLIVE], ["llamada-live-herramientas.js", !window.SBLLLIVE_HERR]]) {
    if (!falta) continue;
    const el = document.createElement("script");
    el.src = AQUI ? AQUI.replace(/llamada\.js(\?.*)?$/, (_m, q) => nombre + (q || "")) : `/ext/llamada/${nombre}`;
    el.addEventListener("error", () => console.error(`llamada: no se pudo cargar ${nombre}`));
    document.head.append(el);
  }
  window.dispatchEvent(new Event("sb-llamada-lista"));
})();
