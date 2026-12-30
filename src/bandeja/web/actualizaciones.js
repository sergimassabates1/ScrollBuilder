"use strict";
// Actualizarse sola. Reutiliza las piezas de telemetria.js (mismas clases, sin estilo propio):
//  - la tarjeta: la primera vez (dos botones iguales) y cuando una versión falló y se volvió atrás;
//  - Ajustes › Actualizaciones: qué versión corre, cómo fue la última y encender o apagar.
// textContent siempre (CSP).
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, error: "", ocupado: false };
  const tarjeta = h("section", { class: "tel-tarjeta", "aria-label": "Actualizaciones", hidden: true });
  const nodo = h("section", { class: "pm tel", "aria-label": "Actualizaciones" });
  window.SBN.huecoTarjeta.append(tarjeta);

  const fallo = (d) => !!(d.ultimo && !d.ultimo.visto && ["vuelta", "descartada", "rota"].includes(d.ultimo.resultado));

  function textoUltimo(u) {
    if (!u) return "";
    if (u.resultado === "actualizada") return "La última actualización fue bien.";
    if (u.resultado === "vuelta") return "La versión nueva falló y volví a la anterior. Tus datos no se han tocado.";
    if (u.resultado === "descartada") return "La versión nueva no pasó la prueba y no la instalé. No tienes que hacer nada.";
    if (u.resultado === "rota") return "La versión nueva falló y la anterior no responde. Repite el instalador.";
    return "La última vez no se pudo actualizar; se volverá a intentar.";
  }

  function pintarTarjeta() {
    const d = S.datos;
    const preguntar = !!(d && d.pregunta && window.SBN.momentoTarjeta());
    if (!d || (!preguntar && !fallo(d))) { tarjeta.hidden = true; return; }
    tarjeta.hidden = false;
    const titulo = preguntar ? "¿Que se actualice solo?" : "Actualización deshecha";
    poner(tarjeta,
      h("h2", {}, titulo),
      h("p", { class: "tel-resumen" }, preguntar
        ? "Cada versión nueva se arranca con una copia de tus datos antes de cambiar, y si falla vuelve la anterior."
        : textoUltimo(d.ultimo)),
      preguntar ? h("p", { class: "tel-nota" }, `${d.servidores} verán la IP de este equipo.`) : null,
      S.error ? h("p", { class: "aj-error", role: "alert" }, S.error) : null,
      h("div", { class: "tel-botones" }, ...(preguntar
        ? [h("button", { class: "btn", type: "button", disabled: S.ocupado, onclick: () => decidir(true) }, "Sí, que se actualice"),
          h("button", { class: "btn", type: "button", disabled: S.ocupado, onclick: () => decidir(false) }, "No, gracias")]
        : [h("button", { class: "btn sm", type: "button", onclick: visto }, "Entendido")])));
  }

  function pintar() {
    pintarTarjeta();
    const d = S.datos;
    if (!d) { poner(nodo, h("h2", {}, "Actualizaciones"), h("div", { class: "loading local" }, "Cargando…")); return; }
    const activa = d.consentimiento === "si";
    poner(nodo,
      h("h2", {}, "Actualizaciones"),
      h("p", { class: "pm-sub", role: "status" }, !d.disponible ? d.motivo
        : activa ? "Se actualiza solo." : "No se actualiza solo."),
      S.error ? h("p", { class: "aj-error", role: "alert" }, S.error) : null,
      d.ultimo ? h("p", { class: "tel-nota" }, textoUltimo(d.ultimo)) : null,
      d.disponible || activa ? h("p", { class: "tel-nota" }, `${d.servidores} verán la IP de este equipo.`) : null,
      d.disponible || activa
        ? h("div", { class: "tel-botones" },
          h("button", { class: "btn sm", type: "button", disabled: S.ocupado, onclick: () => decidir(!activa) }, activa ? "Desactivar" : "Activar"))
        : null,
      h("details", {}, h("summary", {}, "Ver detalle"),
        h("p", { class: "tel-nota" }, `${d.version} · ${d.commit || "—"} · ${d.canal}`),
        d.mirado ? h("p", { class: "tel-nota" }, d.mirado.at.slice(0, 16).replace("T", " ") + /*id*/ " UTC · " + d.mirado.que) : null,
        d.ultimo && d.ultimo.detalle ? h("pre", { class: "tel-json", tabindex: "0" }, d.ultimo.detalle) : null));
  }

  async function cargar() {
    try { S.datos = await api("/api/actualizaciones"); S.error = ""; }
    catch (e) { S.error = "No pude leer las actualizaciones."; }
    pintar();
  }
  async function decidir(activar) {
    if (S.ocupado) return;
    S.ocupado = true; S.error = ""; pintar();
    try { S.datos = await api("/api/actualizaciones/decidir", { metodo: "POST", cuerpo: { activar } }); }
    catch (e) { S.error = "No se pudo guardar tu decisión."; }
    S.ocupado = false; pintar();
  }
  async function visto() {
    try { await api("/api/actualizaciones/visto", { metodo: "POST" }); if (S.datos.ultimo) S.datos.ultimo.visto = true; }
    catch (e) { S.error = "No se pudo guardar tu decisión."; }
    pintar();
  }

  window.SBACT = {
    entrar: cargar,
    revisar() { pintarTarjeta(); },
  };

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      if (!nodo.isConnected) SBAJ.nodo.append(nodo);
      pintar();
      cargar();
    };
  }
})();
