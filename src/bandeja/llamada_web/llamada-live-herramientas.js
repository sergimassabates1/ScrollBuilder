"use strict";
// Las herramientas de la voz de Gemini Live que tocan el Mazo, las tareas, las conversaciones, las preferencias y las
// integraciones. Lo pesado está en el servidor (`bandeja.llamada.herramientas`): aquí solo se mueve la
// pantalla (la Bandeja en mazo pone arriba la tarjeta de la que se habla, se abre la conversación) y
// se retiene unos segundos lo que no se deshace, para que «deshaz» lo cancele.
//
// `crear(deps)` devuelve las herramientas con todo lo del navegador inyectado (`api`, `sbm`, `ext`,
// `timer`…): así tests/js/llamada-live-herramientas.test.js las ejercita con `node --test`.
//
// Una extensión suma las suyas con `live.ordenes(def)` (`deps.extras`), sobre la misma cola, el mismo «deshaz» y el
// mismo «sí»: `{nombre, cuerpo(args), sinRespuesta}` es una herramienta cuya ruta es `/api/llamada/live/<nombre>`
// (devuelve el plan, como la del Feed); `verbos` son los de sus acciones («Cambio», «Pauso»…) y `campos` lo que sus
// acciones del Feed leen además de los de serie.
(function (root) {
  const TOPE_PINTAR_MS = 1500;
  const TARDE = Symbol("tarde");
  const NOMBRES = ["mazo", /*id*/"tarea", "abrir_conversacion", "preferencia", "conversaciones", "integraciones"];
  const DESHACER_VENTANA_MS = 30000; // lo último que se hizo se puede deshacer unos segundos
  const CONFIRMAR_VENTANA_MS = 20000; // la pregunta «¿lo hago?» de un audio dudoso caduca sola

  // Lo que la voz va a hacer, en primera persona (la cabecera de la llamada, el suelo de la carta y la pantalla completa).
  const VERBOS = { elegir: "Elijo", aceptar: "Acepto", responder: "Respondo", descartar: "Descarto", decide_equipo: "Lo decide el equipo", mas_tarde: "Dejo para luego" };
  const LETRAS = "ABCDEFGHIJ";
  // «Elijo B · Voz local»: el verbo, la letra de la opción (la de la pantalla) y su nombre.
  function textoRetenido(accion, opcion, corto) {
    const letra = Number.isInteger(opcion) && opcion > 0 ? LETRAS[opcion - 1] || "" : "";
    const nombre = String(corto || "").trim();
    if (accion === "decide_equipo") return VERBOS.decide_equipo;
    return `${VERBOS[accion] || "Hago"}${letra ? ` ${letra}` : ""}${nombre ? ` · ${nombre}` : ""}`;
  }
  // Lo que dice el suelo de la carta cuando ya se envió («Enviada: B · Voz local»).
  function textoEnviado(accion, opcion, corto) {
    const letra = Number.isInteger(opcion) && opcion > 0 ? LETRAS[opcion - 1] || "" : "";
    const nombre = String(corto || "").trim();
    if (accion === "elegir" || accion === "aceptar") return `Enviada: ${[letra, nombre].filter(Boolean).join(" · ")}`;
    if (accion === "decide_equipo") return "Enviada: lo decide el equipo";
    if (accion === "responder") return "Enviada: tu respuesta";
    if (accion === "descartar") return `Descartada${nombre ? `: ${nombre}` : ""}`;
    if (accion === "mas_tarde") return `Para luego${nombre ? `: ${nombre}` : ""}`;
    return "Hecho";
  }

  // El cuerpo que se manda a `POST /api/llamada/live/mazo`: lo que dijo la voz y la tarjeta visible. `pantalla`: lo que el
  // Mazo de cartas tiene pintado (`orden`: los montones y sus claves, en el orden que se ve; `monton`: el abierto); el servidor no reordena.
  // `extra`: `nombrada` (la carta que la voz acaba de nombrar), `reciente` (las últimas frases de la persona) y `campos` (los de las extensiones).
  function cuerpoMazo(args, visible, dicho, pantalla, extra) {
    const c = { accion: String((args && args.accion) || ""), actual: visible || null };
    if (extra && extra.nombrada) c.nombrada = extra.nombrada;
    if (extra && extra.reciente) c.reciente = extra.reciente;
    if (pantalla && Array.isArray(pantalla.orden) && pantalla.orden.length) { c.orden = pantalla.orden; if (pantalla.monton) c.monton = pantalla.monton; }
    // Lo último que el modelo transcribió de la persona: el servidor lo usa para pedir confirmación si el audio es dudoso.
    if (typeof dicho === "string" && dicho) c.dicho = dicho;
    // `cuando`: «mañana», «el lunes»; `proyecto`, `tipo` y `tema` filtran al navegar; `estado` es de `volver`.
    for (const k of ["ref", "posicion", "opcion", "texto", /*id*/"cuando", /*id*/"proyecto", "tipo", "estado", "tema", "carta", ...((extra && extra.campos) || [])]) {
      const v = args ? args[k] : undefined;
      if (v !== undefined && v !== null && v !== "") c[k] = v;
    }
    return c;
  }

  // Conversaciones e integraciones: el servidor solo devuelve el plan (la petición a una ruta que ya existe, su
  // deshacer, si hay que esperar o pedir «sí»); aquí se ejecuta con la sesión de la persona.
  const RUTAS_GESTION = { conversaciones: "/api/llamada/live/conversaciones", integraciones: "/api/llamada/live/integraciones" };
  const CAMPOS_GESTION = {
    conversaciones: ["accion", "ref", "id", "posicion", /*id*/"proyecto", "texto"],
    integraciones: ["accion", "integracion", "importe"],
  };

  function cuerpoGestion(nombre, args, sesion) {
    const c = {};
    for (const k of CAMPOS_GESTION[nombre] || []) {
      const v = args ? args[k] : undefined;
      if (v !== undefined && v !== null && v !== "") c[k] = v;
    }
    if (nombre === "conversaciones" && sesion) c.actual = sesion; // «esta»: la conversación abierta
    return c;
  }

  // Lo que devuelve un proveedor al probar nunca llega a la voz tal cual: nada que parezca una clave o un enlace.
  function limpio(texto, max) {
    return String(texto == null ? "" : texto).replace(/[A-Za-z0-9_\-./+=]{24,}/g, "…").slice(0, max || 110);
  }

  function crear(d) {
    const timer = d.timer || { set: (f, ms) => setTimeout(f, ms), clear: (t) => clearTimeout(t) };
    const ahora = d.ahora || (() => Date.now());
    const E = { pendiente: null, ultimo: null, duda: null, enCurso: null, nombrada: null, ordenes: 0, cola: Promise.resolve() };
    const ext = () => d.ext() || {};
    const extras = () => (d.extras ? d.extras() : []);
    const cartas = () => { try { return (d.cartas && d.cartas()) || null; } catch (_) { return null; } };
    // La carta abierta en el Mazo de cartas es lo que se ve (la voz no opera sobre ninguna otra pantalla).
    const visible = () => { try { const c = cartas(); return (c && c.estado && c.estado().actual) || null; } catch (_) { return null; } };
    // Lo que el Mazo tiene pintado: los montones y sus claves en el orden de la pantalla, y el montón abierto.
    const pantalla = () => { try { const c = cartas(); if (!c || !c.orden) return null; return { orden: c.orden(), monton: (c.estado && c.estado().monton) || "" }; } catch (_) { return null; } };
    // Un aviso tranquilo: si la carta está delante, en su suelo (una sola línea); si no, el aviso de la app. «Entendido» no es una alarma.
    const avisar = (texto) => {
      try { const c = cartas(); if (c && c.aviso && c.aviso(texto)) return; } catch (_) { /* nada */ }
      try { if (ext().avisoBreve) ext().avisoBreve(texto, true); } catch (_) { /* nada */ }
    };
    // La pantalla de la llamada repinta lo pendiente (la opción marcada y su cuenta atrás) en cuanto cambia.
    const cambio = () => { try { if (d.alCambiarPendiente) d.alCambiarPendiente(); } catch (_) { /* nada */ } };
    // Repintar la pantalla nunca deja muda a la voz: se espera como mucho `TOPE_PINTAR_MS` y la recarga sigue sola. Una recarga
    // lenta en el móvil dejó una «siguiente» en cola detrás de lo anterior y sin contestar (SB-823).
    const conTope = (promesa) => new Promise((ok) => {
      const tm = setTimeout(() => ok(TARDE), TOPE_PINTAR_MS);
      Promise.resolve(promesa).then((v) => { clearTimeout(tm); ok(v); }, () => { clearTimeout(tm); ok(false); });
    });
    const recargar = async () => { try { if (ext().cargarBandeja) await ext().cargarBandeja(); } catch (_) { /* la próxima recarga lo trae */ } };
    const refrescar = () => conTope(recargar()); // la voz no espera más; la carta contestada sí (`despues: recargar`)

    // La pantalla va a la pestaña «Mazo» y abre esa carta en su montón (también si la voz no puede resolverla: queda a la vista).
    // El Mazo es uno: la voz abre y recorre cartas con `SBCARTAS` y nunca mueve la pestaña «Bandeja».
    function mostrar(key) {
      if (!key) return;
      try { if (ext().irA) ext().irA("cartas"); } catch (_) { /* nada */ }
      try { const c = cartas(); if (c && c.abrir) c.abrir(key); } catch (_) { /* nada */ }
    }

    // `ruta`: qué herramienta del servidor hace lo pactado (`mazo` o la de una extensión); lo retenido y lo que espera un «sí» la guardan.
    async function ejecutar(compromiso, ruta, etiqueta) {
      ruta = ruta || "mazo";
      // El orden de la pantalla también al ejecutar: «la siguiente» tras contestar es la del montón que se ve.
      const pant = ruta === "mazo" ? pantalla() : null;
      const r = await d.api(`/api/llamada/live/${ruta}`, { metodo: "POST", cuerpo: { ...compromiso, ejecutar: true, ...(ruta === "mazo" && llamadaId() ? { llamada: llamadaId() } : {}), ...(pant && pant.orden && pant.orden.length ? { orden: pant.orden, monton: pant.monton } : {}) } });
      // Lo que era N1 se ha vuelto N2 mientras esperaba: el servidor ya no lo hace sin un «sí»; queda una duda abierta.
      if (r && r.plan && r.confirmar) { abrirDuda(r, ruta); return r; }
      if (r && r.ok) {
        E.ultimo = { deshacer: r.deshacer || null, key: r.key || null, at: ahora(), ruta };
        // la tarjeta de delante se ve decidida (sello y salida) antes de recargar; si no está delante, se recarga sin más.
        let vista = false, pintando = null;
        try {
          const c = ruta === "mazo" && r.key ? cartas() : null;
          const accion = compromiso && compromiso.accion;
          // Tras el envío la carta sigue 30 s con «Enviada: B · Voz local»; solo lleva «Deshacer» si lo hecho se puede deshacer (una
          // respuesta a una pregunta no: por eso se retiene antes). Es el único «Deshacer»: el de la llamada.
          if (c && c.resuelta) vista = await conTope(pintando = Promise.resolve(c.resuelta(r.key, { accion, hasta: r.hasta, texto: sinSiguiente(r), despues: recargar, enviada: textoEnviado(accion, compromiso && compromiso.opcion, etiqueta), alDeshacer: r.deshacer ? () => { deshacer().catch(() => null); } : null })));
        } catch (_) { /* nada */ }
        if (!vista) await refrescar();
        if (r.siguiente) {
          mostrar(r.siguiente);
          E.nombrada = r.siguiente;
          const n = E.ordenes;
          // La recarga iba lenta: la siguiente puede no estar aún en la pantalla, así que se abre otra vez al llegar.
          if (vista === TARDE && pintando) pintando.then(() => {
            const c = cartas(), abierto = !(c && c.estado && (c.estado() || {}).abierto === false);
            if (E.ordenes === n && E.nombrada === r.siguiente && abierto) mostrar(r.siguiente); // ni otra orden ni se ha ido
          }, () => null);
        }
      } else if (r && r.key) mostrar(r.key);
      return r || { ok: false, texto: "No he podido hacerlo." };
    }

    // Lo que se ve en el pie de la carta (una línea): lo hecho, sin la descripción de la carta siguiente que va a la voz.
    function sinSiguiente(r) {
      const t = String((r && r.texto) || "");
      return r && r.siguiente_texto ? t.replace(r.siguiente_texto, "").replace(/\s+/g, " ").trim() : t;
    }

    function retenerEnCarta(p, ms) {
      try {
        const c = cartas();
        const acc = p.compromiso || {};
        if (!c || !c.retener || !p.key) return false;
        return !!c.retener(p.key, {
          opcion: Number.isInteger(acc.opcion) ? acc.opcion : null, accion: acc.accion || "", texto: textoRetenido(acc.accion, acc.opcion, p.corto), ms,
          alVencer: () => (E.pendiente === p ? confirmarPendiente(true) : null),
          alDeshacer: () => { deshacer().catch(() => null); },
          // La persona tocó algo en la carta: manda su mano y lo retenido se cancela sin enviar nada.
          alCancelar: () => { if (E.pendiente === p) { E.pendiente = null; cambio(); } },
          // Se cerró la carta con la cuenta en marcha: sigue la llamada, con el tiempo que quedaba.
          alSoltarse: (resto) => { if (E.pendiente === p) { p.enCarta = false; p.t = timer.set(() => { confirmarPendiente(true); }, resto); cambio(); } },
        });
      } catch (_) { return false; }
    }

    // Pasado el tiempo (o al hablar de otra cosa, o al colgar) lo retenido se hace: es lo que pidió la persona.
    // `E.enCurso` guarda lo que se está haciendo ya (sin `E.pendiente`): un «deshaz» que llegue ahora espera a que acabe
    // y deshace ESO, no lo anterior.
    // `porVencer`: se acabó la espera. Si lo empuja otra orden (o se cuelga), esa orden ya trae su propia respuesta a la voz.
    async function confirmarPendiente(porVencer) {
      const p = E.pendiente;
      if (!p) return null;
      E.pendiente = null;
      if (p.t) timer.clear(p.t);
      if (p.enCarta) { try { const c = cartas(); if (c && c.enviando) c.enviando(p.key); } catch (_) { /* nada */ } } // la carta deja de contar y no ofrece un «Deshacer» que ya no cancela
      cambio();
      const run = hacerRetenido(p, porVencer === true);
      E.enCurso = run;
      try { return await run; } finally {
        if (E.enCurso === run) E.enCurso = null;
        // Si no llegó a enviarse (error, ya contestada, pide un «sí»), la carta suelta la marca: no se queda «enviando…» para siempre.
        if (p.enCarta) { try { const c = cartas(); if (c && c.soltar) c.soltar(p.key); } catch (_) { /* nada */ } }
      }
    }

    async function hacerRetenido(p, porVencer) {
      const nombre = p.nombre || p.ruta || "mazo";
      const args = p.compromiso || p.args || {};
      try {
        const r = p.correr ? { ok: true, texto: await p.correr() } : await ejecutar(p.compromiso, p.ruta, p.corto);
        // La voz ya contestó: el resultado se ve en pantalla y queda en los eventos de la llamada.
        d.evento("herramienta", { nombre, args, resultado: r.texto, diferido: true });
        avisar(sinSiguiente(r));
        // la voz ya había contestado «hecho»; la carta nueva se la cuenta ahora, sin que la persona mire el móvil ni lo pida.
        if (porVencer && r && r.ok && r.siguiente_texto && d.decir) { try { d.decir(r.siguiente_texto); } catch (_) { /* nada */ } }
        return r;
      } catch (e) {
        const texto = `No se pudo hacer: ${limpio(e && e.message) || "error"}`;
        d.evento("herramienta", { nombre, args, resultado: texto, diferido: true });
        avisar(texto);
        return null;
      }
    }

    const dicho = () => { try { return d.dicho ? d.dicho() : null; } catch (_) { return null; } };
    // las últimas frases de la persona (su comentario sale de ahí) y la llamada a la que se enlazan sus valoraciones.
    // La marca de la última frase de la persona (su número y su texto): un «Sí.» repetido es otra frase con el mismo texto.
    const marcaDicho = () => { try { return d.dichoMarca ? d.dichoMarca() : null; } catch (_) { return null; } };
    const reciente = () => { try { return d.reciente ? d.reciente() : null; } catch (_) { return null; } };
    const llamadaId = () => { try { return d.llamada ? d.llamada() : ""; } catch (_) { return ""; } };
    // «Deshecho» en el suelo de la carta (quita la marca y el «Enviada…»); `false` si la carta no está delante.
    const deshecho = (texto, key) => { try { const c = cartas(); return !!(c && c.deshecho && c.deshecho(texto, key)); } catch (_) { return false; } };

    // Audio dudoso: nada se hace hasta oír «sí»; otra frase, «deshaz» o el tiempo lo cancelan.
    function soltarDuda() {
      const x = E.duda;
      if (!x) return null;
      E.duda = null;
      timer.clear(x.t);
      return x;
    }

    // El «sí» tiene que ser de la persona: una frase suya nueva (distinta de la que dudó) y afirmativa. Así la voz no se confirma
    // sola ni con el eco de su propio «Dime sí».
    const AFIRMA = /(^|[^a-záéíóúñ])(sí|si|vale|ok|okay|hazlo|házlo|dale|venga|adelante|claro|correcto|confirmo|confirmado|exacto)([^a-záéíóúñ]|$)/i;
    const DESCARTA = /desc[aá]rt|qu[ií]t|borr/i;
    const NO_DESCARTA = /(^|[^a-záéíóúñ])no\s+(?:[a-záéíóúñ]+\s+){0,2}(?:desc[aá]rt|qu[ií]t|borr)/i; // «sí, pero no la descartes»
    // Con la app en inglés (`<html lang="en">`) el «sí» es más estricto: TODA la frase tiene que ser afirmativa («ok, forget it» no lo es).
    // Una palabra de fuera de la lista, en cualquier alfabeto, o una pregunta y no se confirma: se vuelve a pedir.
    const SOLO_SI = /^[^\p{L}\p{N}?？؟]*(?:(?:uh|um|oh|well|and|then|please|thanks|thank you|yes|yeah|yep|yup|sure|okay|ok|correct|exactly|perfect|great|absolutely|definitely|of course|i confirm|confirmed|confirm|go ahead|go for it|do it|do that|send it|i['’]m sure|that['’]s (?:right|correct|it)|(?:dismiss|discard|delete|remove)(?: (?:it|that|this card|the card))?)(?![\p{L}\p{N}'’])[^\p{L}\p{N}?？؟]*)+$/iu;
    const YES = /(?<![\p{L}\p{N}])(yes|yeah|yep|yup|sure|okay|ok|correct|confirm|confirmed|go ahead|go for it|do it|do that|send it|absolutely|definitely|of course|that['’]s (?:right|correct|it)|exactly|perfect)(?![\p{L}\p{N}])/iu;
    const DISMISS = /dismiss|discard|remove|delete/i;
    const ingles = () => (d.ingles !== undefined ? d.ingles : typeof document !== "undefined" && document.documentElement.lang === "en");
    const esSi = (t) => typeof t === "string" && (ingles() ? SOLO_SI.test(t) && YES.test(t) : AFIRMA.test(t));
    const esDescarte = (t) => (ingles() ? DISMISS.test(t) : DESCARTA.test(t) && !NO_DESCARTA.test(t));

    // La pregunta «¿lo hago?» queda abierta: solo un «sí» nuevo de la persona la contesta (`confirmar`); caduca sola.
    function abrirDuda(r, ruta, extra) {
      d.evento("herramienta", { nombre: ruta, args: r.compromiso, resultado: r.texto, dudoso: r.dudoso || true });
      E.duda = { compromiso: r.compromiso, ruta, corto: r.corto || "", exige: r.exige || null, dicho: dicho(), marca: marcaDicho(), t: timer.set(() => { E.duda = null; }, CONFIRMAR_VENTANA_MS), ...(extra || {}) };
    }

    async function confirmar() {
      const x = E.duda;
      if (!x) return "No hay nada que confirmar.";
      const ahora_ = dicho();
      const marca = marcaDicho();
      const repetida = marca != null && x.marca != null ? marca === x.marca : ahora_ === x.dicho;
      if (!esSi(ahora_) || repetida) return "Aún no te he oído decir sí: dime «sí» si quieres que lo haga.";
      // descartar una carta con pregunta pide «sí, descártala»; un «sí» o «no» suelto es la respuesta a la pregunta.
      if (x.exige === "descartar" && !esDescarte(ahora_)) return "Para descartarla di «sí, descártala»; un «sí» o un «no» solo contesta la pregunta.";
      soltarDuda();
      if (x.deshacer) return hacerDeshacer(x.deshacer); // deshacer algo que pedía un «sí»
      if (x.correr) { // conversaciones e integraciones: lo que pedía un «sí» se ejecuta ahora
        const texto = await x.correr();
        d.evento("herramienta", { nombre: x.nombre, args: x.args || {}, resultado: texto, confirmado: true });
        return texto;
      }
      // Lo que pide un «sí» (N2) lleva `confirmado`: el servidor no lo hace sin él. Solo se pone aquí, tras oírlo.
      const r = await ejecutar((x.ruta && x.ruta !== "mazo") || x.exige ? { ...x.compromiso, confirmado: true } : x.compromiso, x.ruta, x.corto);
      d.evento("herramienta", { nombre: x.ruta || "mazo", args: x.compromiso, resultado: r.texto, confirmado: true });
      return r.texto;
    }

    // la voz es una vista más del Mazo; lo que ejecuta lo apunta el servidor y lo que deshace, aquí. Medir no estropea nada.
    const apuntarDeshacer = (key) => {
      if (!key) return;
      try { Promise.resolve(d.api("/api/mazo/vista", { metodo: "POST", cuerpo: { vista: "voz", accion: "deshacer", key } })).catch(() => null); } catch (_) { /* nada */ }
    };

    async function deshacer() {
      // «Deshaz» mientras lo retenido se está ejecutando: se espera a que acabe y se deshace ESO.
      if (E.enCurso) {
        const r = await E.enCurso.catch(() => null);
        if (!E.duda && !(r && r.ok)) return "Lo que iba a hacer no llegó a hacerse: no hay nada que deshacer.";
      }
      if (soltarDuda()) {
        avisar("Cancelado: no he hecho nada.");
        return "Cancelado: no he hecho nada.";
      }
      const p = E.pendiente;
      if (p) {
        E.pendiente = null;
        if (p.t) timer.clear(p.t);
        if (p.key && (!p.ruta || p.ruta === "mazo")) apuntarDeshacer(p.key);
        cambio();
        // En la carta: la marca se va, el aviso dice «Deshecho» 2 s y la misma carta sigue ahí. Fuera de ella, la carta vuelve a verse.
        if (!(p.enCarta && deshecho("Deshecho", p.key))) { mostrar(p.key); avisar("Cancelado: no he hecho nada."); }
        return "Cancelado: no he hecho nada.";
      }
      const u = E.ultimo;
      if (u && ahora() - u.at <= DESHACER_VENTANA_MS && u.deshacer) {
        // Volver atrás puede ser N2 (subir de nuevo el tope por debajo de lo que se usa): se pregunta antes.
        if (u.deshacer.confirmar) {
          const r = { compromiso: { accion: "deshacer" }, texto: u.deshacer.confirmar };
          abrirDuda(r, u.ruta || "mazo", { deshacer: u });
          avisar(r.texto);
          return u.deshacer.confirmar;
        }
        return hacerDeshacer(u);
      }
      return "Eso ya no se puede deshacer desde aquí.";
    }

    async function hacerDeshacer(u) {
      E.ultimo = null;
      if (Array.isArray(u.deshacer)) { // conversaciones e integraciones: una o dos peticiones que lo revierten
        for (const q of u.deshacer) await d.api(q.url, { metodo: q.metodo || "POST", cuerpo: q.cuerpo || {} });
        await refrescar();
        return u.textoDeshecho || "Deshecho.";
      }
      await d.api(u.deshacer.url, { metodo: u.deshacer.metodo || "POST", cuerpo: u.deshacer.body });
      if (!u.deshecho) apuntarDeshacer(u.key); // «vuelve a la que dejé» no era una resolución
      await refrescar();
      mostrar(u.key); // la carta vuelve al mazo en su sitio
      if (!deshecho(u.deshacer.texto || "Deshecho", u.key)) avisar(u.deshacer.texto || "");
      return u.deshacer.texto || u.deshecho || "Deshecho: la tarjeta ha vuelto al Feed.";
    }

    // Gemini puede mandar dos órdenes en el mismo mensaje: se atienden una detrás de otra, para que la segunda
    // no pise a la primera mientras esta espera su cuenta atrás.
    function mazo(args) {
      const run = E.cola.then(() => mazoUna(args));
      E.cola = run.catch(() => null);
      return run;
    }

    async function mazoUna(args) {
      E.ordenes++;
      const accion = String((args && args.accion) || "");
      if (accion === "deshacer") return deshacer();
      if (accion === "confirmar") return confirmar();
      return orden("mazo", cuerpoMazo(args, visible(), dicho(), pantalla(), { nombrada: E.nombrada, reciente: reciente(), campos: extras().flatMap((x) => x.campos || []) }), "No he podido leer el Feed.");
    }

    // Lo que cambia algo (el Feed o la herramienta de una extensión): el servidor devuelve el plan y aquí se retiene `espera_s` segundos
    // («deshaz» lo cancela), se pregunta «¿lo hago?» si pide un «sí» (`confirmar`) o se hace ya.
    async function orden(ruta, cuerpo, sinRespuesta) {
      soltarDuda(); // otra orden: la pregunta de antes caduca
      await confirmarPendiente(); // otra orden: lo anterior se da por bueno
      const r = await d.api(`/api/llamada/live/${ruta}`, { metodo: "POST", cuerpo });
      // «Vuelve a la que dejé»: ya está hecho (se recupera al momento) y «deshaz» la aparta otra vez.
      if (r && r.hecho) {
        E.ultimo = { deshacer: r.deshacer || null, key: r.key || null, at: ahora(), ruta, deshecho: "Deshecho: ha vuelto a apartarse." };
        await refrescar();
        if (r.key) mostrar(r.key);
        avisar(r.texto);
        return r.texto;
      }
      if (r && r.key) { mostrar(r.key); E.nombrada = r.key; } // la que la voz acaba de nombrar: la única, junto con la visible, que se puede valorar
      // Lo que la voz no resuelve (estrellas, reparto, permisos, imágenes, lo legal o irreversible) se queda a la vista, sin marcar nada.
      if (r && r.key && r.ok === false && r.motivo) { try { const c = cartas(); if (c && c.aviso) c.aviso("La decides tú en pantalla", true); } catch (_) { /* nada */ } }
      if (r && r.vista && d.irAVista) { try { d.irAVista(r.vista); } catch (_) { /* nada */ } }
      if (!r || !r.plan) return (r && r.texto) || sinRespuesta;
      // Con una espera, la cabecera flotante ya enseña qué se hará y cuánto queda: el aviso de arriba solo lo repetiría
      // (y taparía las pestañas). Sin espera (una pregunta o un «Hecho») sí se avisa.
      if (!r.espera_s || r.confirmar) avisar(r.texto);
      if (r.confirmar) {
        abrirDuda(r, ruta);
        return r.texto;
      }
      if (!r.espera_s) {
        const h = await ejecutar(r.compromiso, ruta, r.corto);
        return h.texto;
      }
      const p = { compromiso: r.compromiso, ruta, key: r.key, corto: r.corto || "", texto: r.texto, vence: ahora() + r.espera_s * 1000, t: null, enCarta: false };
      E.pendiente = p;
      // Un solo temporizador: si la carta está delante, es el de la carta (marca la opción y pone «Elijo B · Voz local · en 10 s»
      // con su «Deshacer»); si no, la llamada retiene en la pastilla.
      p.enCarta = ruta === "mazo" && retenerEnCarta(p, r.espera_s * 1000);
      if (!p.enCarta) p.t = timer.set(() => { confirmarPendiente(true); }, r.espera_s * 1000);
      cambio();
      return r.texto;
    }

    // Las herramientas de las extensiones: misma cola, mismo «deshaz» y mismo «sí» que el Feed.
    function deExtension(def, args) {
      const run = E.cola.then(() => deExtensionUna(def, args));
      E.cola = run.catch(() => null);
      return run;
    }

    async function deExtensionUna(def, args) {
      const accion = String((args && args.accion) || "");
      if (accion === "deshacer") return deshacer();
      if (accion === "confirmar") return confirmar();
      return orden(def.nombre, def.cuerpo(args || {}), def.sinRespuesta || "No he podido con eso.");
    }

    // Subir o bajar la prioridad de una tarea del tablero o posponerla: se hace al momento y «deshaz» la deja
    // como estaba. No toca el Mazo ni mueve la pantalla; si había algo retenido, se da por bueno antes (como en `mazo`).
    function tarea(args) {
      const run = E.cola.then(() => tareaUna(args));
      E.cola = run.catch(() => null);
      return run;
    }

    async function tareaUna(args) {
      soltarDuda();
      await confirmarPendiente();
      const cuerpo = {};
      for (const k of ["accion", "id", "ref", "sentido", "nivel", /*id*/"cuando"]) {
        const v = args ? args[k] : undefined;
        if (v !== undefined && v !== null && v !== "") cuerpo[k] = v;
      }
      const r = await d.api("/api/llamada/live/tarea", { metodo: "POST", cuerpo });
      if (r && r.hecho) {
        E.ultimo = { deshacer: r.deshacer || null, key: null, at: ahora(), deshecho: "Deshecho: la tarea ha vuelto a como estaba." };
        avisar(r.texto);
        await refrescar();
      }
      return (r && r.texto) || "No he podido cambiar la tarea.";
    }

    // «abre la conversación de esto» = la de la carta que se ve (`esta_tarjeta`). Sin carta abierta, no hay de qué hablar.
    function cartaVisible(args) {
      if (!args || args.esta_tarjeta !== true) return null;
      let e = null;
      try { const c = cartas(); e = c && c.estado ? c.estado() : null; } catch (_) { e = null; }
      if (!e || !e.actual) return { titulo: "" };
      return { sesion: e.actualSesion || "", tarea: e.actualTarea || "", titulo: e.actualTitulo || "" };
    }

    async function abrirConversacion(args) {
      const cuerpo = {};
      for (const k of ["ref", /*id*/"proyecto", "posicion", "id"]) {
        const v = args ? args[k] : undefined;
        if (v !== undefined && v !== null && v !== "") cuerpo[k] = v;
      }
      const llamada = d.llamada ? d.llamada() : "";
      if (llamada) cuerpo.llamada = llamada; // la llamada sigue la conversación y cuenta lo que hace en segundo plano
      const carta = cartaVisible(args);
      if (carta) cuerpo.carta = carta;
      const r = await d.api("/api/llamada/live/conversacion", { metodo: "POST", cuerpo });
      if (!r || !r.sesion) return (r && r.texto) || "No encuentro esa conversación.";
      try { if (ext().abrirSesion) ext().abrirSesion(r.sesion); } catch (_) { /* nada */ }
      if (d.alAbrirSesion) d.alAbrirSesion(r.sesion, r.scope || "");
      return r.texto;
    }

    // «Esto» pasa a verse: la llamada pasa a pestaña pequeña para que no tape la pantalla (ver `cambiarVista`).
    function irPantalla(vista) {
      try { if (d.flotante) d.flotante(); } catch (_) { /* nada */ }
      try { if (ext().irA) ext().irA(vista); } catch (_) { /* nada */ }
    }

    function abrirNueva(sesion) {
      if (!sesion || !sesion.id) return;
      irPantalla("chat");
      try { if (ext().abrirSesion) ext().abrirSesion(sesion.id); } catch (_) { /* nada */ }
      if (d.alAbrirSesion) d.alAbrirSesion(sesion.id, sesion.scope || "");
    }

    async function correrPlan(r) {
      let res;
      try { res = await d.api(r.http.url, { metodo: r.http.metodo || "POST", cuerpo: r.http.cuerpo || {} }); }
      catch (e) { return `No se pudo hacer: ${limpio(e && e.message) || "error"}`; }
      let texto = r.hecho || "Hecho.";
      if (r.resultado === "probar") texto = res && res.ok ? r.hecho_ok : r.hecho_error; // nunca el detalle del proveedor: puede llevar el correo de la cuenta o una clave
      let deshacer = r.deshacer || null;
      if (r.resultado === "nueva") {
        const s = res && res.session;
        if (s && s.id) {
          deshacer = [{ url: `/api/sesiones/${s.id}`, metodo: "PATCH", cuerpo: { hidden: true } }, { url: `/api/sesiones/${s.id}/parar`, metodo: "POST", cuerpo: {} }];
          abrirNueva(s);
        }
      }
      E.ultimo = deshacer ? { deshacer, textoDeshecho: r.deshecho, key: null, at: ahora() } : null;
      await refrescar();
      avisar(texto);
      return texto;
    }

    function gestion(nombre, args) {
      const run = E.cola.then(() => gestionUna(nombre, args));
      E.cola = run.catch(() => null);
      return run;
    }

    async function gestionUna(nombre, args) {
      soltarDuda(); // otra orden: la pregunta de antes caduca
      await confirmarPendiente(); // otra orden: lo anterior se da por bueno
      const sesion = d.sesion ? d.sesion() : "";
      const r = await d.api(RUTAS_GESTION[nombre], { metodo: "POST", cuerpo: cuerpoGestion(nombre, args, sesion) });
      if (!r) return "No he podido hacerlo.";
      if (r.pantalla) irPantalla(r.pantalla); // conectar o borrar una clave es solo en pantalla (N3)
      if (!r.plan || !r.http) return r.texto || "No he podido hacerlo.";
      const correr = () => correrPlan(r);
      if (r.confirmar) { // N2: nada se hace hasta oír «sí» (a ese «sí» se llega con `mazo` + `confirmar`)
        avisar(r.texto);
        d.evento("herramienta", { nombre, args: args || {}, resultado: r.texto, dudoso: "confirmar" });
        E.duda = { correr, nombre, args: args || {}, dicho: dicho(), t: timer.set(() => { E.duda = null; }, CONFIRMAR_VENTANA_MS) };
        return r.texto;
      }
      if (r.espera_s) { // N1 que gasta cuota: se retiene y «cancela» lo para. Sin aviso arriba: la cabecera flotante ya lo enseña
        E.pendiente = { correr, nombre, args: args || {}, key: null, texto: r.texto || "", vence: ahora() + r.espera_s * 1000, t: timer.set(() => { confirmarPendiente(true); }, r.espera_s * 1000) };
        cambio();
        return r.texto;
      }
      return correr();
    }

    async function preferencia(args) {
      const cuerpo = { cambio: String((args && args.cambio) || ""), actual: visible() };
      if (args && args.tipo) cuerpo.tipo = args.tipo;
      const r = await d.api("/api/llamada/live/preferencia", { metodo: "POST", cuerpo });
      await refrescar(); // el Mazo saca (o devuelve) los tipos de tarjeta al momento
      return (r && r.texto) || "No he podido guardarlo.";
    }

    function atender(nombre, args) {
      for (const x of extras()) Object.assign(VERBOS, x.verbos || {}); // lo que retenga se dirá con sus verbos
      const def = extras().find((x) => x.nombre === nombre);
      if (def) return deExtension(def, args);
      if (nombre === "mazo") return mazo(args || {});
      if (nombre === "tarea") return tarea(args || {});
      if (nombre === "abrir_conversacion") return abrirConversacion(args || {});
      if (nombre === "preferencia") return preferencia(args || {});
      if (nombre === "conversaciones" || nombre === "integraciones") return gestion(nombre, args || {});
      return Promise.resolve(`No conozco la herramienta ${nombre}.`);
    }

    // Lo que se hará en unos segundos (para enseñarlo): la tarjeta, la opción (1 es la primera de las que se ven), cuándo vence.
    const pendienteInfo = () => {
      const p = E.pendiente;
      if (!p) return null;
      const c = p.compromiso || {};
      const accion = c.accion || "", opcion = Number.isInteger(c.opcion) ? c.opcion : null;
      // `suelto` (no es de ninguna tarjeta), `verbo` y `retenido` (lo que pinta la pantalla de la llamada).
      return {
        key: p.key, ruta: p.ruta || "mazo", suelto: !!p.ruta && p.ruta !== "mazo", corto: p.corto || "", accion, opcion, texto: p.texto || "", vence: p.vence, enCarta: !!p.enCarta,
        verbo: VERBOS[accion] || "Hago",
        retenido: textoRetenido(accion, opcion, p.corto || (/«([^»]+)»/.exec(p.texto || "") || [])[1] || ""),
      };
    };
    // Deshacer desde el botón de la pantalla: lo mismo que decir «deshaz».
    return { atender, vaciar: confirmarPendiente, pendiente: () => !!E.pendiente, pendienteInfo, deshacer, dudando: () => !!E.duda, mostrar, get nombres() { return [...NOMBRES, ...extras().filter((x) => x.nombre).map((x) => x.nombre)]; } };
  }

  const API = { crear, cuerpoMazo, cuerpoGestion, limpio, textoRetenido, textoEnviado, VERBOS, NOMBRES, DESHACER_VENTANA_MS, CONFIRMAR_VENTANA_MS };
  root.SBLLLIVE_HERR = API;
  // En el navegador se apuntan a la llamada del paquete (`llamada-live.js`), arranque antes o después.
  if (typeof document !== "undefined") (root.SBLLLIVE_EXT = root.SBLLLIVE_EXT || []).push((live) => live.herramientas(API));
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
