"use strict";
// Ajustes › «Solo la carpeta del proyecto»: encierra a Claude en la carpeta del chat, sin terminal
// (solo_carpeta.py). Apagado / Encendido en un grupo de botones (`.seg`); un clic guarda. textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, error: "", guardando: false, aviso: null, sinRuta: false };
  const nodo = h("section", { class: "pm", "aria-label": "Solo la carpeta del proyecto" });

  function pintar() {
    const cabeza = [h("h2", {}, "Solo la carpeta del proyecto"),
      h("p", { class: "pm-sub" }, "Encendido, Claude trabaja solo en la carpeta del proyecto: puede leer lo que adjuntes y buscar en la web, pero no usa la terminal ni corren las tareas automáticas.")];
    if (!S.datos) {
      poner(nodo, ...cabeza, S.error
        ? h("div", { class: "aj-error" }, h("p", {}, S.error), h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; cargar(); } }, "Reintentar"))
        : h("div", { class: "loading local" }, "Cargando…"));
      return;
    }
    const activo = S.datos.activo;
    poner(nodo, ...cabeza,
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Solo la carpeta del proyecto" },
        ...[[false, "Apagado"], [true, "Encendido"]].map(([valor, texto]) => h("button", {
          type: "button", role: "radio", class: valor === activo ? "on" : "", "aria-checked": String(valor === activo),
          disabled: S.guardando, onclick: () => elegir(valor),
        }, texto))),
      h("p", { class: "pm-nota" }, activo
        ? "Vale desde la siguiente respuesta; lo que ya está en marcha acaba como empezó. Tampoco usa git, el tablero, conectores ni plugins, y Codex y OpenCode no contestan."
        : "Ahora Claude puede leer archivos de tu equipo y ejecutar programas sin preguntarte cada vez."),
      S.aviso ? h("p", { class: `pm-aviso ${S.aviso.tono}`, role: "status" }, S.aviso.texto) : null);
  }

  async function elegir(activo) {
    if (S.guardando || !S.datos || activo === S.datos.activo) return;
    S.guardando = true; S.aviso = null; pintar();
    try {
      S.datos = await api("/api/solo-carpeta", { metodo: "PUT", cuerpo: { activo } });
      S.aviso = { texto: "Guardado.", tono: "ok" };
      window.dispatchEvent(new Event("sbn:solo-carpeta"));
    } catch (e) {
      S.aviso = { texto: e.status === 0 ? "Sin conexión con el PC." : e.message || "No se pudo guardar.", tono: "mal" };
    }
    S.guardando = false;
    pintar();
  }

  async function cargar() {
    try { S.datos = await api("/api/solo-carpeta"); S.error = ""; }
    catch (e) {
      if (e.status === 404) { S.sinRuta = true; nodo.hidden = true; return; } // un núcleo sin esta ruta: no sale
      if (!S.datos) S.error = e.status === 0 ? "Sin conexión con el PC." : "No se pudo leer el ajuste.";
    }
    pintar();
  }

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      if (!nodo.isConnected) SBAJ.nodo.append(nodo);
      pintar();
      if (!S.sinRuta) cargar();
    };
  }
})();
