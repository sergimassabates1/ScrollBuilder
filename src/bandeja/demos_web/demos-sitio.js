"use strict";
// Dónde corren las demos: este equipo, un servidor del usuario o un servicio externo. Es una sola elección
// que se ofrece en tres sitios: el primer uso (se puede saltar), la vista Demos y Ajustes → Demos.
// Se carga al entrar; la vista (demos.js), al abrirla. Todo texto con textContent (CSP).
(function () {
  const { api, h, poner } = BandejaExt;
  const SITIOS = [
    { id: "local", nombre: "Este equipo", corto: "En este equipo", detalle: "Gratis y privado. Solo se abre en el ordenador donde está Scroll Builder, no en el móvil" },
    { id: "servidor", nombre: "Mi servidor", corto: "En tu servidor", detalle: "Un VPS u otro ordenador tuyo, por SSH. Se abre desde donde quieras." },
    { id: "externo", nombre: "Un servicio externo", corto: "En un servicio externo", detalle: "Vercel, Netlify, Fly… Publicada siempre, sin gastar tu equipo." },
  ];
  const sitio = (id) => SITIOS.find((s) => s.id === id) || null;
  const S = { conf: null, error: "" };
  const oyentes = new Set(); // quien enseña la elección se entera de los cambios
  const avisar = () => oyentes.forEach((f) => { try { f(S.conf); } catch (e) { console.error("bandeja: demos", e); } });
  const fallo = (e, texto) => (e.status === 0 ? "Sin conexión con tu ordenador." : e.message || texto);

  async function cargar() {
    try { S.conf = await api("/api/demos-sitio"); S.error = ""; }
    catch (e) { S.error = fallo(e, "No se pudo leer dónde corren tus demos."); }
    avisar();
    return S.conf;
  }
  async function guardar(cambios) {
    S.conf = await api("/api/demos-sitio", { metodo: "PUT", cuerpo: cambios });
    S.error = "";
    avisar();
  }

  // La elección completa: tres filas y, en «Mi servidor», el campo con su comprobación.
  function elector({ alElegir, alMover } = {}) {
    const E = { abierto: false, ocupado: false, aviso: null };
    const lista = h("div", { class: "dmo-sitios", role: "radiogroup", "aria-label": "Dónde corren tus demos" });
    const aviso = h("p", { class: "dmo-aviso", role: "status" });
    const campo = h("input", { class: "dmo-in", type: "text", placeholder: "usuario@servidor.ejemplo.com", "aria-label": "Tu servidor", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
    const boton = h("button", { class: "btn pri", type: "submit" }, "Guardar y comprobar");
    const form = h("form", { class: "dmo-servidor" }, h("p", {}, "Escríbelo como en tu terminal, o su alias de SSH. Se usa tu clave de siempre: Scroll Builder no guarda ninguna."),
      h("div", { class: "dmo-campo" }, campo, boton));
    const nodo = h("div", { class: "dmo-elector" }, lista, form, aviso);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      await hacer("Entrando en tu servidor… (unos segundos)", async () => {
        await guardar({ sitio: "servidor", servidor: campo.value });
        await api("/api/demos-sitio/probar", { metodo: "POST" });
        E.abierto = false;
        return "Tu servidor responde. Las demos correrán ahí.";
      }, "servidor");
    });
    async function hacer(espera, fn, id) {
      if (E.ocupado) return;
      E.ocupado = true; E.aviso = { texto: espera }; pintar();
      try { E.aviso = { texto: await fn() }; if (id && alElegir) alElegir(id); }
      catch (e) { E.aviso = { texto: fallo(e, "No se pudo guardar."), mal: true }; }
      E.ocupado = false; pintar();
    }
    // `confirma`: con clic, Intro o espacio. Con las flechas la elección se mueve (y se guarda), pero no se da
    // por cerrada: ni se quita la pregunta ni se le pide nada a Claude hasta confirmar.
    function elegir(id, confirma = true) {
      if (E.ocupado) return;
      if (id === "servidor") { E.abierto = true; E.aviso = null; campo.value = (S.conf && S.conf.servidor) || ""; pintar(); if (confirma) campo.focus(); return; }
      E.abierto = false;
      hacer("Guardando…", async () => { await guardar({ sitio: id }); return `Listo: ${sitio(id).corto.toLowerCase()}.`; }, confirma ? id : null);
    }
    // Volver al sitio que había: primero acaba el guardado de la flecha, que si no llegaría después.
    async function restaurar(id) {
      while (E.ocupado) await new Promise((r) => setTimeout(r, 50));
      if (S.conf && S.conf.sitio !== id) await hacer("Guardando…", async () => { await guardar({ sitio: id }); return ""; }, null);
    }
    lista.addEventListener("keydown", (ev) => {
      const paso = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[ev.key];
      const i = [...lista.children].indexOf(ev.target);
      if (!paso || i < 0) return;
      ev.preventDefault();
      if (E.ocupado) return;
      const j = (i + paso + SITIOS.length) % SITIOS.length;
      lista.children[j].focus();
      if (alMover) alMover();
      elegir(SITIOS[j].id, false);
    });
    function pintar() {
      const actual = E.abierto ? "servidor" : S.conf && S.conf.sitio;
      const conFoco = [...lista.children].indexOf(document.activeElement);
      const parada = Math.max(0, SITIOS.findIndex((s) => s.id === actual)); // con Tab se entra por la elegida
      // `aria-disabled` y no `disabled`: un botón desactivado suelta el foco.
      poner(lista, ...SITIOS.map((s, i) => h("button", { type: "button", role: "radio", class: `dmo-sitio${s.id === actual ? " on" : ""}`, "aria-checked": String(s.id === actual), "aria-disabled": String(E.ocupado), tabindex: i === parada ? "0" : "-1", "data-foco": `sitio:${s.id}`, onclick: () => elegir(s.id) },
        h("span", { class: "dmo-radio", "aria-hidden": "true" }),
        h("span", { class: "dmo-sitio-t" }, h("b", {}, s.nombre), h("small", {}, s.id === "servidor" && S.conf && S.conf.servidor ? `${s.detalle} Ahora: ${S.conf.servidor}` : s.detalle)))));
      if (conFoco >= 0) lista.children[conFoco].focus({ preventScroll: true });
      form.hidden = !E.abierto;
      boton.disabled = E.ocupado;
      aviso.hidden = !E.aviso && !S.error;
      aviso.classList.toggle("mal", !!((E.aviso && E.aviso.mal) || (!E.aviso && S.error)));
      aviso.textContent = E.aviso ? E.aviso.texto : S.error;
    }
    oyentes.add(pintar);
    pintar();
    return { nodo, abrirServidor: () => elegir("servidor"), restaurar, cerrar: () => { E.abierto = false; E.aviso = null; pintar(); } };
  }

  // --- Ajustes → Demos --------------------------------------------------------------------------------
  const enAjustes = elector();
  const ajustes = h("div", { class: "aj dmo-aj" },
    h("div", { class: "dmo-cab" }, h("h2", {}, "Demos"), h("p", {}, "Dónde corren las demos de tus proyectos. Cada proyecto puede tener otro sitio, desde Demos.")),
    enAjustes.nodo,
    h("button", { class: "btn", type: "button", onclick: () => BandejaExt.irA("demo") }, "Ver mis demos"));
  if (window.SBAJ && window.SBAJ.anadir) window.SBAJ.anadir({ id: "demos", nombre: "Demos", nodo: ajustes, montar: () => { if (!S.conf) cargar(); } });
  function irAjustes(servidor) {
    if (window.SBAJ) window.SBAJ.ir("demos");
    BandejaExt.irA("ajustes");
    if (servidor) enAjustes.abrirServidor();
  }

  // --- primer uso -------------------------------------------------------------------------------------
  let guardando = "", errorPaso = "";
  async function elegirEnPaso(id) {
    if (guardando) return;
    if (id === "servidor") { irAjustes(true); return; } // necesita escribir y comprobar: con sitio de sobra
    guardando = id; errorPaso = ""; BandejaExt.repintarPrimeros();
    try { await guardar({ sitio: id }); } catch (e) { errorPaso = fallo(e, "No se pudo guardar."); }
    guardando = ""; BandejaExt.repintarPrimeros();
  }
  if (BandejaExt.primerPaso) {
    BandejaExt.primerPaso({
      id: "demos", titulo: "Elige dónde corren tus demos",
      listo: () => !!S.conf, // hasta saberlo, el paso no sale
      hecho: () => !!(S.conf && S.conf.sitio),
      cuerpo: () => (S.conf && S.conf.sitio
        ? [h("p", {}, /*tr*/`${sitio(S.conf.sitio).corto}. Se cambia en Ajustes → Demos.`)]
        : [h("p", {}, "Para enseñar lo que haces con un botón. Lo puedes cambiar cuando quieras."),
          h("div", { class: "dmo-chips" }, ...SITIOS.map((s) => h("button", { class: "btn", type: "button", title: s.detalle, disabled: !!guardando, onclick: () => elegirEnPaso(s.id) }, s.nombre))),
          errorPaso ? h("p", { role: "alert" }, errorPaso) : null]),
    });
    oyentes.add(() => BandejaExt.repintarPrimeros());
  }

  // Lo que usa la vista y otras extensiones: `panel(id, {montar(donde, fila)})` añade un bloque al detalle de una demo propia.
  const paneles = new Map();
  window.SBDEMOS = { SITIOS, sitio, elector, conf: () => S.conf, cargar, alCambiar: (f) => oyentes.add(f), paneles, panel: (id, def) => paneles.set(id, def) };
  cargar();
})();
