"use strict";
// «Volver atrás»: el primer bloque de Ajustes › «Por proyecto», sobre la API de versiones del proyecto
// (docs/diseno/versiones-brief.md). Quien lo lee no sabe qué es git. Un toque, sin confirmar: siempre se puede
// deshacer. Todo texto con textContent (CSP).
(function () {
  const { api, h, poner } = window.BandejaExt;
  const SBPP = window.SBPP;
  if (!SBPP) return;
  const C = {}; // proyecto → { datos, error, pidiendo, volviendo, deshaciendo, msg, at }
  const LIMITE_MS = 15000, LIMITE_VOLVER_MS = 130000, FRESCO_MS = 3000, MAX_LISTA = 50;
  let actual = null; // el ctx de la última pintada
  const de = (id) => (C[id] = C[id] || {});
  const ruta = (id) => `/api/proyectos/${encodeURIComponent(id)}/versiones`;
  // Ordenador apagado o sin cobertura: el túnel contesta con estos.
  const sinPc = (e) => e.status === 0 || !!e.limitado || [502, 503, 504, 530].includes(e.status);
  const detalle = (e) => (e && e.body && e.body.detalle) || (e && e.message) || "";

  // --- fechas, en la hora de quien mira ----------------------------------------------------------------
  const hora = (d) => d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  const dia = (d) => d.toLocaleDateString("es-ES", { day: "numeric", month: "short" });
  const mismoDia = (a, b) => a.toDateString() === b.toDateString();
  const esHoy = (d) => mismoDia(d, new Date());
  const esAyer = (d) => { const x = new Date(); x.setDate(x.getDate() - 1); return mismoDia(d, x); };
  const cuando = (d) => (esHoy(d) ? `Hoy, ${hora(d)}` : esAyer(d) ? `Ayer, ${hora(d)}` : `${dia(d)}, ${hora(d)}`);

  // --- datos -------------------------------------------------------------------------------------------

  // Rehace solo este bloque: los datos llegan tarde y repintar la sección quitaría de debajo lo que se usa.
  function repintar(id) {
    const viejo = document.querySelector('.pp [data-bloque="versiones"]');
    if (!viejo || !actual || !actual.det || actual.det.id !== id) return;
    const conFoco = viejo.contains(document.activeElement);
    const nuevo = pintar(actual);
    viejo.replaceWith(nuevo);
    if (conFoco) {
      const x = nuevo.querySelector("button:not([disabled])") || nuevo.querySelector(".pp-vv-estado");
      if (x) x.focus({ preventScroll: true });
    }
  }

  async function cargar(id) {
    const x = de(id);
    if (x.pidiendo || x.volviendo) return;
    x.pidiendo = true;
    const antes = x.gen;
    try {
      const datos = await api(ruta(id), { limiteMs: LIMITE_MS });
      // Mientras llegaba se pudo pulsar «Volver» o cambiar la copia: lo suyo es más nuevo.
      if (x.gen === antes) Object.assign(x, { datos, error: null });
    } catch (e) {
      const sinVersiones = e.status === 404 && e.body && e.body.error === /*id*/"sin_versiones";
      if (x.gen === antes) x.error = sinVersiones ? { noadmite: true } : { red: sinPc(e), texto: detalle(e) };
    }
    x.pidiendo = false; x.at = Date.now();
    repintar(id);
  }

  async function volver(id, destino, nombre, recuperado) {
    const x = de(id);
    if (x.volviendo) return;
    x.volviendo = nombre; x.msg = null; x.gen = (x.gen || 0) + 1;
    repintar(id);
    try {
      const r = await api(`${ruta(id)}/volver`, { metodo: "POST", cuerpo: { a: destino }, limiteMs: LIMITE_VOLVER_MS });
      x.datos = r; x.error = null; x.at = Date.now();
      x.msg = resultado(r.hecho, recuperado);
    } catch (e) {
      const dice = !sinPc(e) && e.status < 500 ? detalle(e) : "";
      x.msg = { texto: dice || "No sé si se hizo. Recarga para comprobarlo.", mal: true };
    }
    x.volviendo = null;
    repintar(id);
  }

  function resultado(hecho, recuperado) {
    const s = hecho.saltados || [];
    if (s.length) {
      const nombres = s.slice(0, 3).join(", ");
      const mas = s.length - 3;
      return { mal: true, texto: s.length === 1 ? `1 archivo no se ha tocado: ${nombres}` : mas > 0 ? `${s.length} archivos no se han tocado: ${nombres} y ${mas} más` : `${s.length} archivos no se han tocado: ${nombres}` };
    }
    if (!hecho.cambiados && !hecho.borrados) return { texto: "Ya estaba así: no se ha tocado nada." };
    return recuperado ? { texto: recuperado } : null;
  }

  // --- el bloque ---------------------------------------------------------------------------------------

  const arreglar = (id, encargo) => h("button", { class: "btn pp-vv-btn", type: "button", onclick: () => window.BandejaExt.borrador(encargo, id) }, "Que lo arregle Claude");
  const boton = (texto, alPulsar) => h("button", { class: "btn pp-vv-btn pp-vv-volver", type: "button", disabled: alPulsar ? null : "", onclick: alPulsar }, texto);
  const estado = (titulo, linea) => [h("p", { class: "pp-vv-estado", tabindex: "-1", role: "status" }, titulo), linea ? h("p", { class: "pp-nota pp-vv-linea" }, linea) : null];
  const fila = (nombre, valor, alPulsar) => h("button", { class: "pp-vv-fila", type: "button", onclick: alPulsar }, h("span", { class: "pp-vv-v" }, nombre), h("span", { class: "pp-vv-d" }, `${valor} ›`));

  function textoCopia(c) {
    if (!c || !c.carpeta) return "No";
    if (c.error) return "Ha fallado";
    return c.hecha ? cuando(new Date(c.hecha)) : "Sí";
  }
  const filas = (id, d) => h("div", { class: "pp-vv-caja" },
    fila("Ver versiones", d.versiones.length, () => hojaVersiones(id)),
    fila("Copia en otra carpeta", textoCopia(d.copia), () => hojaCopia(id)));
  const aviso = (x) => h("p", { class: "pp-nota pp-vv-aviso" }, x.datos.aviso, x.datos.web ? " Tu web publicada no cambia." : "");
  const mensaje = (x) => (x.msg ? h("p", { class: `aj-aviso ${x.msg.mal ? "mal" : "ok"}`, role: "status" }, x.msg.texto) : null);

  // Se está viendo una versión anterior: cuál, qué está guardado y cómo deshacerlo.
  function vuelta(id, x) {
    const antes = x.datos.vuelta.deshacer, b = new Date(antes.fecha);
    if (!x.datos.vuelta.a) {
      return [...estado("La vuelta se quedó a medias", "Lo que tenías antes está guardado."),
        boton("Volver a como estaba antes", () => volver(id, antes.id, "Volviendo a como estaba antes…", "Listo: has recuperado lo de antes.")), mensaje(x), aviso(x), filas(id, x.datos)];
    }
    const a = new Date(x.datos.vuelta.a.fecha);
    // Del mismo día que lo que deshace (o de hoy), «la de hoy» sería mentira o ambiguo: se dice la hora.
    const conHora = esHoy(a) || mismoDia(a, b);
    const titulo = conHora
      ? esHoy(a) ? `Estás viendo la versión de hoy a las ${hora(a)}` : esAyer(a) ? `Estás viendo la versión de ayer a las ${hora(a)}` : `Estás viendo la versión del ${dia(a)} a las ${hora(a)}`
      : esAyer(a) ? "Estás viendo la versión de ayer" : `Estás viendo la versión del ${dia(a)}`;
    const [linea, texto, nombre, listo] = conHora
      ? ["Lo que tenías antes está guardado.", "Volver a como estaba antes", "Volviendo a como estaba antes…", "Listo: has recuperado lo de antes."]
      : esHoy(b)
        ? ["Lo de hoy está guardado.", "Volver a la de hoy", "Volviendo a hoy…", "Listo: has recuperado lo de hoy."]
        : [`Lo que tenías el ${dia(b)} está guardado.`, `Volver a la del ${dia(b)}`, `Volviendo al ${dia(b)}…`, `Listo: has recuperado lo del ${dia(b)}.`];
    return [...estado(titulo, linea), boton(texto, () => volver(id, antes.id, nombre, listo)), mensaje(x), aviso(x), filas(id, x.datos)];
  }

  function contenido(id) {
    const x = de(id), d = x.datos;
    if (x.error) {
      if (x.error.noadmite) return [...estado("Aquí no se pueden guardar versiones", "Este proyecto no tiene una carpeta propia, o a este equipo le falta un programa."), arreglar(id, "En este proyecto no se pueden guardar versiones. Arréglalo.")];
      return [...estado(x.error.red ? "Tu ordenador no contesta" : "No he podido leer las versiones", x.error.red ? "No sé cómo está el proyecto ahora." : x.error.texto),
        h("button", { class: "btn pp-vv-btn", type: "button", onclick: () => { x.error = null; repintar(id); cargar(id); } }, "Reintentar")];
    }
    if (!d) return [h("div", { class: "loading local", role: "status" }, "Cargando las versiones…")];
    if (d.problema) return [...estado("Este proyecto es demasiado grande", "No puedo guardar versiones solo. Lo que ya estaba guardado sigue ahí."), arreglar(id, "Este proyecto es demasiado grande para guardar versiones solo. Arréglalo.")];
    if (x.volviendo) return [...estado(x.volviendo, "Primero guardo lo de hoy. Puede tardar un minuto."), boton("Volviendo…", null), aviso(x), filas(id, d)];
    if (!d.versiones.length) return estado("Todavía no hay versiones", "Se guardan solas cuando Claude trabaja en el proyecto.");
    if (d.vuelta) return vuelta(id, x);
    if (!d.ayer) return [...estado("Todavía no hay versión de ayer", "Mañana podrás volver a como quede hoy. Las de hoy ya se pueden recuperar."), mensaje(x), filas(id, d)];
    const a = new Date(d.ayer.fecha);
    if (d.ayer_igual) {
      return [...estado(esAyer(a) ? `Sin cambios desde ayer, ${hora(a)}` : `Sin cambios desde el ${dia(a)}`,
        esAyer(a) ? "Ya está como ayer. Para ir más atrás, mira las versiones." : "Ya está como entonces. Para ir más atrás, mira las versiones."), mensaje(x), filas(id, d)];
    }
    const ultimo = new Date(d.versiones[0].fecha);
    const linea = h("span", {}, esHoy(ultimo) ? `Último cambio: hoy, ${hora(ultimo)}.` : esAyer(ultimo) ? `Último cambio: ayer, ${hora(ultimo)}.` : `Último cambio: ${dia(ultimo)}, ${hora(ultimo)}.`, " ", "Lo de hoy se guarda antes.");
    return [...estado("Tu proyecto, como está hoy", linea),
      boton(esAyer(a) ? "Volver a la versión de ayer" : `Volver a como estaba el ${dia(a)}`,
        () => volver(id, d.ayer.id, esAyer(a) ? "Volviendo a ayer…" : `Volviendo al ${dia(a)}…`)),
      mensaje(x), aviso(x), filas(id, d)];
  }

  function pintar(ctx) {
    actual = ctx;
    const id = ctx.det.id, x = de(id);
    // Lo pintado puede ser de hace un rato (Claude sigue trabajando): se enseña y se vuelve a pedir.
    if (!x.at || Date.now() - x.at > FRESCO_MS) cargar(id);
    return h("section", { class: "pp-bloque", "data-bloque": "versiones" },
      // El nombre, junto al título: desde «Más» las pestañas quedan fuera de la vista y es un toque.
      h("header", { class: "pp-bcab" }, h("h3", {}, "Volver atrás"), h("p", { class: "pp-nota" }, ctx.det.name)),
      h("div", { class: "pp-vv" }, ...contenido(id)));
  }

  // --- las hojas ---------------------------------------------------------------------------------------

  let hoja = null;
  function cerrar() {
    if (!hoja) return;
    const vieja = hoja;
    hoja = null;
    if (vieja.open) vieja.close();
    vieja.remove();
  }
  // Devuelve cómo rehacer su contenido; `null` si ya se cerró (una respuesta que llega tarde no la reabre).
  function abrir(titulo) {
    cerrar();
    const cab = h("h2", {}, titulo), cuerpo = h("div", { class: "pp-hoja-d" });
    const d = h("dialog", { class: "pp-hoja", "aria-label": titulo },
      h("header", {}, cab, h("button", { class: "btn pp-hoja-x", type: "button", "aria-label": "Cerrar", onclick: cerrar }, "✕")), cuerpo);
    d.addEventListener("close", () => { if (hoja === d) cerrar(); });
    d.addEventListener("click", (e) => { if (e.target === d) cerrar(); });
    document.body.appendChild(d);
    hoja = d;
    d.showModal();
    return (nuevoTitulo, ...hijos) => {
      if (hoja !== d) return false;
      cab.textContent = nuevoTitulo; d.setAttribute("aria-label", nuevoTitulo);
      poner(cuerpo, ...hijos);
      return true;
    };
  }

  const TIPOS = { turno: "Cambios de Claude", antes: "Antes de que Claude empezara", "antes-de-volver": "Antes de volver atrás", "a-medias": "Vuelta a medias", deshecha: "Volviste atrás" };
  function hojaVersiones(id) {
    const x = de(id), v = x.datos.versiones;
    const pon = abrir("Versiones");
    const item = (ver, i) => {
      const d = new Date(ver.fecha);
      const que = v.length < MAX_LISTA && i === v.length - 1 ? "Primera versión" : ver.tipo.startsWith("vuelta:") ? "Volviste atrás" : TIPOS[ver.tipo] || "";
      const nombre = esHoy(d) ? `Volviendo a hoy a las ${hora(d)}…` : esAyer(d) ? `Volviendo a ayer a las ${hora(d)}…` : `Volviendo al ${dia(d)}…`;
      const texto = h("span", { class: "pp-vv-v" }, cuando(d), h("small", {}, que));
      return i === 0 && !x.datos.cambiado
        ? h("div", { class: "pp-vv-fila" }, texto, h("span", { class: "pp-vv-d" }, "Ahora"))
        : h("button", { class: "pp-vv-fila", type: "button", onclick: () => { cerrar(); volver(id, ver.id, nombre); } }, texto, h("span", { class: "pp-vv-d ir" }, "Volver a esta"));
    };
    pon("Versiones", h("div", { class: "pp-vv-caja" }, ...v.map(item)), aviso(x), h("p", { class: "pp-nota" }, "Tampoco se guardan los archivos de más de 10 MB."));
  }

  function hojaCopia(id) {
    const x = de(id);
    const pon = abrir("Copia en otra carpeta");
    // Mientras se envía no se puede pulsar otra cosa: «Cancelar» ya no cancelaría nada.
    let enviando = false;
    const btn = (texto, alPulsar) => h("button", { class: "btn pp-vv-btn", type: "button", onclick: () => { if (!enviando) alPulsar(); } }, texto);
    const nota = (texto) => h("p", { class: "pp-nota" }, texto);
    const caja = (nombre, debajo) => h("div", { class: "pp-vv-caja" }, h("div", { class: "pp-vv-fila" }, h("span", { class: "pp-vv-v" }, nombre, h("small", {}, debajo))));
    const nombreDe = (r) => r.split("/").filter(Boolean).pop() || r;
    const fallo = (e) => (sinPc(e) ? "Tu ordenador no contesta" : detalle(e) || "No se pudo. Vuelve a probar.");

    async function guardar(carpeta, alFallar) {
      enviando = true;
      x.gen = (x.gen || 0) + 1;
      document.querySelectorAll(".pp-hoja .pp-vv-btn").forEach((b) => { b.disabled = true; });
      try {
        x.datos = await api(`${ruta(id)}/copia`, { metodo: "PUT", cuerpo: carpeta === null ? { carpeta } : { carpeta, confirmado: true }, limiteMs: LIMITE_VOLVER_MS });
        x.error = null; enviando = false;
        repintar(id);
        inicio();
      } catch (e) { enviando = false; alFallar(fallo(e)); }
    }
    function inicio(error) {
      const c = x.datos.copia || {};
      if (!c.carpeta) {
        pon("Copia en otra carpeta", h("p", {}, "Si este equipo se estropea, las versiones se pierden. Puedes guardar una copia en otra carpeta: un disco, o una que se sincronice con tu nube."),
          btn("Elegir carpeta", () => elegir(null)));
        return;
      }
      const mal = error || c.error;
      pon("Copia en otra carpeta",
        caja(nombreDe(c.carpeta), mal || (c.hecha ? `Copiada ${cuando(new Date(c.hecha))}` : "")),
        mal ? btn("Elegir otra carpeta", () => elegir(null)) : nota("Para recuperar el proyecto desde la copia, pídeselo a Claude."),
        btn("Dejar de copiar", () => guardar(null, inicio)),
        mal ? null : nota("Lo ya copiado no se borra."));
    }
    async function elegir(donde) {
      if (!pon("Elegir carpeta", h("div", { class: "loading local", role: "status" }, "Mirando tus carpetas…"))) return;
      let c;
      try { c = await api("/api/bienvenida/carpetas", { metodo: "POST", cuerpo: donde ? { ruta: donde } : {}, limiteMs: LIMITE_MS }); }
      catch (e) { pon("Elegir carpeta", h("p", { class: "aj-aviso mal", role: "alert" }, fallo(e)), btn("Reintentar", () => elegir(donde))); return; }
      pon("Elegir carpeta",
        c.arriba !== null ? h("button", { class: "tlink pp-vv-subir", type: "button", onclick: () => elegir(c.arriba) }, `‹ Subir · ${c.corta}`) : null,
        c.carpetas.length
          ? h("div", { class: "pp-vv-caja" }, ...c.carpetas.map((k) => h("button", { class: "pp-vv-fila", type: "button", onclick: () => elegir(k.ruta) }, h("span", { class: "pp-vv-v" }, k.nombre), h("span", { class: "pp-vv-d" }, "›"))))
          : nota("Aquí no hay más carpetas."),
        c.arriba !== null ? btn("Usar esta", () => confirmar(c.ruta)) : null);
    }
    // Su sí: solo este botón enciende la copia.
    function confirmar(carpeta, error) {
      pon("¿Copiar ahí?", caja(nombreDe(carpeta), carpeta),
        h("p", {}, "Scroll Builder dejará ahí un archivo con las versiones de este proyecto y lo pondrá al día solo."),
        nota("Lleva lo que haya escrito dentro de tus archivos. Si esa carpeta se sincroniza con una nube, la copia sale de este equipo."),
        error ? h("p", { class: "aj-aviso mal", role: "alert" }, error) : null,
        btn("Sí, copiar ahí", () => guardar(carpeta, (m) => confirmar(carpeta, m))),
        btn("Cancelar", () => inicio()));
    }
    inicio();
  }

  // --- al volver a mirar ---------------------------------------------------------------------------------
  // `limpiar`: solo al cambiar de vista; al volver de otra app el resultado tiene que seguir ahí.
  function alVolver(limpiar) {
    const viejo = limpiar && actual && actual.det ? de(actual.det.id).msg : null; // el de antes: uno que salga ya mismo se queda
    setTimeout(() => {
      const n = document.querySelector('.pp [data-bloque="versiones"]');
      if (n && n.offsetWidth > 0 && actual && actual.det) { const x = de(actual.det.id); if (viejo && x.msg === viejo) x.msg = null; cargar(actual.det.id); }
    }, 100);
  }
  window.BandejaExt.alCambiarVista(() => { cerrar(); alVolver(true); });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") alVolver(false); });

  SBPP.bloque({ id: "versiones", orden: 10, guarda: false, pintar });
})();
