"use strict";
// Ajustes › «Redactar mejor las cartas» (editor.py): apagado de serie, porque gasta suscripción. Con él encendido se
// apunta además el gancho «Mal planteada» del Feed. textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const CLAVE = "sb-editor"; // lo último que se supo: el botón está ya al pintar las primeras cartas
  const S = { datos: null, guardando: false, aviso: null, cartas: null };
  const nodo = h("section", { class: "pm", "aria-label": "Redactar mejor las cartas" });

  async function malPlanteada(ctx, J, c) {
    try {
      await api("/api/editor/mal", { metodo: "POST", cuerpo: { key: c.key } });
      ctx.avisoBreve(J, "La estoy redactando otra vez.");
      await ctx.E.c.recargar();
    } catch (e) { ctx.avisoBreve(J, e.message || "No se pudo guardar."); }
  }
  function gancho(activo) {
    try { localStorage.setItem(CLAVE, activo ? "1" : ""); } catch (_) { /* sin almacenamiento */ }
    if (S.cartas) S.cartas.gancho("malPlanteada", activo ? malPlanteada : null);
  }

  function pintar() {
    if (!S.datos) return;
    poner(nodo, h("h2", {}, "Redactar mejor las cartas"),
      h("p", { class: "pm-sub" }, "Antes de enseñarte una pregunta, Claude la reescribe: título claro, el porqué y opciones que se entienden. Las opciones y lo que se contesta no cambian. También frena la pregunta que ya te espera dicha con otras palabras. Usa tu suscripción: una o dos llamadas cortas por pregunta."),
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Redactar mejor las cartas" },
        ...[[false, "Apagado"], [true, "Encendido"]].map(([valor, nombre]) => h("button", {
          type: "button", role: "radio", class: valor === S.datos.activo ? "on" : "", "aria-checked": String(valor === S.datos.activo),
          disabled: S.guardando, onclick: () => elegir(valor),
        }, nombre))),
      S.aviso ? h("p", { class: `pm-aviso ${S.aviso.tono}`, role: "status" }, S.aviso.texto) : null);
  }

  async function cargar() {
    try { S.datos = await api("/api/editor"); gancho(S.datos.activo); }
    catch (e) { if (e.status === 404) nodo.hidden = true; } // sin la extensión del Feed: no sale
    pintar();
  }
  async function elegir(activo) {
    if (S.guardando || !S.datos || activo === S.datos.activo) return;
    S.guardando = true; S.aviso = null; pintar();
    try {
      S.datos = await api("/api/editor", { metodo: "PUT", cuerpo: { if_version: S.datos.version, activo } });
      gancho(S.datos.activo);
      S.aviso = { texto: "Guardado.", tono: "ok" };
    } catch (e) { S.aviso = { texto: e.message || "No se pudo guardar.", tono: "mal" }; await cargar(); }
    S.guardando = false;
    pintar();
  }

  window.SBCARTAS_EXT = window.SBCARTAS_EXT || [];
  window.SBCARTAS_EXT.push((cartas) => {
    S.cartas = cartas;
    try { if (localStorage.getItem(CLAVE)) gancho(true); } catch (_) { /* sin almacenamiento */ }
    cargar();
  });

  window.BandejaExt.seccion("ajustes", {
    id: /*id*/"editor",
    orden: 1001,
    montar(donde) { donde.append(nodo); pintar(); cargar(); },
    cambios(lista) { if (lista.some(([c, id]) => c === "config" && id === "editor") && !S.guardando) cargar(); },
    refrescar() { if (!S.guardando) cargar(); },
  });
})();
