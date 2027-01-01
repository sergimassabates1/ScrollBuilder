"use strict";
// Vista «Tus cambios»: en qué va cada cambio de los proyectos con la cola encendida (SB-684,
// docs/diseno/tus-cambios-brief.md). Los textos de cada fila llegan ya escritos; aquí solo se pintan.
(function () {
  const { api, h, poner, punto, abrirConversacion, irA } = BandejaExt;
  const GRUPOS = [[/*id*/"parado", "Parado"], [/*id*/"publicando", "Publicando"], [/*id*/"esperando", "Esperando"], [/*id*/"hecho", "En producción"]];
  const DE_SERIE = 2; // en producción, lo último; el resto, tras «Ver más»
  const S = { datos: null, error: "", abierta: null, todo: false, ocupado: false, huella: "" };
  const nodo = h("div", { class: "tc" });

  function cuando(iso) {
    const d = new Date(iso);
    if (!iso || !isFinite(d)) return "";
    const hora = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
    const dias = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400e3);
    if (dias === 0) return `hoy ${hora}`;
    if (dias === 1) return `ayer ${hora}`;
    return d.toLocaleDateString("es-ES", { day: "numeric", month: "short" });
  }

  async function cargar() {
    try { S.datos = await api("/api/tus-cambios"); S.error = ""; }
    catch (e) { S.error = e.status === 0 ? "Sin conexión con tu ordenador." : "No se ha podido cargar."; }
    pintar();
  }

  async function reintentar(pid) {
    if (S.ocupado) return;
    S.ocupado = true; pintar();
    try { await api(`/api/cola/${encodeURIComponent(pid)}/reintentar`, { metodo: "POST" }); }
    catch (e) { S.error = "No se ha podido volver a probar."; }
    S.ocupado = false;
    await cargar();
  }

  const botonProbar = (pid) => h("button", { class: "btn sm", type: "button", disabled: S.ocupado ? "" : null, onclick: () => reintentar(pid) }, "Volver a probar");

  function fila(c) {
    const abierta = S.abierta === c.id;
    // Abierta, el motivo sale entero debajo: la segunda línea no lo repite cortado.
    const sub = c.estado === /*id*/"hecho" ? cuando(c.at) : abierta && c.linea === c.motivo ? "" : c.linea;
    const barra = c.pasos ? h("span", { class: "tc-pasos", "aria-hidden": "true" },
      Array.from({ length: c.pasos }, (_, i) => h("i", { class: i < c.paso ? "on" : null }))) : null;
    const cabeza = h("button", { class: "tc-cab", type: "button", "aria-expanded": abierta ? "true" : "false", "data-foco": `f${c.id}`,
      onclick: () => { S.abierta = abierta ? null : c.id; pintar(); } },
      h("span", { class: "tc-marca", "aria-hidden": "true" }),
      h("span", { class: "tc-t" }, c.titulo),
      h("span", { class: "tc-s" }, punto(c.color), h("span", { class: "tc-p" }, c.proyecto), sub ? h("span", { class: "tc-l" }, sub) : null),
      barra);
    const detalle = abierta ? h("div", { class: "tc-det" },
      c.motivo ? h("p", { class: "tc-motivo" }, c.motivo) : null,
      c.estado !== /*id*/"parado" && c.estado !== /*id*/"hecho" && c.linea ? h("p", { class: "tc-motivo" }, c.linea) : null,
      h("div", { class: "tc-botones" },
        c.reintentable ? botonProbar(c.pid) : null,
        c.sesion ? h("button", { class: "btn sm", type: "button", onclick: () => abrirConversacion(c.sesion) }, "Ir a la conversación") : null),
      c.reintentable ? h("p", { class: "tc-nota" }, `Vuelve a probar todo lo parado de ${c.proyecto}.`) : null) : null;
    return h("li", { class: `tc-fila tc-${c.estado}` }, cabeza, detalle);
  }

  function grupo([id, nombre]) {
    const todas = S.datos.grupos[id];
    if (!todas.length) return null;
    const corta = id === /*id*/"hecho" && !S.todo;
    const filas = corta ? todas.slice(0, DE_SERIE) : todas;
    const resto = todas.length - filas.length;
    return h("section", { class: "tc-grupo", "aria-label": nombre },
      h("div", { class: "c-grp" }, nombre, h("span", { class: "n" }, String(todas.length))),
      h("ul", { class: "tc-caja" }, filas.map(fila)),
      resto ? h("button", { class: "tlink tc-mas", type: "button", "data-foco": "mas", onclick: () => { S.todo = true; pintar(); } }, `Ver ${resto} más`) : null);
  }

  function cuerpo() {
    if (!S.datos) return [h("p", { class: "tc-vacio", role: "status" }, S.error || "Cargando…")];
    const d = S.datos;
    const avisos = d.avisos.map((a) => h("div", { class: "tc-aviso", role: "status" },
      h("p", {}, h("b", {}, a.proyecto), " ", a.texto), botonProbar(a.pid)));
    const grupos = GRUPOS.map(grupo).filter(Boolean);
    const vacio = grupos.length ? [] : [h("p", { class: "tc-vacio" }, "Aún no hay cambios. Lo que pidas saldrá aquí."),
      d.encendida ? null : h("button", { class: "btn", type: "button", onclick: () => irA("ajustes") }, "Encender en Ajustes")];
    return [S.error ? h("p", { class: "aj-error", role: "alert" }, S.error) : null, ...avisos, ...grupos, ...vacio];
  }

  function pintar() {
    // Sin cambios no se repinta: quien está leyendo una fila no pierde el foco cada pocos segundos.
    const huella = JSON.stringify([S.datos, S.error, S.abierta, S.todo, S.ocupado, new Date().getDate()]);
    if (huella === S.huella) return;
    S.huella = huella;
    const foco = nodo.contains(document.activeElement) ? document.activeElement.dataset.foco : "";
    poner(nodo, ...cuerpo());
    if (foco) nodo.querySelector(`[data-foco="${foco}"]`)?.focus({ preventScroll: true });
  }

  SBN.cada("tus-cambios", 10000, () => { if (nodo.isConnected) cargar(); });
  BandejaExt.vista("tus-cambios", {
    montar(donde) { if (donde) donde.replaceWith(nodo); S.huella = ""; pintar(); cargar(); },
    refrescar: cargar,
  });
})();
