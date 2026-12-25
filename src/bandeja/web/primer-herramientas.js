"use strict";
// «Elige tus herramientas», un paso de «Empieza por aquí»: agente de código, idioma, voz, imágenes y Gmail.
// Cada fila dice lo que hay puesto y lleva a donde se cambia después (Ajustes o Integraciones); solo el idioma se
// elige aquí mismo. Nada obliga: «Me vale así» lo da por hecho y «Saltar este paso» lo quita. textContent siempre.
(function () {
  const { api, h } = window.SBN;
  const LISTO = "sb.primeros.listo.herramientas", ABRIR = "sb.primeros.abrir";
  const leer = (almacen, k) => { try { return window[almacen].getItem(k); } catch (_) { return null; } };
  const escribir = (almacen, k, v) => { try { if (v === null) window[almacen].removeItem(k); else window[almacen].setItem(k, v); } catch (_) { /* sin almacenamiento */ } };
  const SIN_ELEGIR = "Sin elegir";
  const E = { modelos: null, voz: null, cuando: 0, salidas: 0, pidiendo: false, fallo: "" };
  // Filas que ponen las extensiones (`window.SBHERR.anadir({leer(), filas()})`): el núcleo no llama a sus rutas.
  const extras = [];

  // Lo que una ruta no sirve (una extensión apagada da 404) se queda sin fila, sin avisos.
  const pedir = (ruta) => api(ruta).catch((e) => (e && e.status === 404 ? false : null));
  // Se vuelve a mirar al repintar si ha pasado un rato: la persona puede venir de cambiarlo en Ajustes.
  function mirar() {
    if (E.pidiendo || Date.now() - E.cuando < 5000) return;
    // Ya leído una vez, solo con el chat delante: un repintado mientras se cambia algo en Ajustes guardaría lo viejo.
    if (E.modelos && window.SBT && window.SBT.vista() !== "chat") return;
    E.pidiendo = true;
    const salidas = E.salidas;
    const antes = JSON.stringify(filas());
    Promise.all([pedir("/api/modelos"), pedir("/api/voz/config"), ...extras.map((x) => x.leer())]).then(([m, v]) => {
      Object.assign(E, { modelos: m === null ? E.modelos : m, voz: v === null ? E.voz : v, cuando: salidas === E.salidas ? Date.now() : 0, pidiendo: false });
      if (JSON.stringify(filas()) !== antes) window.BandejaExt.repintarPrimeros();
    });
  }

  function ajustes(seccion) {
    if (window.SBAJ) window.SBAJ.ir(seccion);
    window.BandejaExt.irA("ajustes");
  }
  // El proveedor con el que arrancan las conversaciones: `proveedor/modelo` es de OpenCode o Codex; sin barra, Claude.
  function agente() {
    const ref = ((E.modelos.orden || {}).conversacion || [])[0] || "";
    const prov = ref.includes("/") ? ref.split("/")[0] : "claude";
    return { claude: "Claude", codex: "Codex", opencode: "OpenCode Zen", "opencode-go": "OpenCode Go", atomic: "Atomic", ollama: "Ollama" }[prov] || prov;
  }
  function dictado() {
    const p = (E.voz.opciones || []).find((o) => o.activo);
    if (!p) return SIN_ELEGIR;
    return p.tipo === "local" ? "En este equipo" : p.nombre;
  }

  // [{id, nombre, valor, accion, ir}]: las filas que se pueden enseñar ahora mismo.
  function filas() {
    const out = [];
    if (E.modelos) out.push({ id: "agente", nombre: "Agente", valor: agente(), accion: "Cambiar", ir: () => ajustes("modelos") });
    out.push({ id: "idioma", nombre: "Idioma" });
    if (E.voz) out.push({ id: "voz", nombre: "Voz", valor: dictado(), accion: dictado() === SIN_ELEGIR ? "Elegir" : "Cambiar", ir: () => ajustes("voz") });
    for (const x of extras) out.push(...x.filas());
    return out;
  }

  async function cambiarIdioma(id) {
    E.fallo = "";
    try {
      await api("/api/idioma", { metodo: "POST", cuerpo: { idioma: id } });
      escribir("sessionStorage", ABRIR, "herramientas"); // al volver a cargar, el paso sigue abierto
      location.reload();
    } catch (e) {
      // Lo que explica el servidor, o una frase: nunca «error 500».
      const dicho = e && e.status < 500 && e.body && e.body.error;
      E.fallo = dicho || "No se pudo cambiar el idioma.";
      window.BandejaExt.repintarPrimeros();
    }
  }
  function idiomas() {
    const actual = document.documentElement.lang === "en" ? "en" : "es";
    return h("span", { class: "pu-v pu-idiomas seg" }, ...[["es", "Español"], ["en", "English"]].map(([id, texto]) =>
      h("button", { class: id === actual ? "on" : "", type: "button", lang: id, "aria-pressed": String(id === actual), onclick: () => { if (id !== actual) cambiarIdioma(id); } }, texto)));
  }

  // Se va a cambiarlo: lo leído deja de valer, para que al volver salga lo elegido.
  const salir = (f) => { E.cuando = 0; E.salidas += 1; f.ir(); };

  function fila(f) {
    return h("li", { class: "pu-eleccion", "data-eleccion": f.id },
      h("span", { class: "pu-k" }, f.nombre),
      f.id === "idioma" ? idiomas() : h("span", { class: "pu-v" }, f.valor),
      f.accion ? h("button", { class: "tlink pu-enlace", type: "button", "aria-label": `${f.accion}: ${f.nombre}`, onclick: () => salir(f) }, f.accion) : null);
  }

  window.SBHERR = { anadir(def) { extras.push(def); def.leer().then(() => window.BandejaExt.repintarPrimeros()); } };

  window.BandejaExt.primerPaso({
    id: "herramientas", antesDe: "github", titulo: "Elige tus herramientas",
    listo: () => true,
    hecho: () => leer("localStorage", LISTO) === "1",
    cuerpo: () => {
      mirar();
      return [h("ul", { class: "pu-elecciones" }, ...filas().map(fila)),
        E.fallo ? h("p", { role: "alert" }, E.fallo) : null,
        leer("localStorage", LISTO) === "1" ? h("p", {}, "Todo se cambia después en Ajustes e Integraciones.")
          : h("div", { class: "pu-acciones" }, h("button", { class: "btn pri", type: "button", onclick: () => { escribir("localStorage", LISTO, "1"); window.BandejaExt.seguirPrimeros(); } }, "Me vale así"))];
    },
  });
  if (leer("sessionStorage", ABRIR)) {
    window.BandejaExt.abrirPrimero(leer("sessionStorage", ABRIR), leer("localStorage", LISTO) === "1");
    escribir("sessionStorage", ABRIR, null);
  }
})();
