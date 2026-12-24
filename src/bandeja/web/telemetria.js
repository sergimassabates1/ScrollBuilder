"use strict";
// Telemetría opt-in. Dos piezas y un contador:
//  - la tarjeta de la primera vez: solo sale si esta copia sabe a dónde enviar y la persona aún no ha decidido.
//    «Sí» y «No» pesan lo mismo (mismo botón, mismo tamaño); «No» no vuelve a preguntar y borra lo apuntado;
//  - Ajustes › Privacidad: estado, «Ver lo que enviaré» (el JSON exacto), «Borrar mis datos» y el aviso entero;
//  - `SBTEL.vista(id)`: cuenta una vista abierta (el servidor solo la guarda si la telemetría está activada);
//  - los errores que recoge errores.js se mandan solo con la telemetría activada y el aviso actual aceptado.
// textContent siempre (CSP). Nada de esto manda datos: lo envía el servidor de la bandeja, y solo con el sí.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, envio: null, ver: false, abierta: false, error: "", ocupado: false, aviso: "" };
  const tarjeta = h("section", { class: "tel-tarjeta", "aria-label": "Datos de uso", hidden: true });
  const nodo = h("section", { class: "pm tel", "aria-label": "Privacidad y datos de uso" });
  window.SBN.huecoTarjeta.append(tarjeta);

  const estadoTexto = () => {
    const e = S.datos && S.datos.estado;
    if (!S.datos || !S.datos.disponible) return "No disponible en esta copia de Scroll Builder: no se manda nada.";
    if (e === "activada") return "Activada: mandas datos de uso sin contenido. Puedes quitarla cuando quieras.";
    if (e === "rechazada") return "Desactivada: no se manda nada.";
    return "Sin decidir: no se manda nada hasta que digas que sí.";
  };

  const lista = (xs) => h("ul", { class: "tel-lista" }, ...xs.map((x) => h("li", {}, x)));

  function aviso(a) {
    return h("div", { class: "tel-aviso" },
      h("p", {}, a.resumen),
      h("h3", {}, "Qué se manda"), lista(a.se_manda),
      h("h3", {}, "Qué no se manda nunca"), lista(a.nunca),
      h("h3", {}, "Para qué"), h("p", {}, a.para_que),
      h("h3", {}, "Quién responde y quién lo guarda"),
      h("p", {}, `${a.responsable.nombre} (${a.responsable.contacto}).`),
      a.encargado ? h("p", {}, a.encargado) : null,
      h("h3", {}, "Cuánto tiempo"), h("p", {}, a.plazo),
      h("h3", {}, "Tus derechos"), h("p", {}, a.derechos),
      h("p", {}, a.base), h("p", {}, a.menores),
      /^https:\/\//.test(a.politica || "") ? h("p", {}, h("a", { href: a.politica, target: "_blank", rel: "noopener noreferrer" }, "Política de privacidad completa")) : null);
  }

  // Sale cuando la persona ya ha recibido una respuesta y sin tapar «Empieza por aquí» (lo dice app.js).
  const toca = () => !!(S.datos && S.datos.pregunta && window.SBN.momentoTarjeta());

  function pintarTarjeta() {
    const d = S.datos;
    if (!toca()) { tarjeta.hidden = true; return; }
    tarjeta.hidden = false;
    // Plegada es una línea: el aviso y los dos botones salen juntos al abrirla.
    const cab = h("h2", {}, h("button", { class: "tel-cab", type: "button", "aria-expanded": String(S.abierta), onclick: () => { S.abierta = !S.abierta; pintarTarjeta(); tarjeta.querySelector(".tel-cab").focus(); } },
      h("span", {}, d.aviso.titulo), h("span", { class: "tel-ver" }, S.abierta ? "Cerrar" : "Ver")));
    if (!S.abierta) { poner(tarjeta, cab); return; }
    poner(tarjeta,
      cab,
      h("p", { class: "tel-resumen" }, d.aviso.resumen),
      h("details", {}, h("summary", {}, "Qué se manda, qué no y quién lo guarda"), aviso(d.aviso)),
      S.error ? h("p", { class: "aj-error", role: "alert" }, S.error) : null,
      d.estado === "activada" ? h("p", { class: "tel-resumen" }, "Ya la tenías activada y desde entonces ha cambiado lo que se manda: míralo en «Qué se manda». Si dices «No, gracias», se desactiva toda la telemetría, también lo que habías aceptado.") : null,
      h("div", { class: "tel-botones" },
        h("button", { class: "btn", type: "button", disabled: S.ocupado, onclick: () => decidir(true) }, "Sí, quiero ayudar"),
        h("button", { class: "btn", type: "button", disabled: S.ocupado, onclick: () => decidir(false) }, "No, gracias"),
        h("button", { class: "btn sm", type: "button", onclick: () => { if (!S.ver) toggleVer(); } }, "Ver lo que enviaré")),
      S.ver && S.envio ? envioNodo() : null);
  }

  function envioNodo() {
    const e = S.envio;
    return h("div", { class: "tel-envio" },
      h("p", { class: "tel-nota" }, S.datos.estado === "activada"
        ? "Esto es exactamente lo que se enviará en el próximo envío:"
        : "Esto es lo que se enviaría si activas (hasta entonces no sale nada):"),
      h("pre", { class: "tel-json", tabindex: "0" }, JSON.stringify(e.siguiente, null, 2)),
      e.enviado.length ? h("p", { class: "tel-nota" }, `Ya enviado: ${e.enviado.length} eventos (los últimos 100 se guardan aquí para que los veas).`) : null);
  }

  const contarError = (dato) => { api("/api/telemetria/error", { metodo: "POST", cuerpo: dato }).catch(() => {}); };

  function pintar() {
    pintarTarjeta();
    const d = S.datos;
    // `pregunta` con la telemetría activada es un aviso nuevo sin aceptar.
    if (d && window.SBERR) window.SBERR.activar(d.estado === "activada" && !d.pregunta ? contarError : null);
    if (!d) { poner(nodo, h("h2", {}, "Privacidad y datos de uso"), h("div", { class: "loading local" }, "Cargando…")); return; }
    const activa = d.estado === "activada";
    poner(nodo,
      h("h2", {}, "Privacidad y datos de uso"),
      h("p", { class: "pm-sub", role: "status" }, estadoTexto()),
      S.aviso ? h("p", { class: "pm-aviso", role: "status" }, S.aviso) : null,
      S.error ? h("p", { class: "aj-error", role: "alert" }, S.error) : null,
      d.disponible
        ? h("div", { class: "tel-botones" },
          activa
            ? h("button", { class: "btn sm", type: "button", disabled: S.ocupado, onclick: () => decidir(false) }, "Desactivar")
            : h("button", { class: "btn sm", type: "button", disabled: S.ocupado, onclick: () => decidir(true) }, "Activar"),
          h("button", { class: "btn sm", type: "button", onclick: toggleVer }, S.ver ? "Ocultar lo que enviaré" : "Ver lo que enviaré"),
          h("button", { class: "btn sm", type: "button", disabled: S.ocupado || (!activa && d.estado !== "rechazada"), onclick: borrar }, "Borrar mis datos"))
        : null,
      S.ver && S.envio ? envioNodo() : null,
      d.disponible ? h("details", {}, h("summary", {}, "Leer el aviso entero"), aviso(d.aviso)) : null);
  }

  async function cargar() {
    try { S.datos = await api("/api/telemetria"); S.error = ""; }
    catch (e) { S.error = "No pude leer los ajustes de privacidad."; }
    pintar();
  }
  async function verEnvio() {
    try { S.envio = await api("/api/telemetria/envio"); } catch (e) { S.error = "No pude leer lo que se enviaría."; }
  }
  async function toggleVer() {
    S.ver = !S.ver;
    if (S.ver) await verEnvio();
    pintar();
  }
  async function decidir(activar) {
    if (S.ocupado) return;
    S.ocupado = true; S.error = ""; S.aviso = ""; pintar();
    try {
      S.datos = await api("/api/telemetria/decidir", { metodo: "POST", cuerpo: { activar } });
      S.aviso = activar ? "Gracias. Puedes quitarla cuando quieras." : "Hecho: no se manda nada y no volveremos a preguntar.";
      S.envio = null; S.ver = false;
    } catch (e) { S.error = "No se pudo guardar tu decisión. Por defecto, no se manda nada."; }
    S.ocupado = false; pintar();
  }
  async function borrar() {
    if (S.ocupado) return;
    S.ocupado = true; S.error = ""; S.aviso = ""; pintar();
    try {
      const r = await api("/api/telemetria/borrar", { metodo: "POST" });
      S.datos = r; S.envio = null; S.ver = false;
      S.aviso = r.servidor === null
        ? "No hay ningún identificador en este equipo: no se ha pedido ningún borrado al servidor."
        : r.servidor
          ? "Borrado: se retiró tu consentimiento y se pidió al servidor que borre todo lo tuyo."
          : "Retirado el consentimiento aquí. No pude avisar al servidor ahora: lo reintentará solo.";
    } catch (e) { S.error = "No se pudo borrar. Inténtalo de nuevo."; }
    S.ocupado = false; pintar();
  }

  window.SBTEL = {
    entrar: cargar, // al entrar en la bandeja: decide si sale la tarjeta de la primera vez
    revisar() { if (toca() === tarjeta.hidden) pintarTarjeta(); }, // cambió la vista o llegó una respuesta
    vista(id) { if (!S.datos || S.datos.estado !== "activada") return; api("/api/telemetria/vista", { metodo: "POST", cuerpo: { vista: String(id) } }).catch(() => {}); },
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
