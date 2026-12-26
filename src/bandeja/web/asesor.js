"use strict";
// El asesor. En Ajustes: encenderlo (apagado de serie), su modelo, el resumen semanal, abrir su conversación y lo que ha
// gastado. En su conversación: cada bloque ```propuesta se pinta como una tarjeta que se acepta o se descarta de un toque;
// lo que dice y si vale lo decide el servidor. Todo se pinta con textContent.
(function () {
  const { api, h, poner, sesionAbierta } = window.SBN;
  const S = { datos: null, sinRuta: false, ocupada: false, aviso: null, cargando: null };
  const vistas = new Map(); // bloque -> lo que dijo el servidor de él
  const nodo = h("section", { class: "pm as-aj", "aria-label": "Asesor" });
  const miles = (n) => (n >= 1000 ? `${Math.round(n / 100) / 10}k` : String(n));

  function cargar() {
    if (S.sinRuta) return Promise.resolve();
    if (!S.cargando) {
      S.cargando = api("/api/asesor")
        .then((d) => { S.datos = d; })
        .catch((e) => { if (e.status === 404) S.sinRuta = true; })
        .finally(() => { S.cargando = null; pintar(); });
    }
    return S.cargando;
  }

  function dos(etiqueta, valor, textos, poner_) {
    return h("div", { class: "seg", role: "radiogroup", "aria-label": etiqueta },
      ...[false, true].map((v, i) => h("button", {
        type: "button", role: "radio", class: v === valor ? "on" : "", "aria-checked": String(v === valor),
        disabled: S.ocupada, onclick: () => { if (v !== valor) poner_(v); },
      }, textos[i])));
  }

  function pintar() {
    const d = S.datos;
    nodo.hidden = !d || !d.disponible;
    if (nodo.hidden) return;
    const gasto = d.semana.mensajes === 0 ? "Esta semana no ha gastado nada."
      : d.semana.mensajes === 1 ? /*tr*/`Esta semana: 1 mensaje, ${miles(d.semana.tokens)} tokens.`
      : /*tr*/`Esta semana: ${d.semana.mensajes} mensajes, ${miles(d.semana.tokens)} tokens.`;
    poner(nodo, h("h2", {}, "Asesor"),
      h("p", { class: "pm-sub" }, "Una conversación fija a la que preguntar cómo va todo y qué conviene hacer: conoce tus proyectos, objetivos, lo que espera respuesta, el reparto y lo gastado. Propone cambios y los aceptas de un toque; no cambia nada solo."),
      h("p", { class: "pm-nota" }, "Cada mensaje suyo gasta tu suscripción de Claude. El gasto se ve en «Consumo»."),
      dos("Asesor", d.encendido, ["Apagado", "Encendido"], (v) => guardar({ encendido: v })),
      ...(d.encendido ? [
        h("h3", {}, "Modelo"),
        h("div", { class: "seg", role: "radiogroup", "aria-label": "Modelo del asesor" },
          ...d.modelos.map((m) => h("button", {
            type: "button", role: "radio", class: m.id === d.modelo ? "on" : "", "aria-checked": String(m.id === d.modelo),
            disabled: S.ocupada, onclick: () => { if (m.id !== d.modelo) guardar({ modelo: m.id }); },
          }, m.nombre))),
        h("h3", {}, "Resumen semanal"),
        h("p", { class: "pm-nota" }, "Te escribe solo una vez por semana con cómo va todo y una propuesta de reparto. Como mucho uno cada siete días."),
        dos("Resumen semanal", d.semanal, ["No", "Sí"], (v) => guardar({ semanal: v })),
        h("p", { class: "pm-nota as-gasto" }, gasto),
        h("button", { class: "btn pri as-abrir", type: "button", disabled: S.ocupada, onclick: abrir }, "Abrir la conversación"),
      ] : []),
      S.aviso ? h("p", { class: `pm-aviso ${S.aviso.tono}`, role: "status" }, S.aviso.texto) : null);
  }

  async function guardar(cambios) {
    if (S.ocupada) return;
    S.ocupada = true; S.aviso = null; pintar();
    try {
      S.datos = await api("/api/asesor", { metodo: "PUT", cuerpo: cambios });
      S.aviso = { texto: "Guardado.", tono: "ok" };
      vistas.clear();
    } catch (e) { S.aviso = { texto: e.message || "No se pudo guardar.", tono: "mal" }; }
    S.ocupada = false; pintar();
  }

  async function abrir() {
    if (S.ocupada) return;
    S.ocupada = true; S.aviso = null; pintar();
    try {
      const r = await api("/api/asesor/abrir", { metodo: "POST", cuerpo: {} });
      if (S.datos) S.datos.sesion = r.session;
      await window.BandejaExt.abrirConversacion(r.session);
    } catch (e) { S.aviso = { texto: e.message || "No se pudo abrir.", tono: "mal" }; }
    S.ocupada = false; pintar();
  }

  // --- las tarjetas de propuesta --------------------------------------------
  function codigo(bloque) { return h("pre", { class: "as-crudo" }, h("code", {}, bloque)); }

  function pintarTarjeta(caja, bloque, r) {
    const ESTADO = { aceptada: "Aceptada", descartada: "Propuesta descartada" };
    const boton = (clase, texto, accion) => h("button", { class: clase, type: "button", onclick: (ev) => decidir(caja, bloque, accion, ev.currentTarget) }, texto);
    caja.className = `as-prop ${r.estado}`;
    // Lo que la tarjeta está enseñando va en ella: `vistas` se vacía al cambiar la configuración.
    caja.dataset.visto = r.visto || "";
    poner(caja,
      r.titulo ? h("p", { class: "as-titulo" }, r.titulo) : h("p", { class: "as-titulo" }, "Propuesta"),
      r.porque ? h("p", { class: "as-porque" }, r.porque) : null,
      r.estado === "pendiente" ? h("div", { class: "as-botones" }, boton("btn sm pri", "Aceptar", "aceptar"), boton("btn sm", "Descartar", "descartar"))
        : h("p", { class: "as-estado", role: "status" }, r.estado === "imposible" ? r.motivo : ESTADO[r.estado]),
      r.aviso ? h("p", { class: "pm-aviso mal", role: "status" }, r.aviso) : null,
      r.error ? h("p", { class: "pm-aviso mal", role: "status" }, r.error) : null);
  }

  const pedir = (bloque, accion, visto) => api("/api/asesor/propuesta", { metodo: "POST", cuerpo: { bloque, accion, visto } });

  async function decidir(caja, bloque, accion, boton) {
    boton.disabled = true;
    let r;
    const visto = caja.dataset.visto;
    try { r = await pedir(bloque, accion, visto); vistas.set(bloque, r); }
    catch (e) { r = { ...(vistas.get(bloque) || { estado: "pendiente", visto }), error: e.message || "No se pudo aplicar." }; }
    // La conversación se repinta: la misma propuesta puede estar ya en otro nodo.
    for (const otra of document.querySelectorAll(".as-prop")) if (otra.dataset.bloque === bloque) pintarTarjeta(otra, bloque, r);
    if (!caja.isConnected) pintarTarjeta(caja, bloque, r);
    if (r.estado === "aceptada") await ponerAlDia();
    cargar();
  }

  // Tras aceptar una, las demás enseñan el valor de ahora antes de que nadie las toque.
  async function ponerAlDia() {
    for (const otra of document.querySelectorAll(".as-prop.pendiente")) {
      const bloque = otra.dataset.bloque;
      try { const r = await pedir(bloque, /*id*/"ver"); vistas.set(bloque, r); pintarTarjeta(otra, bloque, r); }
      catch (e) { /* se queda como está: aceptar la vuelve a comprobar */ }
    }
  }

  // Lo que `mdNodos` pinta en lugar del bloque de código, o null: fuera de la conversación del asesor, o si aún no es JSON.
  function tarjeta(bloque) {
    const texto = bloque.trim();
    try { if (!JSON.parse(texto).tipo) return null; } catch (e) { return null; }
    const enLaSuya = () => !!(S.datos && S.datos.disponible && S.datos.sesion && sesionAbierta() === S.datos.sesion);
    if (S.datos && !enLaSuya()) return null;
    const caja = h("div", { class: "as-prop", "data-bloque": texto }, h("p", { class: "as-porque" }, "Preparando la propuesta…"));
    (async () => {
      if (!S.datos) await cargar();
      if (!enLaSuya()) { caja.replaceWith(codigo(texto)); return; }
      let r = vistas.get(texto);
      if (!r) {
        try { r = await pedir(texto, /*id*/"ver"); vistas.set(texto, r); }
        catch (e) { caja.replaceWith(codigo(texto)); return; }
      }
      pintarTarjeta(caja, texto, r);
    })();
    return caja;
  }
  window.SBAS = { tarjeta };

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar, cambiosAj = SBAJ.cambios;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      if (!nodo.isConnected) SBAJ.nodo.append(nodo);
      S.aviso = null;
      pintar();
      cargar();
    };
    SBAJ.cambios = (lista) => {
      cambiosAj.call(SBAJ, lista);
      if (lista.some(([c, id]) => c === "config" && id === "asesor")) { vistas.clear(); cargar(); }
    };
  }
})();
