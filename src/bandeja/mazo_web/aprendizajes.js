"use strict";
// Ajustes › «Lo que he aprendido de ti»: lo que Claude apuntó de lo que la persona dicta. Ver,
// editar, pausar y borrar. textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { items: null, error: "", editando: null, borrador: "", guardando: false };
  const nodo = h("section", { class: "pm apr", "aria-label": "Lo que he aprendido de ti" });

  const boton = (texto, alPulsar) => h("button", { class: "btn sm", type: "button", disabled: S.guardando, onclick: alPulsar }, texto);

  function fila(a) {
    const pausado = a.estado === "pausado";
    const donde = a.proyecto_nombre || "General";
    if (S.editando === a.id) {
      const caja = h("textarea", { class: "apr-caja", rows: "3", maxlength: "300", "aria-label": "Aprendizaje" });
      caja.value = S.borrador;
      caja.addEventListener("input", () => { S.borrador = caja.value; });
      return h("li", { class: "apr-fila" }, caja, h("div", { class: "apr-acts" },
        boton("Guardar", () => mandar(a, "PUT", { texto: S.borrador })),
        boton("Cancelar", () => { S.editando = null; S.error = ""; pintar(); })));
    }
    return h("li", { class: pausado ? "apr-fila pausado" : "apr-fila" },
      h("div", { class: "pm-txt" }, h("span", { class: "apr-texto" }, a.texto),
        h("small", {}, donde, pausado ? " · " : "", pausado ? h("span", {}, "En pausa") : null)),
      h("div", { class: "apr-acts" },
        boton("Editar", () => { S.editando = a.id; S.borrador = a.texto; S.error = ""; pintar(); }),
        boton(pausado ? "Reanudar" : "Pausar", () => mandar(a, "PUT", { estado: pausado ? "activo" : "pausado" })),
        boton("Borrar", () => { if (window.confirm("¿Borrar este aprendizaje?")) mandar(a, "DELETE", {}); })));
  }

  function pintar() {
    const cabeza = [h("h2", {}, "Lo que he aprendido de ti"),
      h("p", { class: "pm-sub" }, "Cuando dices «siempre…», «nunca…» o «a partir de ahora…», Claude lo apunta aquí y lo sigue en las siguientes conversaciones y tareas.")];
    const aviso = S.error ? h("p", { class: "pm-aviso mal", role: "alert" }, S.error) : null;
    if (!S.items) {
      poner(nodo, ...cabeza, S.error ? h("div", { class: "aj-error" }, aviso, boton("Reintentar", () => { S.error = ""; cargar(); }))
        : h("div", { class: "loading local" }, "Cargando…"));
      return;
    }
    poner(nodo, ...cabeza, S.items.length ? h("ul", { class: "pm-lista" }, ...S.items.map(fila))
      : h("p", { class: "pm-nota" }, "Todavía no he apuntado nada."), aviso);
  }

  async function mandar(a, metodo, cambios) {
    if (S.guardando) return;
    S.guardando = true; S.error = ""; pintar();
    try {
      S.items = (await api(`/api/aprendizajes/${encodeURIComponent(a.id)}`, { metodo, cuerpo: { if_version: a.version, ...cambios } })).items;
      S.editando = null;
    } catch (e) {
      if (e.status === 409 || e.status === 404) { await cargarUna(); S.error = "Había cambiado: mira cómo queda y vuelve a probar."; }
      else S.error = e.status === 0 ? "Sin conexión con el PC: no se guardó." : "No se pudo guardar.";
    }
    S.guardando = false;
    pintar();
  }

  async function cargarUna() {
    try { S.items = (await api("/api/aprendizajes")).items; S.error = ""; }
    catch (e) { S.error = e.status === 0 ? "Sin conexión con el PC." : "No se pudo leer lo aprendido."; }
  }
  // Editando no se recarga: se perdería lo escrito.
  async function cargar() { await cargarUna(); pintar(); }

  window.BandejaExt.seccion("ajustes", {
    id: /*id*/"aprendizajes",
    montar(donde) { donde.append(nodo); pintar(); cargar(); },
    cambios(lista) { if (lista.some(([c]) => c === "aprendizajes") && !S.editando && !S.guardando) cargar(); },
    refrescar() { if (!S.editando && !S.guardando) cargar(); },
  });
})();
