"use strict";
// Ajustes › «Respuestas más cortas»: el interruptor de la regla de brevedad que se añade al system prompt de
// las conversaciones (no de las tareas automáticas). Cuatro modos en un grupo de botones (`.seg`); un clic guarda. Cuelga
// debajo de los bloques de modelos (como ajustes-permisos.js). textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, error: "", guardando: false, aviso: null };
  const nodo = h("section", { class: "pm", "aria-label": "Respuestas más cortas" });

  function pintar() {
    const cabeza = [h("h2", {}, "Respuestas más cortas"),
      h("p", { class: "pm-sub" }, "Una regla breve que se añade a tus conversaciones nuevas y a la siguiente respuesta de las que ya tienes abiertas. No toca las tareas automáticas. Pídele «amplía» a Claude cuando quieras más detalle.")];
    if (!S.datos) {
      poner(nodo, ...cabeza, S.error
        ? h("div", { class: "aj-error" }, h("p", {}, S.error), h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; cargar(); } }, "Reintentar"))
        : h("div", { class: "loading local" }, "Cargando…"));
      return;
    }
    const vigente = S.datos.modos.find((m) => m.id === S.datos.modo);
    poner(nodo, ...cabeza,
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Longitud de las respuestas" },
        ...S.datos.modos.map((m) => h("button", {
          type: "button", role: "radio", class: m.id === S.datos.modo ? "on" : "", "aria-checked": String(m.id === S.datos.modo),
          disabled: S.guardando, onclick: () => elegir(m.id),
        }, m.nombre))),
      h("p", { class: "pm-nota" }, vigente ? vigente.ayuda : ""),
      S.aviso ? h("p", { class: `pm-aviso ${S.aviso.tono}`, role: "status" }, S.aviso.texto) : null);
  }

  async function elegir(modo) {
    if (S.guardando || !S.datos || modo === S.datos.modo) return;
    S.guardando = true; S.aviso = null; pintar();
    try {
      S.datos = await api("/api/brevedad", { metodo: "PUT", cuerpo: { if_version: S.datos.version, modo } });
      S.aviso = { texto: "Guardado.", tono: "ok" };
    } catch (e) {
      if (e.status === 409) { await cargarUna(); S.aviso = { texto: "Otra pestaña lo había cambiado: mira cómo queda y vuelve a elegir.", tono: "mal" }; }
      else S.aviso = { texto: e.message || "No se pudo guardar.", tono: "mal" };
    }
    S.guardando = false;
    pintar();
  }

  async function cargarUna() {
    try { S.datos = await api("/api/brevedad"); S.error = ""; }
    catch (e) {
      if (e.status === 404) { S.sinRuta = true; nodo.hidden = true; return; } // un núcleo sin esta ruta: no sale
      if (!S.datos) S.error = e.status === 0 ? "Sin conexión con el PC." : "No se pudo leer la regla.";
    }
  }
  async function cargar() { await cargarUna(); pintar(); }

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar, cambiosAj = SBAJ.cambios;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      if (!nodo.isConnected) SBAJ.nodo.append(nodo);
      pintar();
      if (!S.sinRuta) cargar();
    };
    SBAJ.cambios = (lista) => {
      cambiosAj.call(SBAJ, lista);
      if (lista.some(([c, id]) => c === "config" && id === "brevedad") && !S.guardando) cargar();
    };
  }
})();
