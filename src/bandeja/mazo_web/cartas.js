"use strict";
// El Mazo de cartas (rehecho): la única pantalla de mazo. Todo lo que espera una respuesta del usuario se reparte
// en 9 tipos de carta (cartas-puro.js) y se ve en la vista «Mazo»: el «Top 5 de hoy» (lo de más impacto de todos los proyectos)
// y un montón de cartas por proyecto (la de arriba legible, los cantos debajo, «Qué incluye» y «Jugar N ›»). Al jugar, la carta se abre a pantalla completa y se contesta con las respuestas de su
// tipo: tocar una opción responde (con 8 s para deshacer), deslizar a la derecha elige la recomendada (lo legal, lo irreversible y
// el dinero solo tocando), deslizar a la izquierda descarta, y el micro «Comentar» y «Abrir en vivo» están siempre a la vista.
// Contestar llama a los mismos endpoints que la Bandeja: la carta desaparece de los dos sitios. La Bandeja en mazo (mazo.js)
// está retirada: la voz de la llamada opera sobre estas cartas con `window.SBCARTAS` y no toca ninguna otra pantalla.
// Su estilo está en DESIGN.md §5 («El Feed» y «Montón del Mazo»), con el estándar de la app. Todo texto del tablero o de Claude se pinta
// con textContent (h() nunca mete HTML). Con `prefers-reduced-motion` no se mueve nada.
(function () {
  function arrancar() {
    const { h, poner, api } = BandejaExt;
    // Lo que el usuario decide en el mazo va por la cola de reintento del móvil (con su cid): si el PC se reinicia, no se pierde ni da 409.
    // Devuelve null si quedó guardado esperando la conexión; mismo comportamiento visible que antes.
    const apiSeguro = BandejaExt.apiSeguro || ((ruta, o) => api(ruta, { metodo: o.metodo || "POST", cuerpo: o.cuerpo, seguir: o.seguir }));
    const P = window.SBC_PURO;
    const PZ = window.SBPIEZAS; // la lámina, «Ver más», la opción y los objetivos: iguales en todas las tarjetas (web/piezas.js)
    const Z = window.SBM_PURO; // el zoom y las horas de «Más tarde» (mazo-puro.js)
    const NS = "http://www.w3.org/2000/svg";
    // Lo contestado espera 50 s antes de salir y, aunque salga, el ↶ fijo sigue deshaciendo
    // lo que se puede deshacer fuera (más tarde, apartar, aún no toca). `window.__sbDeshacerMs` solo lo usan los tests de navegador.
    const DESHACER_MS = Number(window.__sbDeshacerMs) > 0 ? Number(window.__sbDeshacerMs) : 50000;
    const HECHAS_MAX = 10; // cuántas respuestas se recuerdan para ir deshaciendo hacia atrás (la pila del ↶)
    const UMBRAL = 90; // px que hay que arrastrar a un lado para contestar o descartar
    const SALE_MS = 200; // cada mitad de la salida de un post del Feed: implosiona y, después, el hueco se cierra
    const TRAZO_LOGO = /*id*/"M828 652C880 590 840 470 719 470C625 470 555 545 555 635C555 735 640 800 775 800L835 800C950 800 1045 868 1045 968C1045 1060 975 1130 878 1130C795 1130 739 1080 739 1010C739 950 785 916 838 922"; // el de web/icon.svg
    const quieto = () => !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
    const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
    const corto = (t, n) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > n ? `${s.slice(0, n - 1)}…` : s; };
    const E = {
      c: null, vistas: [], // `vistas`: dónde se ve el Mazo (la sección bajo la Bandeja y la pestaña propia): cada una con sus montones
      ocultas: new Set(), pend: [], hechas: [], juego: null, fuera: 0, posp: false, desp: false, selPosp: new Set(), voz: null,
      // La pestaña es siempre el feed (un post por carta, scroll continuo): sin paso a los montones (decisión del dueño).
      // `window.__sbMazoMontones` solo lo usan los tests de navegador de la carta abierta, que entran a ella por un montón.
      modo: window.__sbMazoMontones ? "montones" : "feed", feed: null,
    };
    // Las cartas de ahora, con las cifras que da su tarea del tablero (vence, objetivo). Fuera, lo decidido aquí mientras espera su
    // «Deshacer», y los tipos a los que el usuario dijo «esto no me lo preguntes» (siguen en la lista de la Bandeja).
    const TIPO_MAZO = { tarea: "pregunta", chat: "chat", visual: "imagen" }; // fuente → tipo que se puede silenciar (una extensión suma los suyos)
    // Lo que una extensión añade a las cartas (`window.SBCARTAS_EXT`, al final de este fichero): el aspecto y las respuestas de sus tipos
    // (`UI`), cómo se valora (`VALORACION`) y los ganchos de lo que el núcleo no sabe hacer (`GANCHOS`: «Mal planteada», «Aún no toca»…).
    const UI = {};
    const GANCHOS = {};
    let VALORACION = null;
    let USUARIO = "El usuario"; // cómo se dice quien usa la bandeja en lo que se escribe a la conversación (`api.usuario`)
    const uiDe = (c) => UI[c && c.tipo] || null;
    const etiquetaDe = (c, clave, defecto) => { const u = uiDe(c); return (u && u.etiquetas && u.etiquetas[clave]) || defecto; };
    const sinAcciones = (c) => { const u = uiDe(c); return !!(u && u.sinAcciones); };
    const repartir = () => {
      const b = E.c.b;
      const todas = P.repartir(b, E.ocultas, (id) => (window.SBT && SBT.tarea ? SBT.tarea(id) : null), (id) => (window.SBT && SBT.objetivo ? SBT.objetivo(id) : null));
      const callar = new Set(((b && b.mazo_prefs) || {}).no_preguntar || []);
      if (!callar.size) { E.fuera = 0; return P.agruparPreguntas(todas); } // varias preguntas seguidas de una conversación son UNA carta
      const dentro = todas.filter((c) => { try { return !(TIPO_MAZO[c.fuente] && callar.has(Z.tipoCarta({ tipo: TIPO_MAZO[c.fuente], dato: c.dato }).id)); } catch (_) { return true; } });
      E.fuera = todas.length - dentro.length;
      return P.agruparPreguntas(dentro);
    };
    // Las cartas de un montón: las de un proyecto, las de «Para todos» (`*`) o el «Top 5 de hoy» (`top`).
    const delMonton = (scope, todas) => (scope === "top" ? P.top(todas) : todas.filter((c) => c.scope === scope));

    const svg = (tag, attrs, ...hijos) => {
      const el = document.createElementNS(NS, tag);
      for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
      for (const x of hijos) if (x) el.append(x);
      return el;
    };
    // Los colores del proyecto (su inicial y su punto) y la tinta que se lee encima.
    const estiloProyecto = (scope) => { const k = P.colorProyecto(scope); return `--a:${k.a};--b:${k.b};--c:${k.c};--on-b:${P.tintaSobre(k.b)}`; };
    // Cada tipo de carta, en «Qué incluye»: un punto liso de su color.
    const sello = (tipo, px) => svg("svg", { viewBox: "0 0 48 48", width: String(px), height: String(px), class: "cj-sello", "aria-hidden": "true", focusable: "false", "data-tipo": tipo },
      svg("circle", { cx: "24", cy: "24", r: "20", fill: P.TIPOS[tipo].sello }));
    // De qué empresa es una carta: su logo o, si no tiene, su inicial. «Para todos» lleva la marca de la app.
    function marca(scope, px) {
      const ruta = scope === "*" ? "/static/icon.svg" : P.logoProyecto(scope);
      const inicial = () => (String(E.c.nombreScope(scope) || scope || "").match(/[\p{L}\p{N}]/u) || ["·"])[0];
      const el = h("span", { class: `cj-marca${ruta ? "" : " inicial"}`, style: `--px:${px}px;${estiloProyecto(scope)}`, "data-scope": scope || "", "aria-hidden": "true" },
        ruta ? h("img", { src: ruta, alt: "", draggable: "false" }) : inicial());
      if (ruta) el.firstElementChild.addEventListener("error", () => { el.classList.add("inicial"); poner(el, inicial()); });
      return el;
    }
    const trazo = (d, px = 22) => svg("svg", { viewBox: "0 0 24 24", width: String(px), height: String(px), "aria-hidden": "true", focusable: "false", fill: "none", stroke: "currentColor", "stroke-width": "1.7", "stroke-linecap": "round", "stroke-linejoin": "round" }, svg("path", { d }));
    const PULGAR = /*id*/"M7 11v9H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h3zm0 0 4-8a2 2 0 0 1 3 2l-1 4h5.5a2 2 0 0 1 2 2.4l-1.4 7a2 2 0 0 1-2 1.6H7";
    const BOCADILLO = /*id*/"M20.5 11.5a8 8 0 0 1-11.6 7.1L4 20l1.4-4.6A8 8 0 1 1 20.5 11.5z", FUERA = /*id*/"M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5";
    const MAS = /*id*/"M12 5v14M5 12h14", ENVIAR = /*id*/"M12 19V5M6 11l6-6 6 6";
    // Las respuestas que se entienden con un símbolo. Lo que no está aquí (opciones, «Hacer la prueba»…) se queda en texto.
    const SIMBOLOS = {
      hecho: /*id*/"M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12.3l2.8 2.8L16 9.5", visto: /*id*/"M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12.3l2.8 2.8L16 9.5",
      "Ahora no": /*id*/"M6 6l12 12M18 6 6 18", Hecho: /*id*/"M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12.3l2.8 2.8L16 9.5", nomeimporta: /*id*/"M6 6l12 12M18 6 6 18", aceptar: PULGAR, rehacer: /*id*/"M4 12a8 8 0 1 0 2.5-5.8M4 4v4.5h4.5",
    };
    // Un botón de texto pasa a símbolo sin perder su nombre: lo dicen el lector de pantalla y el cartelito al pasar el ratón.
    function aSimbolo(b, d) {
      const nombre = b.textContent.replace(/^[^\p{L}]+/u, "").trim();
      b.classList.add("sim");
      b.title = nombre;
      poner(b, trazo(d), h("span", { class: "cj-oculto" }, nombre));
      return b;
    }
    const iconoMic = () => svg("svg", { viewBox: "0 0 24 24", width: "16", height: "16", "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": "1.6", "stroke-linecap": "round", "stroke-linejoin": "round" },
      svg("rect", { x: "9", y: "3", width: "6", height: "11", rx: "3" }), svg("path", { d: "M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" }));
    const nombreTipo = (tipo) => P.TIPOS[tipo].nombre;
    // Un aviso para leer se contesta como una demostración («Visto»), pero no enseña nada hecho: se llama por lo que es.
    const nombreDe = (c) => (P.esAviso(c) ? "Aviso" : nombreTipo(c.tipo));
    const tipoDeCarta = (c) => ({ ...P.TIPOS[c.tipo], nombre: nombreDe(c) });

    // ================================================================================================================
    // La vista del Mazo: el Top 5 de hoy y un montón por proyecto
    // ================================================================================================================
    // `propia`: la pestaña «Mazo» del menú, que es toda la pantalla; si no, la sección que va bajo la Bandeja.
    // Las dos se pintan con los mismos datos (`repartir`) y las dos abren el mismo juego: contestar en una quita la carta de la otra.
    function montarVista(caja, propia) {
      const V = { propia: !!propia, sig: "" };
      V.cuenta = h("p", { class: "cj-sub", "aria-live": "polite" });
      V.redactando = h("p", { class: "cj-redactando", role: "status", hidden: true }); // Las cartas que el editor aún está redactando
      V.top = h("div", { class: "cj-top" });
      V.bloques = h("div", { class: "cj-bloques" });
      V.btnPosp = h("button", { class: "cj-link cj-posp-b", type: "button", hidden: true, "aria-expanded": "false" }, "Pospuestas");
      V.btnPosp.addEventListener("click", () => { E.posp = !E.posp; pintarVista(true); });
      V.posp = h("div", { class: "cj-pos-lista cj-card", hidden: true });
      // Lo que aún no toca (su objetivo espera a otro, o el usuario lo apartó) no cuenta como carta por jugar: aquí se ve y se trae con «Verla ya».
      V.btnDesp = h("button", { class: "cj-link cj-desp-b", type: "button", hidden: true, "aria-expanded": "false" }, "Para después");
      V.btnDesp.addEventListener("click", () => { E.desp = !E.desp; pintarVista(true); });
      V.desp = h("div", { class: "cj-pos-lista cj-card cj-desp", hidden: true });
      V.btnUndo = botonUndo();
      // El feed solo es de la pestaña «Mazo»; la sección bajo la Bandeja sigue con sus montones.
      V.feedLista = propia ? h("div", { class: "cj-feed-lista" }) : null;
      V.feed = propia ? h("section", { class: "cj-feed", "aria-label": "Feed", hidden: true }, V.feedLista) : null;
      if (propia && !E.feed) E.feed = nuevoFeed();
      V.btnFuera = h("button", { class: "cj-link cj-fuera", type: "button", hidden: true });
      V.btnFuera.addEventListener("click", async () => { await api("/api/mazo/preferencias", { metodo: "PUT", cuerpo: { no_preguntar: [] } }); await E.c.recargar(); });
      // En la pestaña Mazo, el botón «Llamar» (llamada.js) va encima de los montones; en el feed, dentro de la barra.
      const llamar = propia ? h("div", { class: "ll-franja" }) : null;
      V.llamar = llamar;
      V.num = propia ? h("span", { class: "cj-num-feed", "aria-hidden": "true" }) : null;
      // «⋯» de la barra del feed: lo que no se usa a cada rato (para después, pospuestas, la voz de la llamada).
      V.menu = propia ? menuDom("Más opciones del Feed", "cj-menu-cab") : null;
      V.menuVoz = propia ? h("div", { class: "ll-franja cj-menu-voz" }) : null;
      V.spacer = h("span", { class: "spacer" });
      if (llamar) {
        const montar = () => { window.SBLLAMADA.montarBoton(llamar); colocarBarra(V, E.modo === "feed"); };
        if (window.SBLLAMADA) window.SBLLAMADA.montarBoton(llamar); // la barra se coloca al pintar la vista
        else window.addEventListener("sb-llamada-lista", montar, { once: true });
      }
      V.raiz = h("section", { class: propia ? "cj cj-vista" : "cj", "aria-label": "Feed" },
        h("header", { class: "cj-cab" }, V.titulo = h("h2", { class: "cj-t" }, "Feed"), V.num, V.cuenta, V.spacer, V.btnDesp, V.btnPosp, V.btnUndo),
        V.redactando,
        llamar,
        V.posp,
        V.desp,
        V.top,
        V.bloques,
        V.feed,
        V.btnFuera,
        propia ? E.feed.aviso : null);
      if (propia) centrarConLaColumna(V);
      E.vistas.push(V);
      if (caja) caja.append(V.raiz);
      refrescarUndo();
      return V;
    }

    // Un botón «⋯» con su menú. Se cierra al elegir, al tocar fuera y con Escape.
    function menuDom(nombre, clase) {
      const lista = h("div", { class: "cj-menu-l", hidden: true });
      const boton = h("button", { class: "cj-menu-b", type: "button", "aria-label": nombre, "aria-expanded": "false" }, h("span", { "aria-hidden": "true" }, "⋯"));
      const caja = h("div", { class: `cj-menu ${clase || ""}` }, boton, lista);
      boton.addEventListener("click", () => { const abrir = lista.hidden; cerrarMenus(); lista.hidden = !abrir; boton.setAttribute("aria-expanded", String(abrir)); if (abrir) colocarMenu(caja, boton, lista); });
      lista.addEventListener("click", (ev) => { if (ev.target.closest("button")) cerrarMenus(); });
      return { caja, boton, lista };
    }
    // El menú de un post se abre hacia abajo; si ahí no cabe, hacia arriba, y si tampoco, se baja la vista hasta verlo entero.
    function colocarMenu(caja, boton, lista) {
      caja.classList.remove("arriba");
      const vista = caja.closest("#content");
      if (!vista || !caja.classList.contains("cj-menu-post")) return;
      const cab = caja.closest(".cj").querySelector(".cj-cab");
      const v = vista.getBoundingClientRect(), b = boton.getBoundingClientRect(), alto = lista.offsetHeight + 8;
      const suelo = Math.min(v.bottom, window.innerHeight) - (document.body.classList.contains("ll-con-pastilla") ? 72 : 0); // la llamada flota abajo
      const techo = Math.max(v.top, cab ? cab.getBoundingClientRect().bottom : 0);
      if (b.bottom + alto <= suelo) return;
      if (b.top - alto >= techo) caja.classList.add("arriba");
      else vista.scrollTop += Math.min(b.bottom + alto - suelo, Math.max(0, b.top - techo));
    }
    function cerrarMenus() {
      let habia = null;
      for (const l of document.querySelectorAll(".cj-menu-l:not([hidden])")) { l.hidden = true; habia = l.previousElementSibling; habia.setAttribute("aria-expanded", "false"); }
      return habia;
    }
    document.addEventListener("pointerdown", (ev) => { if (!(ev.target.closest && ev.target.closest(".cj-menu"))) cerrarMenus(); }, true);

    // El «⋯» de la barra solo se ve si tiene algo dentro.
    const verMenu = (V) => { if (V.menu) V.menu.caja.hidden = V.btnDesp.hidden && V.btnPosp.hidden && !V.menuVoz.childElementCount; };

    // La barra del feed es una sola línea: «Mazo 4 … Llamar ⋯». Sin feed, los mismos botones van sueltos en la cabecera.
    function colocarBarra(V, enFeed) {
      if (!V.propia) return;
      const cab = V.spacer.parentNode;
      const voz = V.raiz.querySelector(".ll-modelo");
      if (enFeed) {
        if (V.menu.caja.parentNode === cab && V.llamar.parentNode === cab && (!voz || voz.parentNode === V.menuVoz)) return;
        V.spacer.before(V.redactando);
        cab.append(V.btnUndo, V.llamar, V.menu.caja);
        V.menu.lista.append(V.btnDesp, V.btnPosp, V.menuVoz);
        if (voz) poner(V.menuVoz, h("span", {}, "Voz de la llamada"), voz);
        verMenu(V);
      } else {
        if (V.menu.caja.parentNode !== cab) return;
        cerrarMenus();
        V.menu.caja.remove();
        cab.append(V.btnDesp, V.btnPosp, V.btnUndo);
        cab.after(V.redactando, V.llamar);
        if (voz) { V.llamar.append(voz); poner(V.menuVoz); }
      }
    }

    // El montón (diseño en DESIGN.md): cada
    // proyecto es un montón de cartas, no una fila. A la izquierda, la carta de arriba legible (tipo, título, subtítulo) y debajo los
    // cantos de las demás en el color del proyecto (`min(5, n-1)`: con una sola carta no hay cantos); a la derecha, «Qué incluye»
    // (cada tipo con su marca de color y cuántas hay) y debajo «Jugar N ›». Tocar el montón entero abre el juego, como el botón.
    function pila(cartas, conProyecto) {
      const arriba = cartas[0];
      const cantos = P.cantos(cartas.length);
      const prio = arriba.prioridad < 3 ? h("span", { class: `cj-prio p${arriba.prioridad}`, title: (arriba.motivos || []).join(" · ") }, `P${arriba.prioridad}`) : null;
      const cara = h("span", { class: "cj-cara-m" },
        h("span", { class: "cj-cara-cab" }, h("span", { class: "cj-pill" }, arriba.grupo ? `${nombreDe(arriba)} · ${arriba.grupo.n}` : nombreDe(arriba)), prio),
        h("span", { class: "cj-cara-t" }, arriba.titulo),
        arriba.grupo ? h("span", { class: "cj-cara-x" }, `${arriba.grupo.n} preguntas de una conversación`) : arriba.texto ? h("span", { class: "cj-cara-x" }, arriba.texto) : null,
        conProyecto ? h("span", { class: "cj-etiq", style: estiloProyecto(arriba.scope) }, h("i", { class: "cj-punto" }), arriba.scope === "*" ? "Para todos" : E.c.nombreScope(arriba.scope)) : null);
      return h("span", { class: "cj-pila", "aria-hidden": "true", "data-cantos": String(cantos), style: `--n:${cantos}` },
        ...Array.from({ length: cantos }, (_, i) => h("span", { class: "cj-canto", style: `--k:${cantos - i}` })), cara);
    }
    // Un montón: `cartas` es lo que se juega al tocarlo (las de un proyecto o el Top 5), `incluye` las filas de «Qué incluye»
    // (`marcaDe`: lo que va delante de cada nombre) y `abre` lo que hace tocarlo.
    function monton({ scope, nombre, subtitulo, cartas, incluye, aria, clase, jugarClase, estilo, nuevo, conProyecto }) {
      const n = cartas.length;
      const abre = (disparador) => abrirJuego(scope, 0, disparador);
      const jugar = h("button", { class: `cj-jugar${jugarClase ? ` ${jugarClase}` : ""}`, type: "button", "aria-label": aria }, `Jugar ${n} `, h("span", { "aria-hidden": "true" }, "›"));
      jugar.addEventListener("click", (ev) => { ev.stopPropagation(); abre(jugar); });
      const el = h("article", { class: `cj-monton ${clase}${nuevo && !quieto() ? " emerge" : ""}`, "data-scope": scope, "data-n": String(n), style: estilo, "aria-label": nombre },
        h("h3", { class: "cj-nombre" }, scope === "top" ? null : marca(scope, 30), nombre, subtitulo ? h("small", {}, subtitulo) : null),
        h("div", { class: "cj-cuerpo" },
          h("div", { class: "cj-pila-caja", style: `--n:${P.cantos(n)}` }, pila(cartas, conProyecto)),
          h("div", { class: "cj-incluye" }, h("h4", {}, "Qué incluye"), h("ul", {}, ...incluye.map(([ico, texto, cuenta]) => h("li", {}, ico, h("span", { class: "cj-it" }, texto), h("b", { class: "cj-n" }, String(cuenta))))))),
        jugar);
      el.addEventListener("click", (ev) => { if (!ev.target.closest("button, a")) abre(jugar); });
      return el;
    }

    // «Top 5 de hoy»: el primer montón. Lo de más impacto de todos los proyectos (P1 antes que P3 y, a igual prioridad, lo que lleva
    // más esperando); en el color neutro de la app, no en el de un proyecto. «Qué incluye» dice de qué proyectos vienen las cinco.
    function bloqueTop(cartas, nuevo) {
      const top = P.top(cartas);
      if (!top.length) return null;
      return monton({
        scope: "top", nombre: "Top 5 de hoy", subtitulo: "Lo de más impacto, de todos los proyectos", cartas: top, clase: "cj-top5", jugarClase: "cj-jugar-top", estilo: estiloProyecto("*"), // neutro: el Top 5 no es de ningún proyecto
        aria: `Jugar ${plural(top.length, "carta", "cartas")} del Top 5 de hoy`, nuevo, conProyecto: true,
        incluye: P.proyectosDe(top).map(({ scope, n }) => [h("i", { class: "cj-punto", style: estiloProyecto(scope) }), scope === "*" ? "Para todos" : E.c.nombreScope(scope), n]),
      });
    }

    // Un montón por proyecto y «Para todos» como una fila al final.
    function renglon(grupo, nuevo) {
      const n = grupo.cartas.length;
      if (grupo.scope === "*") {
        const f = h("button", { class: `cj-bloque cj-para-todos${nuevo && !quieto() ? " emerge" : ""}`, type: "button", "data-scope": "*", "data-n": String(n), "aria-label": `Jugar ${plural(n, "carta", "cartas")} para todos los proyectos` },
          h("span", { class: "cj-sellos" }, ...grupo.tipos.map((x) => sello(x.tipo, 12))),
          h("span", { class: "cj-fila-t" }, "Para todos", h("small", {}, grupo.tipos.map((x) => `${nombreTipo(x.tipo)} ${x.n}`).join(" · "))),
          h("span", { class: "cj-ir cj-jugar" }, `Jugar ${n} ›`));
        f.addEventListener("click", () => abrirJuego("*", 0, f));
        return f;
      }
      return monton({
        scope: grupo.scope, nombre: grupo.nombre, cartas: grupo.cartas, clase: "cj-bloque", estilo: estiloProyecto(grupo.scope), nuevo,
        aria: `Jugar ${plural(n, "carta", "cartas")} de ${grupo.nombre}`,
        incluye: grupo.tipos.map((x) => [sello(x.tipo, 12), nombreTipo(x.tipo), x.n]),
      });
    }

    // Las cartas que se reparten ahora (con lo decidido ya fuera). Sin datos de la Bandeja aún, ninguna.
    const hayDatos = () => !!(E.c && E.c.b);
    const total = () => (hayDatos() ? repartir().length : 0);
    const paraDespues = () => (((E.c && E.c.b) || {}).para_despues || []).filter((x) => x && x.key);
    const pospuestas = () => { const b = (E.c && E.c.b) || {}; return [...(b.pospuestas || []), ...(b.pospuestas_mazo || []), ...(b.pospuestas_ext || [])]; };
    function pintarVista(forzar) {
      if (!E.vistas.length || !hayDatos()) return;
      // la primera vez que hay datos, el título y los chips de la Bandeja cuentan ya lo que traen reglas, objetivos y recordatorios
      if (!E.titulado && E.c.repintar) { E.titulado = true; E.c.repintar(); }
      const cartas = repartir();
      const g = P.agrupar(cartas, (s) => E.c.nombreScope(s));
      const posp = pospuestas();
      const desp = paraDespues();
      // Lo que cambia la vista: las cartas de cada montón y su prioridad. Si nada cambió, no se repinta.
      const sig = JSON.stringify([E.modo, E.modo === "feed" ? cartas.map(firmaPost) : null, g.proyectos.map((p) => [p.scope, p.nombre, p.cartas.map((c) => [c.key, c.prioridad, c.titulo, c.texto])]), g.paraTodos && g.paraTodos.cartas.map((c) => c.key), E.posp, posp.map((x) => x.key), E.desp, desp.map((x) => [x.key, JSON.stringify(x.momento)]), E.fuera]);
      actualizarJuego(cartas);
      const redactando = Math.max(0, Number(E.c.b.editor && E.c.b.editor.redactando) || 0);
      for (const V of E.vistas) {
        V.titulo.textContent = (window.SBESP && SBESP.nombre("cartas")) || "Feed"; // un espacio puede llamarlo de otra forma
        V.redactando.hidden = !redactando;
        V.redactando.textContent = redactando ? `Redactando ${plural(redactando, "carta", "cartas")}…` : "";
        if (sig === V.sig && !forzar) continue;
        V.sig = sig;
        V.cuenta.textContent = g.total ? `${plural(g.total, "carta", "cartas")} · ${plural(g.nProyectos, "proyecto", "proyectos")}` : "Sin cartas por jugar";
        V.cuenta.classList.toggle("cj-sin", !g.total); // la bienvenida la calla mientras deja sus posts
        const grupos = [...g.proyectos, ...(g.paraTodos ? [g.paraTodos] : [])];
        const vistos = V.vistos || (V.vistos = new Set()); // los montones que ya se pintaron: solo el nuevo entra con su animación
        const nuevo = (k) => { const es = !vistos.has(k); vistos.add(k); return es; };
        const enFeed = V.propia && E.modo === "feed";
        if (enFeed && !V.raiz.classList.contains("modo-feed")) V.porMedir = true;
        V.raiz.classList.toggle("modo-feed", enFeed);
        colocarBarra(V, enFeed);
        if (V.num) V.num.textContent = g.total ? String(g.total) : "";
        if (V.menu) V.menu.boton.classList.toggle("aviso", !!(posp.length || desp.length)); // hay algo apartado: un punto en el «⋯»
        V.top.hidden = V.bloques.hidden = enFeed;
        if (V.feed) V.feed.hidden = !enFeed;
        if (enFeed) pintarFeed(V, cartas);
        else {
          poner(V.top, bloqueTop(cartas, nuevo("top")));
          poner(V.bloques, grupos.length ? h("section", { class: "cj-proyectos", "aria-label": "Por proyecto" }, ...grupos.map((p) => renglon(p, nuevo(p.scope)))) : null);
        }
        V.raiz.classList.toggle("vacio", !g.total);
        V.btnPosp.hidden = !posp.length && !E.posp;
        V.btnPosp.textContent = posp.length ? `Pospuestas ${posp.length}` : "Pospuestas";
        V.btnPosp.setAttribute("aria-expanded", String(E.posp));
        V.posp.hidden = !E.posp;
        if (E.posp) pintarPosp(V, posp);
        V.btnDesp.hidden = !desp.length && !E.desp;
        V.btnDesp.textContent = desp.length ? `Para después ${desp.length}` : "Para después";
        V.btnDesp.setAttribute("aria-expanded", String(E.desp));
        verMenu(V);
        V.desp.hidden = !E.desp;
        if (E.desp) pintarDespues(V, desp);
        V.btnFuera.hidden = !E.fuera;
        V.btnFuera.textContent = E.fuera === 1 ? "1 fuera por tus preferencias · Mostrar" : `${E.fuera} fuera por tus preferencias · Mostrar`;
      }
    }

    // «Para después»: cada carta con lo que va antes; vuelven solas cuando acaba, o ahora con «Verla ya».
    function pintarDespues(V, lista) {
      const c = E.c;
      const motivo = (x) => {
        const m = x.momento || {};
        const antes = (m.espera || []).map((e) => e.titulo).join(" · ");
        if (m.origen !== "arbol" && m.nota) return `Dijiste: «${m.nota}»${antes ? /*tr*/` · Antes: ${antes}` : ""}`;
        return antes ? `Antes: ${antes}` : "Aún no toca";
      };
      const filas = lista.map((x) => {
        const ver = h("button", { class: "btn sm", type: "button", "data-accion": "ya", hidden: !GANCHOS.verYa }, "Verla ya");
        ver.addEventListener("click", async () => {
          ver.disabled = true;
          try { await GANCHOS.verYa(x.key); await c.recargar(); }
          catch (e) { ver.disabled = false; c.aviso(`No se pudo: ${(e && e.message) || "error"}`); }
        });
        return h("div", { class: "cj-pos-fila", "data-key": x.key }, h("span", {}, (x.redaccion && x.redaccion.titulo) || x.title || x.key, h("small", {}, `${c.nombreScope(x.scope)} · ${motivo(x)}`)), ver);
      });
      poner(V.desp, lista.length
        ? [h("div", { class: "cj-pos-cab" }, h("small", {}, lista.every((x) => (x.momento || {}).origen === "persona") ? "Aún no tocan: las apartaste tú y vuelven solas" : "Aún no tocan: vuelven solas cuando acabe lo de antes")), ...filas]
        : h("p", { class: "cj-vacio" }, "No hay nada para después."));
    }

    // Lo pospuesto («Más tarde»): vuelve solo a su hora; aquí se trae ahora o se descarta, de una en una o varias a la vez.
    function pintarPosp(V, lista) {
      const c = E.c;
      const hasta = (x) => { const d = new Date(x.hasta || x.snoozeUntil || ""); return isFinite(d) ? /*tr*/`vuelve ${d.toLocaleString("es-ES", { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : /*tr*/"vuelve sola"; };
      const post = (ruta, cuerpo) => apiSeguro(ruta, { cuerpo, etiqueta: "Feed" });
      const marcadas = E.selPosp;
      for (const k of [...marcadas]) if (!lista.some((x) => x.key === k)) marcadas.delete(k); // lo que ya no está pospuesto sale de la selección
      const traer = (x) => (UI[x.tipo] && UI[x.tipo].traer ? UI[x.tipo].traer(ctx, x) : x.tipo ? post("/api/mazo/restaurar", { key: x.key }) : c.posponerTarea(x, null));
      const descartarX = (x) => {
        // Descartar cierra de verdad (como en la carta): la tarea al equipo, la conversación avisada, la imagen con su veredicto.
        if (x.tipo === "chat" && x.session) return c.devolverChat(x, x.descarte || `${USUARIO} descarta la pregunta: ya no aplica. No es una decisión.`);
        if (x.tipo === "imagen" && x.session) return c.veredicto(x, "descartar", "");
        if (UI[x.tipo] && UI[x.tipo].descartarPospuesta) return UI[x.tipo].descartarPospuesta(ctx, x, post);
        return x.status === "blocked-question" ? post(`/api/tareas/${encodeURIComponent(x.id)}/descartar`, { if_version: x.version }) : post("/api/mazo/descartar", { key: x.key });
      };
      // Lo que se aplica a una o a varias: cada una por su cuenta (un fallo no tumba las demás) y un solo aviso al final.
      const aplicar = async (elegidas, accion) => {
        const r = await Promise.allSettled(elegidas.map(accion));
        const mal = r.filter((x) => x.status === "rejected").map((x) => x.reason);
        for (const x of elegidas) marcadas.delete(x.key);
        await c.recargar();
        // el aviso va DESPUÉS de recargar: una recarga que sale bien borra el aviso que hubiera (se vería un instante)
        if (mal.length) {
          const e = mal[0];
          const cambio = mal.length === 1 ? "Esa carta ya había cambiado: la recargo." : `${mal.length} cartas habían cambiado: las recargo.`;
          c.aviso(e && e.status === 409 ? cambio : `No se pudo: ${(e && e.message) || "error"}`);
        }
      };
      const sobre = (x, accion) => async (ev) => { ev.currentTarget.disabled = true; await aplicar([x], accion); };

      const pie = h("div", { class: "cj-pos-barra", role: "group", "aria-label": "Acciones sobre las pospuestas elegidas", hidden: true });
      const todas = h("button", { class: "cj-link cj-pos-todas", type: "button" }, "Elegir todas");
      const cajas = [];
      const refrescar = () => {
        const n = marcadas.size;
        pie.hidden = !n;
        todas.textContent = n === lista.length && n ? "Quitar la selección" : "Elegir todas";
        for (const cb of cajas) cb.fila.classList.toggle("sel", cb.input.checked);
        if (!n) { poner(pie); return; }
        const elegidas = lista.filter((x) => marcadas.has(x.key));
        const lote = (accion) => async (ev) => { for (const b of pie.querySelectorAll("button")) b.disabled = true; ev.stopPropagation(); await aplicar(elegidas, accion); };
        poner(pie,
          h("span", { class: "cj-pos-n", "aria-live": "polite" }, plural(n, "elegida", "elegidas")),
          h("span", { class: "spacer" }),
          h("button", { class: "btn sm", type: "button", "data-lote": "traer", onclick: lote(traer) }, `Traer ${n} ahora`),
          h("button", { class: "btn sm", type: "button", "data-lote": "descartar", onclick: lote(descartarX) }, `Descartar ${n}`));
      };
      todas.addEventListener("click", () => { if (marcadas.size === lista.length) marcadas.clear(); else lista.forEach((x) => marcadas.add(x.key)); for (const cb of cajas) cb.input.checked = marcadas.has(cb.key); refrescar(); });
      const filas = lista.map((x) => {
        const input = h("input", { type: "checkbox", class: "cj-pos-in", "aria-label": `Elegir ${x.title}`, "data-key": x.key });
        input.checked = marcadas.has(x.key);
        const fila = h("div", { class: "cj-pos-fila", "data-key": x.key },
          h("label", { class: "cj-pos-elegir" }, input),
          h("span", {}, x.title, h("small", {}, `${c.nombreScope(x.scope)} · ${hasta(x)}`)),
          h("button", { class: "btn sm", type: "button", onclick: sobre(x, traer) }, "Traer ahora"),
          h("button", { class: "btn sm", type: "button", onclick: sobre(x, descartarX) }, "Descartar"));
        input.addEventListener("change", () => { if (input.checked) marcadas.add(x.key); else marcadas.delete(x.key); refrescar(); });
        cajas.push({ key: x.key, input, fila });
        return fila;
      });
      poner(V.posp, lista.length
        ? [h("div", { class: "cj-pos-cab" }, h("small", {}, "Elige varias y actúa de una vez"), h("span", { class: "spacer" }), todas), pie, ...filas]
        : h("p", { class: "cj-vacio" }, "No hay nada pospuesto."));
      refrescar();
    }

    // ================================================================================================================
    // El feed: cada carta pendiente es un post (DESIGN.md, «Feed del Mazo»)
    // ================================================================================================================
    // Un solo scroll continuo, sin tarjetas: una línea de 1 px entre posts. Cada post es la misma carta del juego, leída de arriba abajo:
    // quién (proyecto, hace cuánto), el texto recortado con «Ver más», el medio grande con el título encima, las respuestas y las
    // acciones. Contesta con la misma lógica que la carta abierta (`respuestasDom`, `decidir`, `accionDe`): mismos endpoints, mismo
    // «Deshacer». `F` hace de «juego» sin pantalla propia: guarda las respuestas a medio dar y el aviso de abajo.
    // En el ordenador, las hojas y el aviso (fijos a la pantalla) se centran con la columna de publicaciones: se mide dónde
    // está, así da igual lo que ocupen la barra lateral o lo que otra extensión ponga al lado del Feed. Cambia el ancho de la
    // vista (ventana, barra, relleno de un panel) y se vuelve a medir.
    function centrarConLaColumna(V) {
      if (!window.ResizeObserver) return;
      new ResizeObserver(() => {
        const r = V.feed.getBoundingClientRect();
        if (!r.width) return;
        V.raiz.style.setProperty("--cj-col-izq", `${r.left}px`);
        V.raiz.style.setProperty("--cj-col-der", `${document.documentElement.clientWidth - r.right}px`);
      }).observe(V.raiz);
    }

    function nuevoFeed() {
      return {
        scope: "feed", cartas: [], i: 0, sel: new Map(), cerrada: false, ocupada: false, hoja: null, hojaDe: null, vista: null, voz: null, vozHecha: null, pend: null,
        aviso: h("div", { class: "cj-feed-aviso", role: "status", "aria-live": "polite", hidden: true }),
        btnMal: h("button", { type: "button", hidden: true }), // `abrirMalPlanteada` le devuelve el foco: aquí no hay botón fijo
        sale: new Set(), idas: new Set(), // lo que acaba de contestar el usuario (sale con efecto) y lo que ya se fue (si vuelve, a su sitio)
      };
    }
    const conRegla = (c) => (c.fuente === "tarea" || c.fuente === "chat") && !!(BandejaExt.hayControlPregunta && BandejaExt.hayControlPregunta());
    const firmaPost = (c) => `${c.tipo}|${firmaCarta(c)}|${conRegla(c)}|${conReglaPropia(c)}`;
    // El medio de un post, grande y sin gestos propios (el dedo es para desplazarse): imagen (tocar la amplía), vídeo con sus controles
    // y HTML en su marco aislado. Con varios, una tira que se desliza hacia un lado. Con medio, el título va antes que él y nunca lo tapa. Su alto es el que deja libre el resto
    // del post (cartas.css): es lo que encoge para que el post quepa y asome el siguiente.
    function portadasDom(c, medios) {
      const caja = h("div", { class: `cj-portadas${medios.length > 1 ? " varias" : ""}`, "data-n": String(medios.length) });
      medios.forEach((m) => {
        const ruta = `/api/visuales/${m.id}`;
        const fig = h("figure", { class: "cj-portada", "data-clase": m.clase });
        if (m.clase === "imagen") {
          const img = h("img", { src: ruta, alt: m.titulo || "", loading: "lazy", decoding: "async", draggable: "false" });
          img.addEventListener("error", () => poner(fig, h("span", { class: "cj-medio-err" }, "No se pudo cargar la imagen.")));
          img.addEventListener("load", () => {
            if (img.naturalHeight > img.naturalWidth) fig.classList.add("alta"); // una captura de móvil se ve entera
            else if (medios.length === 1 && img.naturalHeight) caja.style.setProperty("--ar", (img.naturalWidth / img.naturalHeight).toFixed(3)); // una apaisada no se recorta por los lados
          });
          const abrir = h("button", { class: "cj-portada-abrir", type: "button", "aria-label": `Ver en grande: ${m.titulo || c.titulo}` }, img);
          abrir.addEventListener("click", () => { if (window.SBV) window.SBV.abrir({ ...m }, { lista: medios.length > 1 ? medios.map((x) => ({ ...x })) : undefined }); });
          fig.append(abrir);
        } else if (m.clase === "video") {
          fig.append(h("video", { src: `${ruta}#t=0.1`, controls: true, playsinline: true, preload: "metadata", "aria-label": m.titulo || "Vídeo" }));
        } else if (m.clase === "pdf" || m.clase === "url") {
          const p = window.SBV && window.SBV.portada(m, medios.length > 1 ? medios : undefined);
          if (p) fig.append(p);
        } else {
          const marco = window.SBV && window.SBV.marcoHtml ? window.SBV.marcoHtml(m.id, m.titulo || c.titulo) : h("iframe", { src: ruta, sandbox: "allow-scripts", title: m.titulo || "HTML", referrerpolicy: "no-referrer" });
          marco.loading = "lazy";
          fig.append(marco);
        }
        const sl = window.SBV && m.origen ? window.SBV.sello({ origen: m.origen }) : null;
        if (sl) fig.append(h("div", { class: "cj-portada-origen" }, sl));
        caja.append(fig);
      });
      return caja;
    }

    // «Acción en tu PC»: se distingue de una pregunta por el icono del ordenador y por sus pasos (pasos.js).
    const pastillaPc = (tipo) => h("span", { class: "cj-pill cj-pill-pc" }, window.SBPASOS.iconoPc(13), tipo.nombre);
    const ENL = (t) => window.SBPASOS.enlazar(t); // las direcciones se tocan
    const manualDom = (c) => (c.tipo === "accion" ? window.SBPASOS.dom(c.manual || []) : null);

    // Como en una red social: logo, proyecto y hace cuánto. El tipo solo se ve en una «Acción en tu PC» (se hace fuera de aquí) y la
    // urgencia solo si es P1; lo demás lo oye el lector de pantalla.
    function cabPost(c, tipo, proyecto, hace, nav) {
      return h("header", { class: "cj-post-cab" },
        h("span", { class: "cj-post-av", "aria-hidden": "true" }, marca(c.scope, 32)),
        h("span", { class: "cj-post-quien" }, h("b", {}, proyecto), h("small", {}, hace)),
        h("span", { class: "cj-post-der" }, nav,
          c.prioridad < 2 ? h("span", { class: `cj-prio p${c.prioridad}`, title: (c.motivos || []).join(" · ") }, `P${c.prioridad}`) : null,
          c.tipo === "accion" ? pastillaPc(tipo) : h("span", { class: "cj-post-tipo cj-oculto" }, tipo.nombre)));
    }
    // El detalle de un post es una lámina, como la página de un documento: con imágenes, la última de su tira; sin ellas, bajo el
    // texto. Lo que no cabe se funde, y tocarla despliega el post entero (abierta, ya no lo pliega).
    const laminaDom = (v, partes) => (partes.length ? PZ.marco(partes, v.btnMas, "cj-lamina cj-post-detalle") : null);
    const tablaDom = (filas) => PZ.tabla(filas.map((f) => ({ ...f, v: ENL(f.v) })));
    // La foto de los objetivos (`c.metas`): la misma pieza en cualquier tarjeta que la traiga.
    const metasDom = (c) => (c.metas ? PZ.metas(c.metas, { fecha: P.fechaCorta, color: (id) => P.colorProyecto(id).a }) : null);
    // Desplegar un post entero: el post y su lámina van a la vez.
    function abrirPost(v, abierto) {
      v.el.classList.toggle("abierto", abierto);
      const l = v.el.querySelector(".cj-lamina");
      if (l) l.classList.toggle("abierta", abierto);
    }
    // Lo secundario, en el «⋯» de arriba a la derecha: ir a la conversación, saltarla, delegarla o quitarla.
    function menuPost(cab, ...botones) {
      const suyos = botones.filter((b) => b && !b.hidden);
      if (!suyos.length) return;
      const mas = menuDom("Más acciones de esta carta", "cj-menu-post");
      mas.lista.append(...suyos);
      cab.append(mas.caja);
    }

    function postDom(F, c) {
      if (c.grupo) return grupoPostDom(F, c);
      const tipo = tipoDeCarta(c);
      const st = estadoDe(F, c);
      const v = { c, firma: firmaPost(c) };
      const pasos = c.pasos || [];
      const multiPaso = pasos.length > 1 || pasos.some((p) => p.multi);
      // Dos opciones en columnas, cada una con su imagen: las dos imágenes, cada una encima de la suya (se abren en grande).
      const deOpciones = P.enDosColumnas(c) && !(c.medios || []).filter(Boolean).length ? pasos[0].opciones.map((o) => P.medioDe({ clase: "imagen", id: o.imagen, titulo: o.label })) : [];
      const parejas = deOpciones.length === 2 && deOpciones.every(Boolean);
      const medios = parejas ? deOpciones : P.mediosDePost(c);
      const proyecto = c.scope === "*" ? "Para todos" : E.c.nombreScope(c.scope);
      // el título es la decisión; el nombre de la cosa («Envío de prueba») baja a la línea de arriba, para reconocerla
      const { titulo: decision, nombre } = P.tituloDePost(c);
      const hace = (nombre ? [nombre, c.since ? E.c.hace(c.since) : ""] : [c.since ? E.c.hace(c.since) : "", c.tema]).filter(Boolean).join(" · ");
      // quién: el logo de la empresa hace de avatar, el proyecto de autor; a la derecha, el «⋯»
      const cab = cabPost(c, tipo, proyecto, hace, null);
      // un permiso se lee entero antes de contestar: su título nunca se recorta
      const titulo = h("h2", { class: `cj-post-titulo${String(decision).length > P.TITULO_LARGO ? " largo" : ""}${pasos.some((p) => p.permiso) ? " entero" : ""}` }, decision);
      // el texto: recortado a 2 líneas con «Ver más», que despliega el post entero (título, texto, efectos y el detalle: Hicimos / Necesito…)
      const { filas: todas, sueltas } = P.partirDetalle(c);
      const filas = todas.filter((f) => !c.aLaVista || f.k !== c.aLaVista.k); // lo que ya está a la vista no se repite en la lámina
      const hnd = tablaDom(filas);
      const extra = sueltas.length ? h("p", { class: "cj-extra" }, ENL(sueltas.join(" · "))) : null;
      const ficha = (c.ficha || []).length ? h("div", { class: "cj-post-ficha" }, h("small", {}, "Ficha técnica"), h("ul", {}, ...c.ficha.map((f) => h("li", {}, f)))) : null;
      const detalle = [hnd, extra, ficha].filter(Boolean);
      const cuerpo = c.texto ? h("div", { class: "cj-post-cuerpo" }, h("p", { class: "cj-post-texto" }, ENL(c.texto))) : null;
      // lo que una carta no deja plegar: se lee antes de contestar
      const vista = c.aLaVista ? h("p", { class: "cj-post-vista" }, h("b", {}, c.aLaVista.k), " ", ENL(c.aLaVista.v)) : null;
      // «Ver más», el único del post. `ajustarPosts` lo quita si no hay nada recortado ni detalle.
      const btnMas = PZ.verMas((abierto) => {
        abrirPost(v, abierto);
        if (!abierto && v.el.getBoundingClientRect().top < 0) v.el.scrollIntoView({ block: "start" }); // al plegar no se pierde el sitio
      }, "post");
      btnMas.classList.add("cj-post-mas");
      v.btnMas = btnMas;
      const lamina = laminaDom(v, detalle); // su «Ver más» va dentro de lo que despliega
      const metas = metasDom(c);
      const portadas = medios.length ? portadasDom(c, medios) : null;
      if (parejas) portadas.classList.add("parejas");
      const cifras = c.cifras.length ? h("dl", { class: "cj-cifras" }, ...c.cifras.slice(0, 3).map((x) => h("div", {}, h("dt", {}, x.k), h("dd", {}, x.v)))) : null;
      const vence = venceDe(c, pasos.find((p) => !p.informativo) || pasos[0]);
      // las respuestas: las de la carta abierta (opciones con su letra, estrellas, Sí / No…), en el sitio
      const resp = h("div", { class: `cj-resp t-${c.tipo}${P.enDosColumnas(c) ? " dos" : ""}`, role: "group", "aria-label": `Respuestas: ${tipo.nombre}` });
      const apartar = c.tipo === "sino" ? "noimporta" : "nomeimporta"; // la salida sin decidir va en el «⋯»
      const noImporta = h("button", { class: "cj-bar-b", type: "button", "data-resp": apartar, hidden: true }, apartar === "noimporta" ? "No importa" : "No me importa");
      noImporta.addEventListener("click", () => { F.vista = v; const r = P.respuestasDe(c, 0).find((x) => x.id === apartar); if (r) responder(F, c, r, noImporta); });
      const pintarResp = () => {
        const botones = respuestasDom(F, c, st, v, multiPaso, pintarResp);
        const k = botones.findIndex((b) => b.dataset && b.dataset.resp === apartar);
        if (k >= 0) { botones.splice(k, 1); noImporta.hidden = false; }
        // o todas las respuestas son un símbolo o ninguna: mezcladas, el texto parecería la única respuesta. Con un comentario a
        // medias el botón dice qué hace («Enviar y cerrar»), así que también se queda en texto.
        const dibujos = c.tipo === "pregunta" ? [] : botones.flatMap((x) => (x.matches("button") ? [x] : [...x.querySelectorAll("button[data-resp]")])).map((b) => {
          const r = P.respuestasDe(c, st.paso).find((x) => x.id === b.dataset.resp);
          const aMedias = r && r.id === "visto" && b.dataset.envia;
          return [b, r && !aMedias && (SIMBOLOS[r.id] || SIMBOLOS[r.label])];
        });
        if (dibujos.every(([, d]) => d)) for (const [b, d] of dibujos) aSimbolo(b, d);
        poner(resp, ...botones);
        resp.classList.toggle("simbolos", botones.length > 0 && botones.every((b) => b.matches(".sim, .val-fila, .cj-pulgares")));
        if (v.el && v.el.isConnected) ajustarPosts([v]);
      };
      v.repintarResp = pintarResp;
      pintarResp();
      const decide = (c.tipo === "pregunta" && !pasos.some((p) => p.informativo || p.permiso)) && !multiPaso
        ? h("button", { class: "cj-bar-b", type: "button", "data-resp": "noimporta" }, "Que decida el equipo") : null;
      if (decide) decide.addEventListener("click", () => { F.vista = v; responder(F, c, { id: "noimporta" }, decide); });
      // abajo, una fila de símbolos: responder (si se entiende con uno), comentar y, a la derecha, abrir en vivo
      const comentar = comentarDom(F, c, st, v, multiPaso);
      if (comentar) comentar.firstElementChild.replaceWith(trazo(BOCADILLO));
      const vivoUrl = vivoDe(c);
      const vivo = vivoUrl ? h("a", { class: "cj-vivo", href: vivoUrl, target: "_blank", rel: "noopener noreferrer" }, trazo(FUERA), h("span", { class: "cj-oculto" }, "Abrir en vivo")) : null;
      const conv = c.sesion || c.tarea ? h("button", { class: "cj-bar-b cj-ir-conv", type: "button" }, "Ir a la conversación") : null;
      if (conv) conv.addEventListener("click", () => irAConversacion(c));
      const enPost = (fn) => () => { F.vista = v; fn(); };
      const btnTarde = h("button", { class: "cj-bar-b", type: "button", hidden: sinAcciones(c) || c.fuente === "aviso" }, etiquetaDe(c, "tarde", "Más tarde"));
      const btnMal = h("button", { class: "cj-bar-b", type: "button", hidden: !GANCHOS.malPlanteada || (c.fuente !== "tarea" && c.fuente !== "chat") }, "Mal planteada");
      const btnDescartar = h("button", { class: "cj-bar-b", type: "button", hidden: sinAcciones(c) }, etiquetaDe(c, "descartar", "Descartar"));
      btnTarde.addEventListener("click", enPost(() => masTarde(F, c)));
      btnMal.addEventListener("click", enPost(() => { if (GANCHOS.malPlanteada && !F.hoja && !F.ocupada) GANCHOS.malPlanteada(ctx, F, c); }));
      btnDescartar.addEventListener("click", enPost(() => descartar(F, c)));
      menuPost(cab, conv, btnTarde, noImporta, decide, btnReglaDe(F, v, c), btnMal, btnDescartar);
      // Las respuestas con símbolo comparten fila al pie con comentar y «abrir en vivo». Sin símbolos (una pregunta, un Sí / No) esos
      // dos van arriba, junto al «⋯», y la publicación no gasta una fila más.
      const arriba = !resp.classList.contains("simbolos");
      if (arriba) cab.querySelector(".cj-post-der").append(...[comentar, vivo].filter(Boolean));
      const pie = h("footer", { class: "cj-post-pie" }, resp.classList.contains("simbolos") ? resp : null, arriba ? null : comentar, arriba ? null : vivo);
      const manual = manualDom(c); // «Copiar todo» va en la línea de los enlaces
      const enlaces = h("div", { class: "cj-post-enlaces" }, lamina ? null : btnMas, manual && manual.querySelector(".pasos-pc-todo"));
      // una imagen que solo acompaña a la decisión va en pequeño; la que hay que juzgar (demo, resultado, opciones con imagen), a lo ancho
      const alto = P.conMiniatura(c, medios)
        ? [h("div", { class: "cj-post-fila" }, h("div", { class: "cj-post-lado" }, titulo, cuerpo, enlaces), portadas), vista, metas, lamina]
        : [titulo, manual, cuerpo, vista, enlaces, portadas, metas, lamina];
      // crear un proyecto: se ve entero lo que se va a ejecutar antes de decir que sí
      v.el = h("article", { class: `cj-post${pasos.some((p) => p.entero) ? " entero" : ""}`, style: estiloProyecto(c.scope), "data-tipo": c.tipo, "data-key": c.key, "aria-label": `${tipo.nombre}: ${decision}` },
        cab, ...alto, cifras, vence ? h("p", { class: "cj-vence" }, vence) : null, pie.contains(resp) ? null : resp, pie.childElementCount ? pie : null);
      // lo que se toca dentro del post es de ese post: las hojas («Comentar», «Más tarde», «Cambiar»…) se abren en él
      v.el.addEventListener("click", () => { F.vista = v; }, true);
      return v;
    }

    // Los posts de la pestaña, uno por carta pendiente y en el orden del reparto (lo más prioritario y antiguo, primero). Se pinta por clave:
    // el que no cambió es el mismo nodo (conserva el scroll, lo escrito y las estrellas puestas), el que cambió se rehace, el que se
    // contestó se quita y el que vuelve (deshacer) se coloca en su sitio.
    function pintarFeed(V, cartas) {
      const F = E.feed;
      F.cartas = cartas;
      const posts = V.posts || (V.posts = new Map());
      const claves = new Set(cartas.map((c) => c.key));
      const salen = [...posts.keys()].filter((k) => !claves.has(k));
      const vuelven = cartas.filter((c) => F.idas.has(c.key) && !posts.has(c.key)).map((c) => c.key);
      for (const k of vuelven) { F.idas.delete(k); const s = V.salidas && V.salidas.get(k); if (s) s(); } // deshecha a media salida: sin restos
      const foto = salen.length || vuelven.length ? mirarFeed(V) : null;
      let efecto = false;
      for (const k of salen) {
        const p = posts.get(k);
        if (F.hoja && p.v.el.contains(F.hoja)) cerrarHoja(F);
        if (F.sale.has(k) && foto && !quieto() && implosionar(V, k, p.v.el, foto)) efecto = true;
        else p.v.el.remove();
        posts.delete(k);
      }
      F.sale.clear();
      const sigue = (n) => { while (n && n.classList.contains("sale")) n = n.nextSibling; return n; }; // lo que está saliendo no cuenta para el orden
      let previo = null;
      for (const c of cartas) {
        let p = posts.get(c.key);
        const firma = firmaPost(c);
        const abierta = !!(p && F.hoja && p.v.el.contains(F.hoja)); // con una hoja abierta (escribiendo un comentario) el post no se rehace
        if (!p || (p.v.firma !== firma && !abierta)) {
          let v;
          try { v = postDom(F, c); } catch (e) { console.warn("cartas: una carta mal formada no sale", c.key, e); continue; }
          if (p) { const poner = PZ.recordar(p.v.el); p.v.el.replaceWith(v.el); poner(v.el); }
          p = { v, nuevo: true };
          posts.set(c.key, p);
        }
        const esperado = sigue(previo ? previo.nextSibling : V.feedLista.firstChild);
        if (p.v.el !== esperado) V.feedLista.insertBefore(p.v.el, esperado);
        previo = p.v.el;
      }
      // se añade, sin vaciar la lista: la última carta aún puede estar saliendo
      if (!cartas.length) { if (!V.feedLista.querySelector(".cj-feed-vacio")) V.feedLista.append(h("p", { class: "cj-vacio cj-feed-vacio" }, "No queda nada por contestar. Lo que llegue aparece aquí.")); }
      else V.feedLista.querySelectorAll(".cj-feed-vacio").forEach((x) => x.remove());
      const todos = medirFeed(V) || V.porMedir; // otro alto: se ajustan todos, no solo los nuevos
      V.porMedir = false;
      ajustarPosts([...posts.values()].filter((p) => todos || p.nuevo).map((p) => p.v), () => { for (const p of posts.values()) p.nuevo = false; });
      if (foto) recolocarFeed(V, foto, salen, vuelven, efecto);
      if (!V.fuentes && document.fonts) { V.fuentes = true; document.fonts.ready.then(() => ajustarPosts([...V.posts.values()].map((p) => p.v))); } // Inter no mide lo mismo que la de reserva
    }
    // --- salir del feed: la carta implosiona y lo de abajo sube a su sitio (DESIGN.md, «El Feed») ----------------------
    // Dónde está cada post antes de quitar nada: `ve` es lo que se ve (con un deslizamiento a medias) y `top`/`bottom`, su sitio real.
    function mirarFeed(V) {
      const scroll = V.raiz.closest("#content");
      if (!scroll || !V.feedLista.offsetParent) return null;
      const els = [...V.feedLista.children].filter((x) => x.classList.contains("cj-post") && !x.classList.contains("sale"));
      const ve = new Map(els.map((x) => [x, x.getBoundingClientRect().top]));
      for (const a of V.desliza || []) a.cancel();
      V.desliza = [];
      const vista = scroll.getBoundingClientRect();
      const barra = Math.max(vista.top, V.spacer.parentNode.getBoundingClientRect().bottom);
      scroll.style.overflowAnchor = "none"; // el sitio lo pone `recolocarFeed`, no el anclaje del navegador
      const items = els.map((el) => { const r = el.getBoundingClientRect(); return { key: el.dataset.key, ve: ve.get(el), top: r.top, bottom: r.bottom }; });
      return { scroll, barra, suelo: vista.bottom, items };
    }
    // Se sostiene lo que se estaba leyendo (el primer post a la vista). Si es el que se fue, el siguiente empieza donde empezaba (o bajo
    // la barra, si se había bajado dentro de él). Cuando la lista se queda corta, un hueco al final evita que el navegador suba la vista.
    function recolocarFeed(V, foto, salen, vuelven, efecto) {
      const { scroll, barra, items } = foto, posts = V.posts;
      const fuera = new Set(salen), vueltos = new Set(vuelven.map((k) => posts.get(k).v.el));
      const i = items.findIndex((x) => x.bottom > barra + 1), lector = items[i];
      let el = null, top = 0;
      if (lector && fuera.has(lector.key)) {
        const sig = items.slice(i + 1).find((x) => posts.has(x.key));
        if (sig) { el = posts.get(sig.key).v.el; top = Math.max(lector.top, barra); }
      } else if (lector) {
        el = posts.get(lector.key).v.el; top = lector.top;
        // deshecho justo encima de lo que se lee: la que vuelve ocupa su sitio de antes
        if (lector.top >= barra - 1) for (let x = el.previousElementSibling; x && (vueltos.has(x) || x.classList.contains("sale")); x = x.previousElementSibling) if (vueltos.has(x)) el = x;
      }
      // solo hay hueco si queda algún post por debajo del que se fue: la última carta no deja la pantalla vacía
      const debajo = items.some((x, k) => fuera.has(x.key) && items.slice(k + 1).some((y) => posts.has(y.key)));
      const quiere = el ? scroll.scrollTop + el.getBoundingClientRect().top - top : null;
      let falta = 0;
      if (quiere !== null && (debajo || vuelven.length)) {
        V.feedLista.style.paddingBottom = `${scroll.clientHeight}px`; // con la lista más corta que la pantalla, `scrollHeight` no dice cuánto falta
        falta = Math.max(0, Math.ceil(quiere - (scroll.scrollHeight - 2 * scroll.clientHeight)));
      }
      V.feedLista.style.paddingBottom = falta ? `${falta}px` : "";
      if (quiere !== null) scroll.scrollTop = quiere;
      requestAnimationFrame(() => { scroll.style.overflowAnchor = ""; });
      if (!efecto) return;
      for (const x of items) { // el hueco se cierra: cada post a la vista se desliza desde donde se veía
        const p = posts.get(x.key);
        if (!p) continue;
        const r = p.v.el.getBoundingClientRect(), d = x.ve - r.top;
        if (Math.abs(d) < 1 || Math.min(r.top, x.ve) > foto.suelo || Math.max(r.bottom, r.bottom + d) < barra) continue;
        V.desliza.push(p.v.el.animate([{ transform: `translateY(${d}px)` }, { transform: "none" }], { duration: SALE_MS, delay: SALE_MS, easing: "cubic-bezier(.4,0,.2,1)", fill: "backwards" }));
      }
      const vacio = V.feedLista.querySelector(".cj-feed-vacio");
      if (vacio) vacio.animate([{ opacity: 0 }, { opacity: 1 }], { duration: SALE_MS, delay: SALE_MS, fill: "backwards" });
    }
    // El post se queda fijo donde estaba (sin moverlo del DOM: no pierde su carrusel ni sus marcos), inerte, y encoge hacia el centro
    // de su parte visible; ahí aparece el logo con un anillo que se cierra. Devuelve `false` si no se veía (se quita sin más).
    function implosionar(V, key, el, foto) {
      const r = el.getBoundingClientRect(), arriba = Math.max(r.top, foto.barra), abajo = Math.min(r.bottom, foto.suelo);
      if (abajo - arriba < 8 || !el.animate) return false;
      const x = r.left + r.width / 2, y = (arriba + abajo) / 2;
      el.classList.add("sale");
      el.inert = true;
      el.setAttribute("aria-hidden", "true");
      el.removeAttribute("data-key");
      Object.assign(el.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px`, clipPath: `inset(${arriba - r.top}px 0 ${r.bottom - abajo}px 0)`, transformOrigin: `50% ${y - r.top}px` });
      const logo = h("span", { class: "cj-implo", "aria-hidden": "true", style: `left:${x}px;top:${y}px` }, h("i", {}),
        svg("svg", { viewBox: "480 410 640 780", width: "36", height: "44", fill: "none", stroke: "currentColor", "stroke-width": "88", "stroke-linecap": "round", "stroke-linejoin": "round" },
          svg("path", { d: TRAZO_LOGO }), svg("circle", { cx: "719", cy: "632", r: "52", fill: "currentColor", stroke: "none" })));
      V.raiz.append(logo);
      el.animate([{ transform: "none", opacity: 1 }, { transform: "scale(.05)", opacity: 0 }], { duration: SALE_MS, easing: "cubic-bezier(.5,0,.9,.4)", fill: "forwards" });
      const vida = { duration: 180, delay: 110, fill: "both" }; // se ha ido a los 290 ms, antes de que le alcance lo que sube
      const fin = logo.animate([{ opacity: 0 }, { opacity: 1, offset: 0.25 }, { opacity: 1, offset: 0.7 }, { opacity: 0 }], vida);
      logo.lastElementChild.animate([{ transform: "scale(.5)" }, { transform: "scale(1)", offset: 0.35 }, { transform: "scale(.9)" }], { ...vida, easing: "ease-out" });
      logo.firstElementChild.animate([{ transform: "scale(1.7)" }, { transform: "scale(.85)" }], { ...vida, easing: "cubic-bezier(.2,.6,.3,1)" });
      const salidas = V.salidas || (V.salidas = new Map());
      const quitar = () => { el.remove(); logo.remove(); if (salidas.get(key) === quitar) salidas.delete(key); };
      salidas.set(key, quitar);
      fin.onfinish = quitar;
      return true;
    }
    // Con el teclado del móvil abierto la zona visible encoge: no se mide, para no apretar los posts a mitad de frase.
    const escribiendo = () => document.documentElement.classList.contains("teclado") || /^(INPUT|TEXTAREA)$/.test((document.activeElement || {}).tagName || "");
    // `render()` hace un `#content` nuevo cada vez: se vigila siempre el que está en la página (girar el móvil, cambiar la ventana).
    function vigilarAlto(V, scroll) {
      if (V.scroll === scroll || !window.ResizeObserver) return;
      V.scroll = scroll;
      // el hueco que sostiene el sitio se recoge según se sube: nunca se puede bajar a más vacío del que ya se ve
      scroll.addEventListener("scroll", () => {
        const hueco = parseFloat(V.feedLista.style.paddingBottom) || 0;
        // a media salida el `translateY` de los posts alarga `scrollHeight`: recoger ahora quitaría hueco que hace falta
        if (!hueco || (V.desliza && V.desliza.some((a) => a.playState === "running"))) return;
        const queda = Math.max(0, Math.ceil(hueco - (scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop)));
        if (queda < hueco) V.feedLista.style.paddingBottom = queda ? `${queda}px` : "";
      }, { passive: true });
      if (V.mide) V.mide.disconnect();
      V.mide = new ResizeObserver(() => { if (E.modo === "feed" && V.posts && medirFeed(V)) ajustarPosts([...V.posts.values()].map((p) => p.v)); });
      V.mide.observe(scroll);
    }
    document.addEventListener("focusout", () => setTimeout(() => { // lo que cambió mientras se escribía
      for (const V of E.vistas) if (V.propia && V.posts && E.modo === "feed" && V.raiz.isConnected && medirFeed(V)) ajustarPosts([...V.posts.values()].map((p) => p.v));
    }, 300));
    // El alto máximo de un post plegado: el 90 % de lo que se ve entre la barra del feed y el menú de abajo, para que asome el siguiente.
    // Devuelve si ha cambiado.
    function medirFeed(V) {
      const scroll = V.raiz.closest("#content");
      if (!scroll) return false;
      vigilarAlto(V, scroll);
      if (V.alto && escribiendo()) return false;
      const cab = V.spacer.parentNode;
      const alto = cab.offsetHeight ? Math.floor((scroll.clientHeight - cab.offsetHeight) * 0.9) : 0;
      if (alto <= 0 || alto === V.alto) return false;
      V.alto = alto;
      V.raiz.style.setProperty("--cj-alto", `${alto}px`);
      return true;
    }
    // Un post que no cabe en su alto aprieta por pasos (textos más cortos; después, sin los efectos de las opciones). Nada se corta sin
    // avisar: lo que se esconde sale con «Ver más», y si aun así no cabe, el post crece lo que necesite.
    const PASOS = ["", "apretado", "muy-apretado", "suelto"];
    // «Ver más» va en lo que despliega: la lámina o, si está entera, la línea bajo el texto.
    function ponerMas(v, donde) {
      if (v.btnMas.parentNode === donde) return;
      const foco = document.activeElement === v.btnMas;
      if (donde.classList.contains("cj-lamina")) donde.append(v.btnMas); else donde.prepend(v.btnMas);
      if (foco) v.btnMas.focus({ preventScroll: true });
    }
    function ajustarPosts(vistas, alMedir) {
      const visibles = vistas.filter((v) => !v.grupo && v.el.isConnected && v.el.offsetParent !== null); // un grupo va siempre desplegado
      if (!visibles.length) return;
      const scroll = visibles[0].el.closest("#content"), y = scroll ? scroll.scrollTop : 0; // medir pliega un momento: el sitio no se pierde
      const quita = (v) => v.el.classList.remove(...PASOS.slice(1));
      for (const v of visibles) { v.abierto = v.el.classList.contains("abierto"); abrirPost(v, false); v.el.classList.add("midiendo"); v.btnMas.hidden = false; const l = v.el.querySelector(".cj-lamina"); if (l) { l.classList.remove("corta"); ponerMas(v, l); } quita(v); } // se mide con «Ver más» puesto: si sale después, tiene que caber
      let quedan = visibles;
      for (const paso of PASOS.slice(1)) {
        quedan = quedan.filter((v) => v.el.scrollHeight > v.el.clientHeight + 1);
        if (!quedan.length) break;
        for (const v of quedan) { quita(v); v.el.classList.add(...PASOS.slice(1, PASOS.indexOf(paso) + 1)); }
      }
      const recortado = (x) => x.clientHeight === 0 || x.scrollHeight > x.clientHeight + 1 || x.scrollWidth > x.clientWidth + 1;
      // La lámina solo se funde si le falta algo sin contar su «Ver más»; en la muy apretada solo queda el enlace.
      const cortas = visibles.map((v) => {
        const l = v.el.querySelector(".cj-lamina");
        if (!l || l.firstElementChild.offsetParent === null) return false;
        const deMas = l.contains(v.btnMas) ? v.btnMas.offsetHeight + parseFloat(getComputedStyle(l).rowGap || 0) : 0;
        return l.scrollHeight - deMas > l.clientHeight + 1;
      });
      const falta = visibles.map((v, k) => cortas[k] || [...v.el.querySelectorAll(".cj-lamina>:first-child,.cj-post-quien small,.cj-post-titulo,.cj-post-texto,.cj-op-t small,.cj-cifras dd")].some(recortado));
      visibles.forEach((v, k) => {
        const l = v.el.querySelector(".cj-lamina");
        if (!l) return;
        l.classList.toggle("corta", cortas[k]);
        if (falta[k] && !cortas[k] && !v.el.classList.contains("muy-apretado")) ponerMas(v, v.el.querySelector(".cj-post-enlaces")); // la lámina está entera: lo que se despliega es el texto
      });
      visibles.forEach((v, k) => { v.btnMas.hidden = !falta[k]; abrirPost(v, v.abierto && falta[k]); v.el.classList.remove("midiendo"); });
      if (scroll && scroll.scrollTop !== y) scroll.scrollTop = y;
      if (alMedir) alMedir();
    }
    // Escape cierra la hoja abierta en un post.
    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape") return;
      const deMenu = cerrarMenus();
      if (deMenu) { deMenu.focus(); ev.preventDefault(); return; }
      if (E.juego || !E.feed || !E.feed.hoja) return;
      // la que se abrió desde el «⋯» devuelve el foco a él
      const menu = E.feed.hoja.dataset.vuelve === "menu" ? (E.feed.hoja.closest(".cj-post") || E.feed.hoja).querySelector(".cj-menu-post .cj-menu-b") : null;
      cerrarHoja(E.feed); ev.preventDefault();
      if (menu) menu.focus();
    });

    // ================================================================================================================
    // La carta abierta: a pantalla completa, con la barra de acciones abajo
    // ================================================================================================================
    // El estado del juego: el montón (las cartas de un proyecto, las de «Para todos» o el Top 5), la que se ve y lo elegido.
    function abrirJuego(scope, indice, disparador) {
      if (E.juego) return;
      if (E.feed) cerrarHoja(E.feed); // una hoja abierta en el feed no se queda debajo del juego
      const cartas = delMonton(scope, repartir());
      if (!cartas.length) return;
      const J = { scope, cartas, i: Math.max(0, Math.min(cartas.length - 1, indice)), disparador, sel: new Map(), cerrada: false, total0: cartas.length, previo: document.activeElement };
      E.juego = J;
      const raiz = document.getElementById("root"), inertPrevio = !!(raiz && raiz.inert);
      J.pos = h("span", { class: "cj-pos", "aria-live": "polite" });
      J.btnTarde = h("button", { class: "cj-bar-b", type: "button" }, "Más tarde");
      J.btnMal = h("button", { class: "cj-bar-b", type: "button" }, "Mal planteada"); // La carta no se entiende; se lo cuenta al editor
      J.btnDescartar = h("button", { class: "cj-bar-b", type: "button" }, "Descartar");
      J.btnX = h("button", { class: "cj-x", type: "button", "aria-label": "Cerrar el montón" }, svgX());
      J.btnUndo = botonUndo();
      J.ant = h("button", { class: "cj-paso ant", type: "button", "aria-label": "Carta anterior" }, "‹");
      J.sig = h("button", { class: "cj-paso sig", type: "button", "aria-label": "Carta siguiente" }, "›");
      J.escena = h("div", { class: "cj-escena" });
      J.aviso = h("div", { class: "cj-aviso", role: "status", "aria-live": "polite", hidden: true });
      J.el = h("div", { class: "cj-juego", role: "dialog", "aria-modal": "true", "aria-label": "Feed de cartas" },
        h("div", { class: "cj-barra" }, J.pos, h("span", { class: "spacer" }), J.btnUndo, J.btnX),
        h("div", { class: "cj-mesa" }, J.ant, J.escena, J.sig), J.aviso);
      J.btnX.addEventListener("click", () => cerrarJuego(false));
      J.ant.addEventListener("click", () => pasar(-1));
      J.sig.addEventListener("click", () => pasar(1));
      J.btnTarde.addEventListener("click", () => masTarde(J));
      J.btnMal.addEventListener("click", () => { const c = J.cartas[J.i]; if (c && GANCHOS.malPlanteada && !J.hoja && !J.ocupada) GANCHOS.malPlanteada(ctx, J, c); });
      J.btnDescartar.addEventListener("click", () => descartar(J));
      const tecla = (ev) => {
        if (document.querySelector(".vis-full")) return; // el visor de imágenes manda mientras está abierto
        if (ev.key === "Escape") { if (J.hoja) cerrarHoja(); else cerrarJuego(false); ev.preventDefault(); return; }
        if (ev.key === "Tab") { atrapar(ev); return; }
        const f = document.activeElement;
        if (f && /^(INPUT|TEXTAREA|SELECT|VIDEO|IFRAME)$/.test(f.tagName || "")) return;
        if (f && f.closest && f.closest(".carr-pista")) return; // con el foco en las preguntas de un grupo, ← → pasan de pregunta (lo hace el carrusel)
        if (ev.key === "ArrowRight") { pasar(1); ev.preventDefault(); }
        else if (ev.key === "ArrowLeft") { pasar(-1); ev.preventDefault(); }
      };
      const atrapar = (ev) => {
        const foco = [...J.el.querySelectorAll("button, input, textarea, a[href], [tabindex]")].filter((x) => !x.disabled && !x.hidden && x.getClientRects().length && x.tabIndex >= 0 && !x.closest("[inert]"));
        if (!foco.length) return;
        const [a, z] = [foco[0], foco[foco.length - 1]];
        if (ev.shiftKey && document.activeElement === a) { ev.preventDefault(); z.focus(); }
        else if (!ev.shiftKey && document.activeElement === z) { ev.preventDefault(); a.focus(); }
      };
      document.addEventListener("keydown", tecla, true);
      // El anillo de foco es del teclado: abrir o pasar de carta con el dedo no lleva el foco a una respuesta.
      J.teclado = false;
      const alTeclado = () => { J.teclado = true; }, alDedo = () => { J.teclado = false; };
      document.addEventListener("keydown", alTeclado, true);
      document.addEventListener("pointerdown", alDedo, true);
      let empujada = false;
      const alAtras = () => { if (!(history.state && history.state.sbCarta)) cerrarJuego(true); };
      try { history.pushState({ ...(history.state || {}), sbCarta: 1 }, ""); empujada = true; } catch (_) { /* sin historial */ }
      window.addEventListener("popstate", alAtras);
      J.cerrar = (desdeAtras, alTerminar) => {
        if (J.cerrada) return;
        J.cerrada = true;
        document.removeEventListener("keydown", tecla, true);
        document.removeEventListener("keydown", alTeclado, true);
        document.removeEventListener("pointerdown", alDedo, true);
        window.removeEventListener("popstate", alAtras);
        J.el.remove();
        if (raiz) raiz.inert = inertPrevio;
        E.juego = null;
        refrescarUndo(); // la portada recoge el ↶ con lo que siga esperando
        vozAlCerrar(J); // lo que la voz tenía retenido sigue, pero ya no en la carta: el «Deshacer» pasa a la pastilla
        // Lo contestado sigue esperando sus 50 s también fuera del juego (el ↶ de la portada lo deshace); `irse` lo manda si la página se cierra.
        // El foco y lo que sigue esperan al «atrás» que cierra el historial (con un respaldo): si no, la vista se vuelve a montar y los pierde.
        const despues = () => {
          const f = J.disparador && J.disparador.isConnected ? J.disparador : J.previo;
          if (alTerminar) alTerminar();
          else if (f && f.focus) f.focus({ preventScroll: true });
        };
        if (empujada && !desdeAtras) {
          let hecho = false;
          const una = () => { if (!hecho) { hecho = true; setTimeout(despues, 0); } };
          window.addEventListener("popstate", una, { once: true });
          setTimeout(una, 400);
          try { history.back(); } catch (_) { una(); }
        } else setTimeout(despues, 0);
        pintarVista();
      };
      document.body.append(J.el);
      if (raiz) raiz.inert = true;
      pintarCarta(false);
      refrescarUndo();
      enfocarPrincipal();
    }
    function enfocarPrincipal() {
      const J = E.juego;
      if (!J) return;
      const f = document.activeElement;
      if (f && f !== document.body && J.el.contains(f) && f.isConnected && !f.closest(".cj-carta[data-viejo]")) return;
      if (!J.teclado) { J.el.tabIndex = -1; J.el.focus({ preventScroll: true }); return; } // el foco queda en el diálogo, sin anillo
      (J.escena.querySelector(".cj-resp .cj-r.pri, .cj-resp .cj-op.rec, .cj-resp .cj-op, .cj-resp .cj-r") || J.btnX).focus({ preventScroll: true });
    }
    const svgX = () => svg("svg", { viewBox: "0 0 24 24", width: "18", height: "18", "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": "1.6", "stroke-linecap": "round" }, svg("path", { d: "M6 6l12 12M18 6L6 18" }));
    const cerrarJuego = (desdeAtras, alTerminar) => { if (E.juego) E.juego.cerrar(desdeAtras, alTerminar); };

    function pasar(d) {
      const J = E.juego;
      if (!J || J.hoja) return;
      const k = J.i + d;
      if (k < 0 || k >= J.cartas.length) return;
      vozCancelar(J, "Cancelado: no he hecho nada.");
      J.i = k;
      pintarCarta(true);
    }

    // Los datos llegaron de nuevo: lo contestado en otro sitio sale del montón, y la que se ve no cambia de sitio.
    function actualizarJuego(todas) {
      const J = E.juego;
      if (!J || J.cerrada) return;
      // El Top 5 es una lista fija mientras se juega (lo contestado sale, nada entra); un proyecto ve también lo que le llega.
      const vivas = new Map((J.scope === "top" ? todas : todas.filter((c) => c.scope === J.scope)).map((c) => [c.key, c]));
      const porPregunta = new Map();
      for (const c of vivas.values()) for (const k of clavesDe(c)) porPregunta.set(k, c);
      const actual = J.cartas[J.i] ? clavesDe(J.cartas[J.i]) : [];
      const quedan = [...new Set(J.cartas.map((c) => vivas.get(c.key) || porPregunta.get(clavesDe(c).find((k) => porPregunta.has(k)))).filter(Boolean))];
      if (!quedan.length) { J.cartas = []; pintarCarta(false); return; }
      const k = quedan.findIndex((c) => clavesDe(c).some((x) => actual.includes(x)));
      const cambioDeCarta = k < 0;
      J.cartas = quedan;
      J.i = k >= 0 ? k : Math.min(J.i, quedan.length - 1);
      // Si la carta que se ve ya es la misma, no se repinta (se perdería lo que se está escribiendo o marcando).
      if (cambioDeCarta || !J.vista || J.vista.firma !== firmaCarta(J.cartas[J.i])) pintarCarta(cambioDeCarta);
      else posicion();
    }
    // La línea de «vence sola» de cada pregunta; en un grupo cada una trae el `vence` de su carta.
    const venceDe = (c, p) => P.lineaVence((p && p.vence) || (c.dato || {}).vence, p);
    const lineaDom = (c, p) => (venceDe(c, p) ? h("p", { class: "cj-vence" }, venceDe(c, p)) : null);
    const firmaCarta = (c) => JSON.stringify([c.key, c.titulo, c.texto, c.detalle, c.ficha, c.tema, c.prioridad, c.enlace, (c.dato && c.dato.version) || 0, c.dato && c.dato.id, (c.dato && c.dato.at) || "", c.grupo ? c.grupo.firma : null, c.metas || null, (c.pasos || []).map((p) => venceDe(c, p))]);
    function posicion() {
      const J = E.juego;
      J.pos.textContent = `${J.scope === "top" ? "TOP 5" : "FEED"} · ${J.i + 1} DE ${J.cartas.length}`;
      J.ant.disabled = J.i <= 0; J.sig.disabled = J.i >= J.cartas.length - 1;
    }

    // --- la carta -------------------------------------------------------------------------------------------------
    // Una carta que pasa a grupo (llega otra pregunta de su conversación) o un grupo que se queda en una cambia de clave: lo marcado
    // se busca por el id de sus preguntas y se muda a la clave nueva.
    function heredar(J, c) {
      const ids = c.grupo ? c.pasos.map((p) => p.id) : c.pasos.map((_, k) => `${c.key}#${k}`);
      const marcas = new Map(), viejas = [];
      for (const [key, st] of J.sel) {
        const suyos = st.ids || st.elegidas.map((_, k) => `${key}#${k}`);
        if (!suyos.some((id) => ids.includes(id))) continue;
        viejas.push(key);
        suyos.forEach((id, k) => marcas.set(id, { elegidas: st.elegidas[k], otra: st.otra[k], adj: (st.adj || [])[k], deleg: (st.deleg || [])[k], reglas: (st.reglas || [])[k], actual: k === st.paso }));
      }
      if (!viejas.length) return;
      for (const key of viejas) J.sel.delete(key);
      const de = (campo, nuevo) => ids.map((id) => (marcas.get(id) || {})[campo] || nuevo());
      J.sel.set(c.key, { paso: Math.max(0, ids.findIndex((id) => (marcas.get(id) || {}).actual)), elegidas: de("elegidas", () => new Set()), otra: de("otra", () => ""), adj: de("adj", () => []), deleg: de("deleg", () => false), reglas: de("reglas", () => null), ids });
    }
    const estadoDe = (J, c) => {
      if (!J.sel.has(c.key)) heredar(J, c);
      if (!J.sel.has(c.key)) J.sel.set(c.key, { paso: 0, elegidas: [new Set()], otra: [""], adj: [] });
      const st = J.sel.get(c.key);
      if (c.grupo) alinearGrupo(st, c); // las marcas de un grupo siguen a su pregunta aunque el grupo crezca
      return st;
    };

    function pintarCarta(emerge) {
      const J = E.juego;
      if (!J) return;
      cerrarHoja();
      if (!J.cartas.length) {
        J.vista = null;
        J.pos.textContent = "FEED";
        poner(J.escena, h("div", { class: "cj-fin" }, h("p", { class: "cj-fin-t" }, J.scope === "top" ? "Top 5 jugado" : "Montón jugado"), h("p", { class: "cj-fin-x" }, "No queda ninguna carta por contestar aquí."),
          h("button", { class: "cj-r pri", type: "button", onclick: () => cerrarJuego(false) }, "Volver al Feed")));
        J.ant.disabled = J.sig.disabled = true;
        return;
      }
      const c = J.cartas[J.i];
      // Lo que solo se valida o se cambia (un reparto) no se puede descartar ni posponer desde el Mazo.
      J.btnTarde.hidden = J.btnDescartar.hidden = sinAcciones(c);
      if (c.fuente === "aviso") J.btnTarde.hidden = true; // el aviso del editor solo se da por visto, se aparta o se descarta
      J.btnMal.hidden = !GANCHOS.malPlanteada || (c.fuente !== "tarea" && c.fuente !== "chat"); // solo las preguntas que redacta el editor se pueden quejar de mal planteadas
      // Para un encargo, el botón de abajo es abandonarlo (cuenta como «abandonado» en la métrica), no «saltar» la carta.
      J.btnDescartar.textContent = etiquetaDe(c, "descartar", "Descartar");
      // «No lo vi»: en un resultado, «Más tarde» dice lo que es: aún no lo has mirado. La carta vuelve a su hora, sin veredicto ni abandono.
      J.btnTarde.textContent = etiquetaDe(c, "tarde", "Más tarde");
      posicion();
      const v = cartaDom(J, c);
      J.vista = v;
      const art = v.el;
      if (emerge && !quieto()) art.classList.add("emerge");
      J.escena.querySelectorAll(".cj-carta").forEach((x) => x.setAttribute("data-viejo", ""));
      const recordado = emerge ? null : PZ.recordar(J.escena);
      poner(J.escena, art);
      if (recordado) recordado(J.escena);
      if (emerge) enfocarPrincipal();
    }

    function cartaDom(J, c) {
      if (c.grupo) return grupoCartaDom(J, c);
      const tipo = tipoDeCarta(c);
      const it = c.dato;
      const st = estadoDe(J, c);
      const v = { c, firma: firmaCarta(c) };
      const pasos = c.pasos || [];
      const multiPaso = pasos.length > 1 || pasos.some((p) => p.multi);
      // cabecera: proyecto, prioridad, tema, tipo y hace cuánto
      const enlace = c.sesion || c.tarea
        ? h("button", { class: "cj-conv", type: "button", "aria-label": "Abrir la conversación" }, "Conversación ", h("span", { "aria-hidden": "true" }, "›"))
        : null;
      if (enlace) enlace.addEventListener("click", () => irAConversacion(c));
      const cab = h("header", { class: "cj-cab2" },
        h("span", { class: "cj-chip", style: estiloProyecto(c.scope) }, c.scope === "*" ? "Para todos" : E.c.nombreScope(c.scope)),
        marca(c.scope, 40),
        h("span", { class: "cj-tipo" }, c.tipo === "accion" ? null : h("b", {}, tipo.nombre), h("small", {}, c.since ? E.c.hace(c.since) : "")),
        h("span", { class: "spacer" }), enlace);
      // la pastilla de una «Acción en tu PC», la prioridad (solo si es alta o media) y el tema del editor, en una línea propia bajo la cabecera
      const etiquetas = c.prioridad < 3 || c.tema || c.tipo === "accion" ? h("div", { class: "cj-etiquetas" },
        c.tipo === "accion" ? pastillaPc(tipo) : null,
        c.prioridad < 3 ? h("span", { class: `cj-prio p${c.prioridad}`, title: (c.motivos || []).join(" · ") }, `P${c.prioridad}`) : null,
        c.tema ? h("span", { class: "cj-tema" }, c.tema) : null) : null;
      // título (2-4 palabras si lo redactó el editor) y subtítulo (la decisión)
      const titulo = h("h2", { class: "cj-titulo" }, c.titulo);
      const sub = c.texto ? h("p", { class: `cj-sub-carta${pasos.some((p) => p.entero) ? " entero" : ""}` }, ENL(c.texto)) : null;
      const { filas, sueltas } = P.partirDetalle(c);
      const hnd = tablaDom(filas);
      const extra = sueltas.length ? h("p", { class: "cj-extra" }, ENL(sueltas.join(" · "))) : null;
      const medio = c.medios.length ? medioDom(c, null) : null;
      // respuestas
      const resp = h("div", { class: `cj-resp t-${c.tipo}`, role: "group", "aria-label": `Respuestas: ${tipo.nombre}` });
      const pintarResp = () => poner(resp, ...respuestasDom(J, c, st, v, multiPaso, pintarResp));
      v.repintarResp = pintarResp;
      pintarResp();
      const decide = (c.tipo === "pregunta" && !pasos.some((p) => p.informativo || p.permiso)) && !multiPaso
        ? h("button", { class: `cj-decide${J.voz && J.voz.key === c.key && J.voz.accion === "decide_equipo" ? " voz-elegida" : ""}`, type: "button", "data-resp": "noimporta" }, "Que decida el equipo") : null;
      if (decide) decide.addEventListener("click", () => responder(J, c, { id: "noimporta" }, decide));
      const cifras = c.cifras.length ? h("dl", { class: "cj-cifras" }, ...c.cifras.slice(0, 3).map((x) => h("div", {}, h("dt", {}, x.k), h("dd", {}, x.v)))) : null;
      // Lo que no hace falta para decidir (códigos, ids, secciones) va plegado.
      const ficha = (c.ficha || []).length ? h("details", { class: "cj-ficha" }, h("summary", {}, "Ficha técnica"), h("ul", {}, ...c.ficha.map((f) => h("li", {}, f)))) : null;
      // Se lee en cinco segundos con título, subtítulo, pregunta y opciones: el detalle (Hicimos / Necesito / Desbloquea, lo suelto y la ficha) va plegado tras «Ver más».
      // Solo en las cartas que redactó el editor: las demás (Rumbo, resultados…) traen su detalle («Si no contestas», «Desbloquea») para decidir y se ven.
      const plegar = c.editor === "publicada";
      const masDentro = [hnd, extra, ficha].filter(Boolean);
      const mas = PZ.lamina(masDentro, plegar ? { compacta: true } : { fija: true });
      const cara = h("div", { class: "cj-cara" }, cab, etiquetas, titulo, sub, manualDom(c), metasDom(c), mas, medio ? medio.el : null, lineaDom(c, c.pasos.find((p) => !p.informativo) || c.pasos[0]), resp, decide, cifras);
      // el pie: el micro «Comentar» y «Abrir en vivo» siempre a la vista, la pista del gesto y la barra de acciones
      const comentar = comentarDom(J, c, st, v, multiPaso);
      const vivoUrl = vivoDe(c);
      const vivo = vivoUrl ? h("a", { class: "cj-vivo", href: vivoUrl, target: "_blank", rel: "noopener noreferrer" }, "Abrir en vivo ", h("span", { "aria-hidden": "true" }, "↗")) : null;
      const der = P.gestoDerecha(c);
      v.der = der;
      const pista = h("p", { class: "cj-pista-gesto" }, !der.r && (uiDe(c) || {}).izquierda ? "Se contesta tocando" : [der.r ? /*tr*/`→ elige ${letraDe(c, der.r)}` : "→ solo tocando", (uiDe(c) || {}).izquierda ? null : /*tr*/"← descarta"].filter(Boolean).join(" · "));
      const pie = h("footer", { class: "cj-pie" }, comentar || vivo ? h("div", { class: "cj-pie-fila" }, comentar, vivo) : null, pista, h("div", { class: "cj-acciones" }, J.btnTarde, J.btnMal, J.btnDescartar));
      v.gDer = h("span", { class: `cj-gesto ${der.r ? "der" : "no"}`, "aria-hidden": "true" }, der.r ? `Elegir ${letraDe(c, der.r)} · ${der.r.label}` : "Solo tocando");
      v.gIzq = h("span", { class: "cj-gesto izq", "aria-hidden": "true" }, etiquetaDe(c, "gestoIzq", "Descartar"));
      v.el = h("article", { class: `cj-carta${c.medios.length ? " con-medio" : ""}`, style: estiloProyecto(c.scope), "data-tipo": c.tipo, "data-key": c.key, "aria-label": `${tipo.nombre}: ${c.titulo}` },
        h("div", { class: "cj-interior" }, cara, pie), v.gDer, v.gIzq);
      v.medio = medio;
      gestos(J, v);
      return v;
    }
    // ================================================================================================================
    // El grupo de preguntas (DESIGN.md «Grupo de preguntas»)
    // ================================================================================================================
    // Varias preguntas seguidas de una conversación son UNA carta: cada una es una diapositiva de un carrusel (la siguiente asoma 16 px),
    // se marcan sin enviar y se mandan juntas con un solo botón («Enviar respuestas · 2 de 3»). Las marcas son borradores del dispositivo
    // (`st`, por clave del grupo): sobreviven a un repintado y a que el grupo crezca (se guardan por el id de cada pregunta).
    const listaDe = (ks) => (ks.length < 2 ? String(ks[0]) : `${ks.slice(0, -1).join(", ")} y ${ks[ks.length - 1]}`);
    const marcada = (st, k) => !!(st.elegidas[k].size || st.otra[k] || st.deleg[k] || (st.adj[k] || []).some((a) => a && a.id));
    // Al crecer o menguar el grupo, las marcas siguen a su pregunta (por id), no a su posición.
    function alinearGrupo(st, c) {
      const ids = c.pasos.map((p) => p.id);
      if (st.ids && st.ids.join("|") !== ids.join("|")) {
        const de = (arr, nuevo) => ids.map((id) => { const j = st.ids.indexOf(id); return j >= 0 && arr[j] !== undefined ? arr[j] : nuevo(); });
        st.elegidas = de(st.elegidas, () => new Set()); st.otra = de(st.otra, () => ""); st.adj = de(st.adj, () => []); st.deleg = de(st.deleg || [], () => false); st.reglas = de(st.reglas || [], () => null);
        const actual = st.ids[st.paso];
        st.paso = Math.max(0, ids.indexOf(actual));
      }
      st.ids = ids;
      st.deleg = st.deleg || [];
      ids.forEach((_, k) => { st.elegidas[k] = st.elegidas[k] || new Set(); if (st.otra[k] === undefined) st.otra[k] = ""; st.adj[k] = st.adj[k] || []; st.deleg[k] = !!st.deleg[k]; });
      if (!st.abierta) { // la primera vez, se abre en la primera sin marcar
        st.abierta = true;
        const k = ids.findIndex((_, i) => !marcada(st, i));
        st.paso = k >= 0 ? k : 0;
      }
    }
    // Lo que dice la segunda línea del botón y a dónde lleva si una pregunta de las que hay que tocar sigue sin marcar.
    function resumenGrupo(c, st) {
      const n = c.pasos.length;
      const sin = c.pasos.map((_, k) => k).filter((k) => !marcada(st, k));
      const tocan = sin.filter((k) => c.pasos[k].toca);
      const hechas = n - sin.length;
      if (tocan.length) return { n, hechas, sin, tocan, linea: `Contesta la ${tocan[0] + 1} · ${c.pasos[tocan[0]].toca}`, sub: "" };
      const nums = sin.map((k) => k + 1);
      // frases enteras, sin trozos sueltos: cada una tiene su traducción
      const sub = !sin.length ? "" : sin.length === n ? `las ${n} irán como “Que decida el equipo”` : sin.length === 1 ? `la ${nums[0]} irá como “Que decida el equipo”` : `las preguntas ${listaDe(nums)} irán como “Que decida el equipo”`;
      return { n, hechas, sin, tocan, linea: `Enviar respuestas · ${hechas} de ${n}`, sub };
    }
    // Una diapositiva: la pregunta con su título, su «para qué», su «Ver más», su medio, sus opciones y «Que decida el equipo».
    function diapoGrupo(J, c, st, v, k, feed) {
      const p = c.pasos[k];
      const pseudo = { detalle: p.detalle || [], editor: k === 0 || p.de === undefined ? c.editor : null, dato: c.dato };
      const el = h("div", { class: "cj-gd", "data-k": String(k) });
      const titulo = h("h2", { class: feed ? "cj-post-titulo cj-gd-t" : "cj-titulo cj-gd-t" }, p.titulo);
      const sub = p.texto ? h("p", { class: feed ? "cj-post-texto cj-gd-x" : "cj-sub-carta cj-gd-x" }, ENL(p.texto)) : null;
      const { filas, sueltas } = P.partirDetalle(pseudo);
      const hnd = tablaDom(filas);
      const extra = sueltas.length ? h("p", { class: "cj-extra" }, ENL(sueltas.join(" · "))) : null;
      const mas = PZ.lamina([hnd, extra], { compacta: !feed || !!c.metas, clave: `detalle-${p.id || k}` }); // con la foto de los objetivos encima, plegada del todo
      const medio = (p.medios || []).length ? medioDom({ medios: p.medios }, null).el : null;
      const toca = p.toca ? h("p", { class: "cj-gd-toca" }, `Solo la decides tú · ${p.toca}`) : null;
      const resp = h("div", { class: "cj-resp t-pregunta", role: "group", "aria-label": `Respuestas de la pregunta ${k + 1}` });
      const decide = p.toca ? null : h("button", { class: "cj-decide", type: "button", "data-resp": "noimporta", "aria-pressed": "false" }, "Que decida el equipo");
      if (decide) decide.addEventListener("click", () => marcarGrupo(J, c, st, v, k, { id: "noimporta" }));
      const pintar = () => {
        const out = [];
        const opciones = P.respuestasDe(c, k).filter((r) => r.id !== "otra");
        opciones.forEach((r, i) => {
          const on = st.elegidas[k].has(r.i);
          const b = PZ.opcion({ letra: letra(i), label: r.label, efecto: r.efecto, rec: r.rec, marcada: on, attrs: { "data-resp": r.id, "data-n": String(i + 1), "aria-pressed": String(on) } });
          b.addEventListener("click", () => marcarGrupo(J, c, st, v, k, r));
          out.push(b);
        });
        if (st.otra[k]) {
          const b = PZ.opcion({ letra: letra(opciones.length), label: "Tu respuesta", efecto: `«${corto(st.otra[k], 80)}»`, marcada: true, attrs: { "data-resp": "otra", "aria-pressed": "true" } });
          b.addEventListener("click", () => { st.paso = k; abrirOtra(J, c, st, v, true, v.repintarResp, false); });
          out.push(b);
        }
        poner(resp, ...out);
        if (decide) { decide.classList.toggle("on", !!st.deleg[k]); decide.setAttribute("aria-pressed", String(!!st.deleg[k])); }
        el.classList.toggle("marcada", marcada(st, k));
      };
      el.append(...[titulo, sub, mas, medio, toca, lineaDom(c, p), resp, decide].filter(Boolean));
      pintar();
      return { el, pintar };
    }
    // Tocar una opción la marca y NO envía; tocar la marcada la desmarca. La primera vez que se marca una pregunta, el carrusel pasa solo
    // a la siguiente sin marcar (200 ms; con `prefers-reduced-motion`, sin animar). Corregir una ya marcada no mueve nada.
    function marcarGrupo(J, c, st, v, k, r) {
      if (faltaDictado(J, c)) return;
      vozCancelar(J, "Vale, la has contestado tú.");
      const p = c.pasos[k], sel = st.elegidas[k], antes = marcada(st, k);
      if (r.id === "noimporta") {
        st.deleg[k] = !st.deleg[k];
        if (st.deleg[k]) { sel.clear(); st.otra[k] = ""; }
      } else {
        st.deleg[k] = false;
        if (p.multi) { if (sel.has(r.i)) sel.delete(r.i); else sel.add(r.i); }
        else if (sel.has(r.i)) sel.delete(r.i);
        else { sel.clear(); sel.add(r.i); st.otra[k] = ""; }
      }
      v.repintarResp();
      if (antes || !marcada(st, k)) return;
      const sig = c.pasos.findIndex((_, i) => i > k && !marcada(st, i));
      if (sig < 0) return;
      setTimeout(() => { if (st.paso === k && v.carr && v.el.isConnected) v.carr.ir(sig, true); }, quieto() ? 0 : 200);
    }
    // Todo el grupo en un solo mensaje: una línea por pregunta, en orden y con su `header`; la que falta, «Que decida el equipo». Todo o nada.
    function enviarGrupo(J, c, st) {
      if (J.ocupada || J.hoja) return;
      const r = resumenGrupo(c, st);
      if (r.tocan.length) return;
      const x = E.c;
      const datos = c.pasos.map((p, k) => {
        const delega = !marcada(st, k) || st.deleg[k];
        return { header: p.header, elegidas: delega ? ["Que decida el equipo"] : p.opciones.filter((o) => st.elegidas[k].has(o.i)).map((o) => o.texto), otra: delega ? "" : st.otra[k] || "", nota: "" };
      });
      const adj = st.adj.flatMap((l) => (l || []).filter((a) => a.id).map((a) => a.id));
      const texto = x.textoRespuestas(datos);
      const items = c.grupo.items;
      const enviar = (s) => (items.length === 1 ? x.responderChat(items[0].dato, texto, datos, s, adj) : x.responderGrupo(items.map((i) => i.dato), texto, datos, s, adj));
      // «Esto no me lo preguntes»: sus reglas se guardan al enviar, y solo las de lo que sigue en manos del equipo
      const reglas = (st.reglas || []).filter((r, k) => r && st.deleg[k]);
      // al irse la página (`s`) salen a la vez: la que esperase a la otra ya no saldría
      const commit = reglas.length ? (s) => (s ? Promise.all([...reglas.map((r) => r(s)), enviar(s)]) : reglas.reduce((antes, r) => antes.then(() => r(s)), Promise.resolve()).then(() => enviar(s))) : enviar;
      decidir(J, c, `Respuestas enviadas · ${r.hechas} de ${r.n}`, commit, "respuesta");
    }
    // El armazón del grupo, igual en la carta abierta y en el feed: indicador «1/3» con flechas, carrusel, «Comentar la 2 de 3» y el botón.
    function grupoDom(J, c, st, v, feed) {
      const n = c.pasos.length;
      const dia = c.pasos.map((_, k) => diapoGrupo(J, c, st, v, k, feed));
      const ind = h("span", { class: "cj-gi-n", role: "status", "aria-live": "polite" });
      const ant = h("button", { class: "cj-gi-b ant", type: "button", "aria-label": "Pregunta anterior" }, "‹");
      const sig = h("button", { class: "cj-gi-b sig", type: "button", "aria-label": "Pregunta siguiente" }, "›");
      const nav = h("span", { class: "cj-gi", "data-n": String(n) }, ant, ind, sig);
      const boton = h("button", { class: "cj-r pri cj-enviar", type: "button", "data-resp": "enviar" });
      const coment = h("button", { class: "cj-comentar", type: "button" });
      let carr = null;
      const indicar = () => {
        const k = carr ? carr.actual() : st.paso;
        poner(ind, h("span", { "aria-hidden": "true" }, `${k + 1}/${n}`), h("span", { class: "sr" }, `Pregunta ${k + 1} de ${n}`));
        ant.disabled = k <= 0; sig.disabled = k >= n - 1;
        const nota = st.otra[k];
        // en el post comparte fila con «Más tarde» y «Conversación ›»: «Comentar» a secas, como los demás (el «1/3» ya dice cuál)
        const cual = `Comentar la ${k + 1} de ${n}`;
        coment.setAttribute("aria-label", cual);
        poner(coment, iconoMic(), h("span", {}, feed ? "Comentar" : cual), nota ? h("small", {}, `«${corto(nota, 40)}»`) : null);
      };
      const pintarBoton = () => {
        const r = resumenGrupo(c, st);
        poner(boton, h("span", { class: "cj-enviar-l" }, r.linea), r.sub ? h("small", { class: "cj-enviar-x" }, r.sub) : null);
        boton.classList.toggle("pide", !!r.tocan.length);
        boton.classList.toggle("dos", !!r.sub);
      };
      carr = window.SBC.carrusel({ nombre: `Preguntas de la carta: ${c.titulo}`, diapositivas: dia.map((d) => d.el), numeros: true, asoma: true, sinFichas: true, alCambiar: (k) => { st.paso = k; indicar(); } });
      carr.el.classList.add("cj-grupo-carr");
      carr.ir(Math.min(st.paso, n - 1), false); // se abre en la primera sin marcar (o donde se quedó); la pista se coloca al medirse
      v.carr = carr;
      v.repintarResp = () => { dia.forEach((d) => d.pintar()); pintarBoton(); indicar(); };
      ant.addEventListener("click", () => carr.ir(carr.actual() - 1, true));
      sig.addEventListener("click", () => carr.ir(carr.actual() + 1, true));
      coment.addEventListener("click", () => { if (J.hoja || J.ocupada) return; st.paso = carr.actual(); abrirOtra(J, c, st, v, true, v.repintarResp); });
      boton.addEventListener("click", () => {
        const r = resumenGrupo(c, st);
        if (r.tocan.length) { carr.ir(r.tocan[0], true); return; } // lo legal se contesta tocando: lleva a esa pregunta
        enviarGrupo(J, c, st);
      });
      // En el feed la carta no deja huecos: la pista mide lo que la pregunta que se ve (las demás asoman recortadas).
      if (feed) {
        const ajustar = () => { const d = carr.pista.children[carr.actual()]; if (d && d.offsetHeight) carr.pista.style.height = `${d.offsetHeight}px`; };
        carr.pista.addEventListener("scroll", () => requestAnimationFrame(ajustar), { passive: true });
        if (typeof ResizeObserver === "function") { const ro = new ResizeObserver(ajustar); [...carr.pista.children].forEach((d) => ro.observe(d)); }
        requestAnimationFrame(ajustar);
      }
      indicar(); pintarBoton();
      return { carr, nav, boton, coment };
    }
    // Cada grupo con varias cartas: «Más tarde», «Mal planteada» y «Descartar» actúan sobre todas a la vez.
    const clavesDe = (c) => (c.grupo ? c.grupo.keys : [c.key]);
    const itemsDe = (c) => (c.grupo ? c.grupo.items : [{ key: c.key, id: c.id, dato: c.dato }]);

    function grupoCartaDom(J, c) {
      const tipo = tipoDeCarta(c);
      const st = estadoDe(J, c);
      const v = { c, firma: firmaCarta(c), grupo: true };
      const g = grupoDom(J, c, st, v, false);
      const enlace = c.sesion || c.tarea
        ? h("button", { class: "cj-conv", type: "button", "aria-label": "Abrir la conversación" }, "Conversación ", h("span", { "aria-hidden": "true" }, "›"))
        : null;
      if (enlace) enlace.addEventListener("click", () => irAConversacion(c));
      const cab = h("header", { class: "cj-cab2" },
        h("span", { class: "cj-chip", style: estiloProyecto(c.scope) }, c.scope === "*" ? "Para todos" : E.c.nombreScope(c.scope)),
        marca(c.scope, 40),
        h("span", { class: "cj-tipo" }, h("b", {}, tipo.nombre), g.nav),
        h("span", { class: "spacer" }), enlace);
      // «hace 5 h · tema» y la prioridad, en su línea (como en el brief): en 375 px no caben junto al indicador
      const etiquetas = h("div", { class: "cj-etiquetas cj-gd-meta" },
        c.since ? h("span", { class: "cj-hace" }, E.c.hace(c.since)) : null,
        c.tema ? h("span", { class: "cj-tema" }, c.tema) : null,
        c.prioridad < 3 ? h("span", { class: `cj-prio p${c.prioridad}`, title: (c.motivos || []).join(" · ") }, `P${c.prioridad}`) : null);
      const vivoUrl = vivoDe(c);
      const vivo = vivoUrl ? h("a", { class: "cj-vivo", href: vivoUrl, target: "_blank", rel: "noopener noreferrer" }, "Abrir en vivo ", h("span", { "aria-hidden": "true" }, "↗")) : null;
      // en un grupo no hay gestos de deslizar para contestar o descartar (el dedo es para pasar de pregunta) ni pista de gestos
      const pie = h("footer", { class: "cj-pie" }, h("div", { class: "cj-pie-fila" }, g.coment, vivo), g.boton, h("div", { class: "cj-acciones" }, J.btnTarde, J.btnMal, J.btnDescartar));
      v.el = h("article", { class: "cj-carta cj-grupo", style: estiloProyecto(c.scope), "data-tipo": c.tipo, "data-key": c.key, "data-n": String(c.pasos.length), "aria-label": `${tipo.nombre}, ${c.pasos.length} preguntas: ${c.titulo}` },
        h("div", { class: "cj-interior" }, h("div", { class: "cj-cara" }, cab, etiquetas, metasDom(c), g.carr.el), pie));
      return v;
    }
    function grupoPostDom(F, c) {
      const tipo = tipoDeCarta(c);
      const st = estadoDe(F, c);
      const v = { c, firma: firmaPost(c), grupo: true };
      const g = grupoDom(F, c, st, v, true);
      const proyecto = c.scope === "*" ? "Para todos" : E.c.nombreScope(c.scope);
      const hace = [c.since ? E.c.hace(c.since) : "", c.tema].filter(Boolean).join(" · ");
      const cab = cabPost(c, tipo, proyecto, hace, g.nav);
      const vivoUrl = vivoDe(c);
      const vivo = vivoUrl ? h("a", { class: "cj-vivo", href: vivoUrl, target: "_blank", rel: "noopener noreferrer" }, trazo(FUERA), h("span", { class: "cj-oculto" }, "Abrir en vivo")) : null;
      const conv = c.sesion || c.tarea ? h("button", { class: "cj-bar-b cj-ir-conv", type: "button" }, "Ir a la conversación") : null;
      if (conv) conv.addEventListener("click", () => irAConversacion(c));
      const enPost = (fn) => () => { F.vista = v; fn(); };
      const btnTarde = h("button", { class: "cj-bar-b", type: "button" }, "Más tarde");
      const btnMal = h("button", { class: "cj-bar-b", type: "button", hidden: !GANCHOS.malPlanteada }, "Mal planteada");
      const btnDescartar = h("button", { class: "cj-bar-b", type: "button" }, "Descartar");
      btnTarde.addEventListener("click", enPost(() => masTarde(F, c)));
      btnMal.addEventListener("click", enPost(() => { if (GANCHOS.malPlanteada && !F.hoja && !F.ocupada) GANCHOS.malPlanteada(ctx, F, c); }));
      btnDescartar.addEventListener("click", enPost(() => descartar(F, c)));
      // el mismo pie que cualquier post: comentar, «Más tarde», «Conversación ›» y el «⋯»
      menuPost(cab, conv, btnTarde, btnReglaDe(F, v, c), btnMal, btnDescartar);
      if (g.coment) g.coment.firstElementChild.replaceWith(trazo(BOCADILLO));
      const pie = h("footer", { class: "cj-post-pie" }, g.coment, vivo);
      v.el = h("article", { class: "cj-post cj-grupo abierto", style: estiloProyecto(c.scope), "data-tipo": c.tipo, "data-key": c.key, "data-n": String(c.pasos.length), "aria-label": `${tipo.nombre}, ${c.pasos.length} preguntas: ${c.titulo}` },
        cab, metasDom(c), g.carr.el, g.boton, pie);
      v.el.addEventListener("click", () => { F.vista = v; }, true);
      return v;
    }

    // El control que una extensión cuelga de cada pregunta (`BandejaExt.controlPregunta`, p. ej. «Esto no me lo preguntes»): en el
    // Feed va en el «⋯» del post y se abre en una hoja. Un grupo lleva uno por cada pregunta que lo forma.
    // Sin ese control, el del Feed (`regla.js`): no vale para permisos, avisos, «Acción en tu PC» ni lo que hay que contestar
    // tocando (legal, irreversible, dinero): una regla aprendida no puede saltarse eso.
    const preguntable = (c) => (c.fuente === "tarea" || c.fuente === "chat") && (c.tipo === "pregunta" || c.tipo === "sino")
      && !(c.pasos || []).some((p) => p.informativo || p.permiso) && (c.pasos || []).some((_p, k) => P.admiteRegla(c, k));
    const conReglaPropia = (c) => !!GANCHOS.noPreguntar && !conRegla(c) && preguntable(c);
    function btnReglaDe(F, v, c) {
      if (!conRegla(c) && !conReglaPropia(c)) return null;
      const b = h("button", { class: "cj-bar-b", type: "button", "data-accion": "regla" }, "Esto no me lo preguntes");
      b.addEventListener("click", () => { F.vista = v; if (conRegla(c)) hojaRegla(F, c); else GANCHOS.noPreguntar(ctx, F, c); });
      return b;
    }
    function hojaRegla(J, c) {
      if (J.hoja || J.ocupada) return;
      const items = c.grupo ? c.grupo.items : [c];
      // cada control, con el texto de su pregunta: en un grupo, el título de la conversación es el mismo para todas
      const controles = items.map((x) => ({ titulo: (x.dato.questions || []).map((q) => q.question).filter(Boolean).join(" / ") || x.dato.title, k: BandejaExt.controlDeCarta(c.fuente, x.dato) })).filter((x) => x.k && x.k.caja);
      if (!controles.length) return;
      for (const { k } of controles) k.caja.open = true;
      const hecho = h("button", { class: "cj-r sec", type: "button", onclick: () => cerrarHoja(J) }, "Hecho");
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "Esto no me lo preguntes", "data-vuelve": "menu" },
        ...controles.flatMap((x) => [controles.length > 1 ? h("p", { class: "cj-hoja-t" }, x.titulo) : null, x.k.caja]).filter(Boolean), hecho);
      J.vista.el.append(hoja);
      // lo elegido y sin guardar se guarda al cerrar la hoja
      J.hoja = hoja; J.hojaDe = { guardar: () => { for (const { k } of controles) if (k.pendiente()) k.guardar(); } };
      hecho.focus();
    }

    // La letra que lleva una respuesta en la carta (la misma que dice la voz): A, B, C… por orden de aparición.
    function letraDe(c, r) {
      const rs = P.respuestasDe(c, 0).filter((x) => x.id !== "otra" && x.id !== "noimporta");
      const k = rs.findIndex((x) => x.id === r.id);
      return k >= 0 && c.tipo === "pregunta" ? letra(k) : r.label;
    }
    // «Abrir en vivo»: la vista en vivo de lo que se pregunta (la URL que dejó el editor o la de un resultado por probar).
    function vivoDe(c) {
      const ui = uiDe(c), u = c.enlace || (ui && ui.vivo ? ui.vivo(c) : "") || "";
      return /^https?:\/\//i.test(u) ? u : "";
    }
    function irAConversacion(c) {
      const ir = () => { if (c.sesion) E.c.abrirSesion(c.sesion); else if (c.tarea && BandejaExt.hablarDeTarea) BandejaExt.hablarDeTarea(c.tarea, c.scope, c.dato.title || c.titulo); };
      const J = E.juego;
      if (J) J.cerrar(false, ir); // en el feed no hay juego que cerrar: se va directo
      else ir();
    }

    // --- el micro «Comentar»: siempre visible; cada carta lo recibe a su manera ----------------------------------------------------
    // Una pregunta: tu respuesta con tus palabras (voz o texto). Un aviso o una imagen: tu comentario o tu ajuste. Una regla o un
    // objetivo: el comentario viaja con lo que contestes. Un recordatorio: tu propia decisión. Un resultado: su opinión. Un aviso
    // del editor: va con la valoración. El reparto no se comenta.
    const CON_OTRA = new Set(["pregunta", "sino", "accion"]); // se contestan también con tus palabras
    function comentarDom(J, c, st, v, multiPaso) {
      const ui = uiDe(c);
      if ((c.fuente === "aviso" && !(c.tipo === "demostracion" && VALORACION && VALORACION.comentario)) || sinAcciones(c) || (ui && (typeof ui.sinComentar === "function" ? ui.sinComentar(c) : ui.sinComentar))) return null;
      const nota = ui && ui.notaViaja ? st.nota : CON_OTRA.has(c.tipo) ? st.otra[st.paso] : "";
      const b = h("button", { class: "cj-comentar", type: "button", "aria-label": "Comentar con voz o por texto" }, iconoMic(), h("span", {}, "Comentar"), nota ? h("small", {}, `«${corto(nota, 40)}»`) : null);
      b.addEventListener("click", () => {
        if (J.hoja || J.ocupada) return;
        if (CON_OTRA.has(c.tipo)) abrirOtra(J, c, st, v, multiPaso, v.repintarResp);
        else if (ui && ui.comentar) ui.comentar(ctx, J, c, st, v);
        else abrirComentario(J, c, st, v);
      });
      b.classList.toggle("con", !!(nota || st.ajuste || st.comentario || (CON_OTRA.has(c.tipo) && (st.adj[st.paso] || []).length))); // hay algo escrito
      v.btnComentar = b;
      return b;
    }
    // El cuadro de escribir de una hoja, el mismo del chat (`.c-form`): adjuntar, texto, micro y enviar. Se cierra con la ✕ o con
    // Escape, y lo escrito se queda. `o`: {titulo, ayuda, etiqueta, enviar (el nombre del botón), leer(), clave?, opcional?, sesion, adj?, ponerAdj?(lista),
    // guardar(texto), alCerrar?, alEnviar(texto, listos)}; `alEnviar` cierra la hoja si todo va bien o devuelve qué falta.
    // Un dictado sin acabar al cerrar guarda su cuadro en `dictando`: al reabrir vuelve ese mismo, con su texto, y no una copia.
    const dictando = new Map(); // clave → la `hojaDe` del cuadro cerrado
    const sigueDictando = (de) => !!(de && de.voz && de.voz.vivo && de.voz.vivo());
    const mismaCarta = (a, b) => a.key === b.key || !!(a.fuente === b.fuente && a.dato && b.dato && a.dato.id && a.dato.id === b.dato.id);
    // ¿Falta por escribirse algo dictado en esta carta? Lo dice, y quien pregunta no contesta: saldría a medias.
    function faltaDictado(J, c) {
      if (![J.hojaDe, ...dictando.values()].some((d) => sigueDictando(d) && mismaCarta(d.c, c))) return false;
      avisoBreve(J, "Tu dictado aún se está escribiendo. Contesta en cuanto acabe.");
      return true;
    }
    function abrirCuadro(J, v, o) {
      cerrarHoja();
      const previo = dictando.get(o.clave || v.c.key);
      if (previo) { previo.reabrir(J, v, o); return; }
      const ta = h("textarea", { class: "cj-ta", rows: "1", placeholder: o.ayuda, "aria-label": o.etiqueta });
      ta.value = o.leer() || "";
      const clave = o.clave || v.c.key;
      let veces = 0; // las que se ha abierto: un envío a medias no sigue si se cerró entretanto
      const voz = E.c.dictado ? E.c.dictado(ta, o.sesion) : null;
      if (voz) voz.caja.classList.add("en-pildora");
      const aviso = h("p", { class: "cj-ta-aviso", role: "status" });
      const chips = h("div", { class: "c-adj cj-adj" });
      const enviar = h("button", { class: "c-redondo c-enviar", type: "submit", "aria-label": o.enviar, title: o.enviar }, trazo(ENVIAR, 20));
      let ctl = null;
      const crecer = () => {
        if (!ta.isConnected) return;
        const conAdj = !!(o.adj && o.adj.length);
        if (!ta.value && !conAdj) form.classList.remove("multi");
        ta.style.height = "auto";
        if (ta.scrollHeight > (parseFloat(getComputedStyle(ta).lineHeight) || 20) * 1.6 + 12 || conAdj) form.classList.add("multi");
        ta.style.height = `${ta.scrollHeight + 2}px`;
        const vacio = !o.opcional && !ta.value.trim() && !(ctl && ctl.listos().length);
        form.classList.toggle("vacio", vacio);
      };
      const pintarAdj = () => { poner(chips, ctl.chips()); chips.hidden = !o.adj.length; if (!ctl.esperando()) aviso.textContent = ""; crecer(); };
      if (o.adj && E.c.controlAdjuntos) ctl = E.c.controlAdjuntos({ adj: o.adj, pintar: pintarAdj, soloImagenes: true });
      const mas = ctl ? h("button", { class: "c-redondo c-mas", type: "button", "aria-label": "Adjuntar imágenes a tu respuesta", title: "Adjuntar imágenes a tu respuesta", onclick: ctl.abrir }, trazo(MAS, 20)) : null;
      let enviando = false;
      const form = h("form", { class: "c-form", onsubmit: async (ev) => {
        ev.preventDefault();
        if (enviando) return;
        enviando = true; enviar.disabled = true;
        const vez = veces;
        let completo = true;
        try { if (voz && voz.activo()) completo = await voz.acabar(); } finally { enviando = false; enviar.disabled = false; }
        if (J.hoja !== hoja || vez !== veces) return; // se cerró mientras acababa el dictado
        if (completo === false || sigueDictando({ voz })) { aviso.textContent = "Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces."; return; } // no se envía a medias
        if (ctl && ctl.esperando()) { aviso.textContent = "Espera a que acabe de subirse la imagen."; return; }
        const falta = o.alEnviar(ta.value.trim(), ctl ? ctl.listos() : []);
        if (falta) { aviso.textContent = falta; ta.focus(); }
      } }, ctl ? chips : null, mas, ctl ? ctl.entrada : null, voz ? voz.caja : h("div", { class: "voz-texto" }, ta), enviar);
      ta.addEventListener("input", () => { aviso.textContent = ""; crecer(); });
      ta.addEventListener("keydown", (ev) => { // como en el chat: Enter envía en el ordenador y cambia de línea en el móvil
        if (ev.key !== "Enter" || ev.isComposing || ev.keyCode === 229 || ev.shiftKey || ev.altKey) return;
        if (window.matchMedia("(pointer: coarse)").matches && !ev.ctrlKey && !ev.metaKey) return;
        ev.preventDefault();
        if (!ev.repeat) form.requestSubmit();
      });
      ta.addEventListener("paste", (ev) => {
        const fs = [...((ev.clipboardData && ev.clipboardData.files) || [])];
        if (ctl && fs.length) { ev.preventDefault(); ctl.anadir(fs); }
      });
      const equis = h("button", { class: "cj-hoja-x", type: "button", "aria-label": "Cerrar", title: "Cerrar" }, trazo(SIMBOLOS["Ahora no"], 20));
      const marcar = (texto) => { if (v.btnComentar) v.btnComentar.classList.toggle("con", !!texto.trim() || !!(o.adj && o.adj.length)); };
      const guardar = () => { o.guardar(ta.value); marcar(ta.value); };
      // Cerrar no tira el final de un dictado: llega después, a este mismo cuadro, y se guarda.
      ta.addEventListener("sb-dictado-fin", () => {
        if (hoja.isConnected) return;
        if (!sigueDictando({ voz })) dictando.delete(clave);
        guardar();
        if (o.alCerrar) o.alCerrar();
      });
      equis.addEventListener("click", () => { cerrarHoja(); if (o.alCerrar) o.alCerrar(); if (v.btnComentar && v.btnComentar.isConnected) v.btnComentar.focus({ preventScroll: true }); });
      const hoja = h("div", { class: "cj-hoja cj-hoja-cuadro", role: "group", "aria-label": o.titulo }, h("div", { class: "cj-hoja-cab" }, h("p", { class: "cj-hoja-t" }, o.titulo), equis), form, aviso);
      const de = { voz, ctl, adj: o.adj, guardar, clave, c: v.c, reabrir: (J2, v2, o2) => {
        // en otra vista (del Feed a pantalla completa) la lista de imágenes es otra: pasa a ser la de este cuadro, que es la que se ve
        if (o.adj && o2.adj && o2.adj !== o.adj) { o.adj.push(...o2.adj.filter((a) => !o.adj.includes(a))); o2.ponerAdj(o.adj); }
        const { guardar: enOrigen } = o; // y el texto se guarda en las dos: al volver a la primera está entero
        J = J2; v = v2; o = { ...o2, adj: o.adj, guardar: (texto) => { enOrigen(texto); o2.guardar(texto); } }; de.c = v.c; dictando.delete(clave); abrir();
      } };
      const abrir = () => {
        veces++;
        v.el.append(hoja);
        J.hoja = hoja; J.hojaDe = de;
        if (ctl) pintarAdj(); else crecer();
        ta.focus({ preventScroll: true });
        if (!sigueDictando(de)) ta.setSelectionRange(ta.value.length, ta.value.length);
      };
      abrir();
    }
    // Un comentario a la conversación: el ajuste de una imagen o la respuesta a un aviso.
    function envioDeComentario(c, texto) {
      const x = E.c, it = c.dato;
      if (c.fuente === "visual") return { texto: "Ajuste enviado", commit: (s) => x.veredicto(it, "ajustar", texto, s) };
      const datos = (c.pasos || []).map((p) => ({ header: p.header, elegidas: [], otra: texto, nota: "" }));
      return { texto: "Comentario enviado", commit: (s) => x.responderChat(it, x.textoRespuestas(datos), datos, s, []) };
    }
    // El comentario de una regla, un objetivo, un aviso de una conversación o una imagen: una hoja con voz y texto.
    function abrirComentario(J, c, st, v) {
      const imagen = c.fuente === "visual";
      const deEsto = imagen && (c.medios[0] || {}).clase !== "imagen" ? "de esto" : "de esta imagen";
      const demo = c.tipo === "demostracion";
      const campo = demo ? "ajuste" : "nota"; // en una demostración `nota` es la valoración: el comentario va aparte
      const viaja = c.fuente === "aviso" || !!(uiDe(c) && uiDe(c).notaViaja); // no decide nada: se guarda y viaja con lo que contestes
      const libre = uiDe(c) && uiDe(c).libre; // lo escrito ES la respuesta (la decisión de un recordatorio)
      const valora = demo && VALORACION ? VALORACION : null;
      const guardar = (texto) => { st[campo] = texto; if (valora && valora.comentario) valora.comentario(st, texto.trim()); };
      abrirCuadro(J, v, {
        titulo: libre ? "Tu decisión" : "Tu comentario",
        ayuda: imagen ? `Qué cambiarías ${deEsto}` : "Dilo o escríbelo",
        etiqueta: "Tu comentario",
        enviar: libre ? "Decidir" : viaja ? "Guardar el comentario" : imagen ? "Enviar el ajuste" : "Enviar",
        leer: () => st[campo] || (demo && st.comentario) || "", sesion: c.sesion, guardar,
        alCerrar: () => { if (demo) v.repintarResp(); },
        alEnviar: (texto) => {
          if (!texto) return "Escribe o dicta tu comentario.";
          cerrarHoja(); // guarda lo escrito
          st[campo] = texto;
          if (viaja) { v.repintarResp(); avisoBreve(J, "Comentario guardado: viaja con tu respuesta"); return ""; }
          if (libre) { J.vista = v; libre(ctx, J, c, texto); return ""; }
          const a = envioDeComentario(c, texto);
          // si ya la había valorado, la nota va con el comentario
          decidir(J, c, a.texto, valora && st.nota ? (s) => trasGuardar(valora.guardar(ctx, c, st, s), a.commit, s) : a.commit);
          return "";
        },
      });
    }

    // --- las respuestas de un tipo ---------------------------------------------------------------------------------
    const letra = (k) => String.fromCharCode(65 + k);
    function respuestasDom(J, c, st, v, multiPaso, repintar) {
      const paso = st.paso;
      const rs = P.respuestasDe(c, paso);
      const p = (c.pasos || [])[paso];
      const out = [];
      if (c.tipo === "pregunta") {
        const sel = st.elegidas[paso] || (st.elegidas[paso] = new Set());
        const multi = !!(p && p.multi);
        if (c.pasos.length > 1) out.push(h("p", { class: "cj-paso-t" }, `Pregunta ${paso + 1} de ${c.pasos.length}`, p && p.pregunta ? ` · ${p.pregunta}` : ""));
        // «Otra…» ya no es una fila: es el micro «Comentar» de abajo. Con varias preguntas, lo comentado se ve marcado aquí.
        const opciones = rs.filter((r) => r.id !== "otra");
        opciones.forEach((r, k) => {
          const marcada = sel.has(r.i);
          const b = PZ.opcion({ letra: letra(k), label: r.label, efecto: r.efecto, rec: r.rec, marcada, clase: marcaVoz(J, c, k + 1) ? "voz-elegida" : "", attrs: { "data-resp": r.id, "data-n": String(k + 1), "aria-pressed": multiPaso ? String(marcada) : null } });
          b.addEventListener("click", () => elegir(J, c, st, v, r, b, multiPaso, repintar));
          out.push(b);
        });
        if (multiPaso && st.otra[paso]) {
          const b = PZ.opcion({ letra: letra(opciones.length), label: "Tu respuesta", efecto: `«${corto(st.otra[paso], 80)}»`, marcada: true, attrs: { "data-resp": "otra", "aria-pressed": "true" } });
          b.addEventListener("click", () => abrirOtra(J, c, st, v, multiPaso, repintar, false));
          out.push(b);
        }
        if (multiPaso) {
          const sel2 = st.elegidas[paso];
          const ultima = paso >= c.pasos.length - 1;
          const n = sel2.size;
          const cont = h("button", { class: "cj-r pri cj-seguir", type: "button" }, ultima ? (multi && n ? `Confirmar ${plural(n, "elegida", "elegidas")}` : "Confirmar") : "Siguiente");
          cont.addEventListener("click", () => seguir(J, c, st, v, repintar));
          out.push(cont);
        }
        return out;
      }
      const ui = uiDe(c);
      if (ui && ui.dom) return ui.dom(ctx, J, c, st, v, rs);
      if (c.tipo === "demostracion" && VALORACION) return VALORACION.dom(ctx, J, c, st, v, rs);
      rs.forEach((r, k) => {
        const b = h("button", { class: `cj-r${r.primaria ? " pri" : ""}${r.id !== "noimporta" && marcaVoz(J, c, k + 1) ? " voz-elegida" : ""}`, type: "button", "data-resp": r.id, "data-n": r.id === "noimporta" ? null : String(k + 1) }, r.label);
        if (r.efecto && r.id === "noimporta") b.title = r.efecto;
        b.addEventListener("click", () => responder(J, c, r, b));
        out.push(b);
      });
      if (c.tipo === "sino" && rs.some((r) => r.rec)) out.unshift(h("p", { class: "cj-rec-linea" }, PZ.estrella(), ` ${rs.find((r) => r.rec).label}`));
      return out;
    }

    // Pregunta: una carta de una sola pregunta de una sola opción contesta al tocar; si hay varias opciones a la vez o varias
    // preguntas seguidas, se marca y se confirma.
    function elegir(J, c, st, v, r, boton, multiPaso, repintar) {
      vozCancelar(J, "Vale, la has contestado tú.");
      const paso = st.paso;
      if (r.id === "otra") { abrirOtra(J, c, st, v, multiPaso, repintar); return; }
      if (faltaDictado(J, c)) return;
      const sel = st.elegidas[paso];
      if (!multiPaso) { responder(J, c, r, boton); return; }
      const p = c.pasos[paso];
      if (p.multi) { if (sel.has(r.i)) sel.delete(r.i); else sel.add(r.i); }
      else { sel.clear(); sel.add(r.i); st.otra[paso] = ""; }
      if (p.multi) st.otra[paso] = st.otra[paso] || "";
      repintar();
    }
    function seguir(J, c, st, v, repintar) {
      if (faltaDictado(J, c)) return;
      const paso = st.paso, p = c.pasos[paso];
      if (!st.elegidas[paso].size && !st.otra[paso] && !(st.adj[paso] || []).length) { avisoBreve(J, p && p.multi ? "Elige al menos una opción." : "Elige una opción."); return; }
      if (paso < c.pasos.length - 1) { st.paso++; repintar(); return; }
      const boton = v.el.querySelector(".cj-seguir");
      responder(J, c, { id: "enviar", primaria: false }, boton);
    }
    // El suelo de la carta: un solo aviso y un solo «Deshacer». Manda lo que la voz tiene retenido («Elijo B · Piper local
    // · en 10 s»), después lo que la voz ya envió («Enviada: B · Piper local», 30 s) y después el «Deshacer» de lo que contestó el usuario.
    function pintarAviso(J, extra) {
      if (!J || J.cerrada) return;
      refrescarUndo(); // el ↶ sigue lo que la voz retiene o ya envió
      const v = J.voz;
      if (v && !v.nodos) {
        v.nodos = {
          t: h("span", { class: "cj-aviso-t" }),
          x: h("small", { class: "cj-aviso-x" }),
          b: h("button", { class: "cj-deshacer", type: "button", onclick: () => vozDeshacer(v) }, "Deshacer"),
          c: h("span", { class: "cj-cuenta", "aria-hidden": "true", style: `--ms:${v.ms}ms;animation-delay:-${Math.max(0, Date.now() - v.t0)}ms` }),
        };
        v.nodos.t.append(document.createTextNode(""), v.nodos.x);
        J.aviso.replaceChildren(v.nodos.t, v.nodos.b, v.nodos.c);
      }
      if (v) {
        J.aviso.hidden = false;
        if (J.aviso.firstChild !== v.nodos.t) J.aviso.replaceChildren(v.nodos.t, v.nodos.b, v.nodos.c);
        const resta = Math.max(0, Math.ceil((v.vence - Date.now()) / 1000));
        v.nodos.t.firstChild.textContent = v.enviando ? /*tr*/`${v.texto} · enviando…` : `${v.texto} · en ${resta} s`;
        v.nodos.x.textContent = extra ? ` · ${extra}` : "";
        v.nodos.b.hidden = !!v.enviando; // ya se está enviando: no hay nada que cancelar, solo se deshace después
        return;
      }
      if (J.vozHecha) {
        J.aviso.hidden = false;
        // «Deshacer» solo si lo enviado se puede deshacer: una respuesta a una pregunta no, y por eso se retiene antes de enviarla.
        poner(J.aviso, h("span", { class: "cj-aviso-t" }, J.vozHecha.texto, extra ? h("small", { class: "cj-aviso-x" }, ` · ${extra}`) : null),
          J.vozHecha.alDeshacer ? h("button", { class: "cj-deshacer", type: "button", onclick: () => { const x = J.vozHecha; if (x && x.alDeshacer) x.alDeshacer(); } }, "Deshacer") : null);
        return;
      }
      if (J.pend && !J.pend.hecho) { mostrarAviso(J, J.pend, extra); return; }
      if (extra) { J.aviso.hidden = false; J.aviso.replaceChildren(h("span", {}, extra)); return; }
      J.aviso.hidden = true; poner(J.aviso);
    }
    function avisoBreve(J, texto, ms) {
      J.avisoEstrellas = false;
      J.aviso.hidden = false;
      // Con un «Deshacer» esperando, el aviso breve no lo pisa: se añade al lado y la cuenta atrás sigue por donde iba.
      if (hayDeshacer(J)) pintarAviso(J, texto);
      else J.aviso.replaceChildren(h("span", {}, texto));
      clearTimeout(J.tAviso);
      J.tAviso = setTimeout(() => { if (J.cerrada) return; pintarAviso(J); }, ms || 2600);
    }
    const hayDeshacer = (J) => !!(J.voz || J.vozHecha || (J.pend && !J.pend.hecho));

    // «Otra…»: una hoja dentro de la carta con el texto, el dictado y las imágenes (el mismo control que el chat).
    function abrirOtra(J, c, st, v, multiPaso, repintar) {
      const paso = st.paso;
      const informativo = !!(c.pasos && c.pasos[paso] && c.pasos[paso].informativo);
      abrirCuadro(J, v, {
        titulo: informativo ? "Tu comentario" : "Tu respuesta",
        ayuda: informativo ? "Dilo o escríbelo" : "Tu respuesta con tus palabras",
        etiqueta: `Tu respuesta: ${c.titulo}`,
        enviar: multiPaso ? "Guardar" : "Enviar",
        leer: () => st.otra[paso], clave: `${c.key}#${paso}`, sesion: c.sesion, adj: (st.adj[paso] ||= []),
        ponerAdj: (lista) => { st.adj[paso] = lista; },
        guardar: (texto) => { st.otra[paso] = texto; },
        alCerrar: () => v.repintarResp(),
        alEnviar: (texto, listos) => {
          if (!texto && !listos.length) return "Escribe tu respuesta o adjunta una imagen.";
          cerrarHoja(); // guarda lo escrito
          st.otra[paso] = texto || "(solo imagen)";
          if (st.deleg) st.deleg[paso] = false; // tu respuesta en una pregunta de un grupo quita el «Que decida el equipo»
          if (!(c.pasos[paso] && c.pasos[paso].multi)) st.elegidas[paso].clear(); // «Otra…» es una opción más si se pueden marcar varias
          if (multiPaso) { repintar(); return ""; } // «Guardar» solo guarda: se manda con «Siguiente» o «Confirmar»
          responder(J, c, { id: "otra" }, null);
          return "";
        },
      });
    }
    // `J0`: de quién es la hoja (el juego o el feed); sin él, la del juego abierto o, si no hay, la del feed.
    function cerrarHoja(J0) {
      const J = J0 || E.juego || E.feed;
      if (!J || !J.hoja) return;
      try { if (J.hojaDe && J.hojaDe.guardar) J.hojaDe.guardar(); if (J.hojaDe && J.hojaDe.clave && sigueDictando(J.hojaDe)) dictando.set(J.hojaDe.clave, J.hojaDe); if (J.hojaDe && J.hojaDe.voz && J.hojaDe.voz.activo()) J.hojaDe.voz.acabar(); } catch (_) { /* sin micro */ }
      J.hoja.remove(); J.hoja = null; J.hojaDe = null;
      // en el feed, lo que llegó mientras la hoja estaba abierta (el post no se rehizo) se pinta al cerrarla
      if (J === E.feed) setTimeout(() => pintarVista(true), 0);
    }

    // --- contestar: la carta se va, el aviso deja 8 s para deshacer y entonces se manda -----------------------------------
    function responder(J, c, r, boton) {
      const ui = uiDe(c);
      if (ui && ui.elegir && ui.elegir(ctx, J, c, r)) return; // abre su propia hoja (cambiar, decidir…)
      resolver(J, c, r, boton, "");
    }
    async function resolver(J, c, r, boton, nota) {
      if (J.ocupada || (r.id !== "posponer" && faltaDictado(J, c))) return;
      const accion = accionDe(J, c, r, nota);
      if (!accion) return;
      if (J.cerrada) return;
      const ui = uiDe(c);
      if (ui && ui.enviar) { await ui.enviar(ctx, J, c, accion); return; } // lo que no se deshace ni se retiene (un reparto)
      const valora = !!(ui && ui.valora);
      const leida = r.id === "visto" || r.id === "nomeimporta"; // apartar un aviso no es contestar una carta
      decidir(J, c, accion.texto, accion.commit, r.id === "descartar" ? "descartar" : r.id === "posponer" ? "mas-tarde" : valora ? "valoracion" : "respuesta", accion.inverso, leida);
    }
    // Un aviso de conversación que el usuario contesta sin decidir nada («Visto» o apartada): se registra y la carta sale del mazo,
    // sin mensaje a la conversación (cuesta un turno y no activa nada pendiente).
    const registrarAviso = (c, respuesta, seguir) => apiSeguro("/api/mazo/registrar", { cuerpo: { key: c.key, sesion: c.dato.session, respuesta, titulo: c.titulo }, etiqueta: "Feed", seguir });

    // Lo que cada respuesta manda al servidor: los mismos endpoints de siempre (la Bandeja, el mazo, objetivos y reglas).
    function accionDe(J, c, r, nota) {
      const x = E.c, it = c.dato, st = estadoDe(J, c);
      const post = (ruta, cuerpo, seguir) => apiSeguro(ruta, { cuerpo, etiqueta: "Respuesta", texto: cuerpo && (cuerpo.texto || cuerpo.opinion), seguir });
      const tarea = (a, seguir) => post(`/api/tareas/${encodeURIComponent(it.id)}/${a}`, { if_version: it.version }, seguir);
      const adjuntosDe = () => st.adj.flatMap((l) => (l || []).filter((a) => a.id).map((a) => a.id));
      const ui = uiDe(c);
      if (ui && ui.accion) return ui.accion(ctx, J, c, r, nota, st);
      if (c.tipo === "demostracion") {
        // «Visto» cierra con su valoración, si la hay (la misma que un resultado): primero se guarda la nota y luego se cierra la carta.
        // «No me importa» aparta sin nota, salvo que haya un comentario escrito: ese se guarda antes (`conLoEscrito`).
        const visto = r.id === "visto";
        if (visto && VALORACION && !VALORACION.opcional && !st.nota) return null;
        const valorada = (cierre) => (VALORACION ? (s) => trasGuardar(VALORACION.guardar(ctx, c, st, s), cierre, s) : cierre);
        // `opcional`: los pulgares del Feed; quien valora con estrellas las sigue viendo.
        const pulgar = VALORACION && st.nota ? (VALORACION.opcional ? (st.nota >= 4 ? " · 👍" : st.nota <= 2 ? " · 👎" : "") : ` · ${st.nota}★`) : "";
        // Con un comentario escrito y sin valorar, «Visto» lo envía. El aviso del editor no tiene conversación: hace falta el pulgar.
        const dicho = visto && VALORACION && VALORACION.opcional && !st.nota ? String(st.ajuste || "").trim() : "";
        if (dicho && c.fuente === "aviso") { avisoBreve(J, VALORACION.falta(st)); return null; }
        if (dicho) { const a = envioDeComentario(c, dicho); return { texto: a.texto, commit: valorada(a.commit) }; }
        const apartada = (commit) => (visto ? null : conLoEscrito(J, c, { texto: "Apartada", commit }));
        if (c.fuente === "visual") {
          if (visto) return { texto: `Visto${pulgar}`, commit: valorada((s) => x.veredicto(it, "esta", "", s)) };
          return apartada((s) => x.veredicto(it, "descartar", "", s));
        }
        // un aviso del editor («Decidido sin ti»): «Visto» y «No me importa» lo apartan del mazo y no vuelve hoy
        if (c.fuente === "aviso") {
          const aparta = (s) => post("/api/mazo/descartar", { key: c.key }, s);
          return visto ? { texto: `Visto${pulgar}`, commit: valorada(aparta) } : apartada(aparta);
        }
        // un aviso informativo de una conversación: «Visto» y «No me importa» se registran y no vuelven a la conversación
        if (visto) return { texto: `Visto${pulgar}`, commit: valorada((s) => registrarAviso(c, "visto", s)) };
        return apartada((s) => registrarAviso(c, "apartada", s));
      }
      // Pregunta y Sí / No
      if (c.grupo) return null; // un grupo solo se contesta tocando y con su botón (`enviarGrupo`): ni el gesto ni la voz lo contestan
      if (c.fuente === "tarea") {
        if (r.id === "noimporta") return { texto: "Decide el equipo", commit: (s) => x.tuDecides(it, s) };
        if (r.id === "otra" || r.id === "enviar") {
          const otra = st.otra[0] || "";
          const op = [...(st.elegidas[0] || [])][0];
          return { texto: "Respuesta enviada", commit: (s) => x.responderTarea(it, op === undefined ? null : op, otra, s, adjuntosDe()) };
        }
        return { texto: "Respuesta enviada", commit: (s) => x.responderTarea(it, r.i, "", s) };
      }
      return chat(c, st, [r], r.id === "noimporta" ? "Decide el equipo" : "Respuesta enviada", adjuntosDe);
    }
    // Una pregunta con botones de una conversación: lo elegido, paso a paso, en el formato de la Bandeja.
    function chat(c, st, elegidasAhora, texto, adjuntosDe) {
      const x = E.c, it = c.dato;
      const datos = c.pasos.map((p, k) => {
        const uno = c.pasos.length === 1;
        let elegidas = [], otra = "";
        if (uno && elegidasAhora[0] && elegidasAhora[0].id === "otra") otra = st.otra[0] || "";
        else if (uno && elegidasAhora[0] && elegidasAhora[0].id === "noimporta") elegidas = ["Que decida el equipo"];
        else if (uno && elegidasAhora[0] && elegidasAhora[0].id === "enviar") { elegidas = p.opciones.filter((o) => (st.elegidas[0] || new Set()).has(o.i)).map((o) => o.texto); otra = st.otra[0] || ""; }
        else if (uno && elegidasAhora[0]) { const o = p.opciones.find((q) => q.i === elegidasAhora[0].i); elegidas = o ? [o.texto] : []; }
        else { elegidas = p.opciones.filter((o) => (st.elegidas[k] || new Set()).has(o.i)).map((o) => o.texto); otra = st.otra[k] || ""; }
        return { header: p.header, elegidas, otra, nota: "" };
      });
      return { texto, commit: (s) => x.responderChat(it, x.textoRespuestas(datos), datos, s, adjuntosDe ? adjuntosDe() : []) };
    }

    // La nota y luego el cierre; al irse la página salen a la vez (la que esperase a la otra ya no saldría).
    const trasGuardar = (guardado, cierre, s) => (s ? Promise.all([guardado, cierre(s)]) : guardado.then(() => cierre(s)));

    // Apartar sin darlo por visto no tira lo escrito en la valoración: se guarda antes de quitar la carta y el aviso lo dice.
    // Si no se puede guardar así (`falta` dice por qué), la carta se queda.
    function conLoEscrito(J, c, a) {
      const st = estadoDe(J, c);
      if (c.tipo !== "demostracion" || !VALORACION || !VALORACION.escrito || !VALORACION.escrito(st)) return a;
      const falta = VALORACION.falta && VALORACION.falta(st);
      if (falta) { avisoBreve(J, falta); J.avisoEstrellas = true; return null; }
      return { ...a, texto: "Apartada · comentario guardado", commit: (s) => trasGuardar(VALORACION.guardar(ctx, c, st, s), a.commit, s) };
    }

    // «Más tarde» y «Descartar» de lo que se ve, con los mismos endpoints que el mazo de la Bandeja.
    // `J` es el juego o el feed; `cc`, la carta (en el feed no hay «la que se ve»: cada post lleva la suya).
    function descartar(J = E.juego, cc) {
      const c = cc || (J && J.cartas[J.i]);
      if (!J || J.hoja || J.ocupada || !c) return;
      vozCancelar(J, "Vale, la has contestado tú.");
      const x = E.c, it = c.dato;
      const ui = uiDe(c);
      const post = (ruta, cuerpo, s) => apiSeguro(ruta, { cuerpo, etiqueta: "Respuesta", seguir: s });
      let a;
      if (ui && ui.descartar) { a = ui.descartar(ctx, J, c, estadoDe(J, c)); if (!a) return; } // null: no se descarta o abre su hoja
      else if (c.fuente === "visual") a = { texto: "Descartada", commit: (s) => x.veredicto(it, "descartar", "", s) };
      else if (c.fuente === "tarea") a = { texto: "Descartada", commit: (s) => post(`/api/tareas/${encodeURIComponent(it.id)}/descartar`, { if_version: it.version }, s) };
      else if (c.fuente === "aviso") a = { texto: "Apartada", commit: (s) => post("/api/mazo/descartar", { key: c.key }, s), inverso: () => api("/api/mazo/restaurar", { metodo: "POST", cuerpo: { key: c.key } }) };
      else if (c.tipo === "demostracion") a = { texto: "Apartada", commit: (s) => registrarAviso(c, "apartada", s) };
      else if (c.fuente === "chat" && c.grupo && c.grupo.items.length > 1) a = { texto: `Descartadas las ${c.grupo.n}`, commit: (s) => x.responderGrupo(c.grupo.items.map((i) => i.dato), `${USUARIO} descarta sus ${c.grupo.n} preguntas: ya no aplican. No son una decisión ni una respuesta, y no hace falta que contestes: apunta que quedaron descartadas y sigue con lo demás, o termina.`, [], s) };
      else if (c.fuente === "chat") a = { texto: c.grupo ? `Descartadas las ${c.grupo.n}` : "Descartada", commit: (s) => x.devolverChat(it, it.descarte || `${USUARIO} descarta la pregunta: ya no aplica. No es una decisión.`, s) };
      else a = { texto: "Descartada", commit: (s) => post("/api/mazo/descartar", { key: c.key }, s), inverso: () => api("/api/mazo/restaurar", { metodo: "POST", cuerpo: { key: c.key } }) };
      if (!(ui && ui.descartar)) a = conLoEscrito(J, c, a);
      if (!a) return;
      decidir(J, c, a.texto, a.commit, "descartar", a.inverso);
    }
    // «Más tarde» de un recordatorio: siempre una fecha futura, de mañana al tope que marca la tarea.
    // Lo que se puede devolver ya enviado: «más tarde» de una tarea vuelve a su hora de ahora (con la versión nueva que
    // devolvió el envío); lo demás, con la ruta del Mazo. El de un recordatorio no tiene vuelta (cambia la fecha en la tarea).
    const inversoPosponer = (c) => {
      if (uiDe(c) && uiDe(c).sinInverso) return null;
      if (c.fuente === "tarea") return (p) => {
        const v = p.resultado && p.resultado.version;
        if (v === undefined || v === null) throw new Error("falta la versión de la tarea");
        return api(`/api/tareas/${encodeURIComponent(c.dato.id)}/posponer`, { metodo: "POST", cuerpo: { if_version: v, hasta: null } });
      };
      return () => Promise.all(clavesDe(c).map((key) => api("/api/mazo/restaurar", { metodo: "POST", cuerpo: { key } })));
    };
    function masTarde(J = E.juego, cc) {
      const c = cc || (J && J.cartas[J.i]);
      if (!J || J.hoja || J.ocupada || !c) return;
      vozCancelar(J, "Vale, la has contestado tú.");
      const ui = uiDe(c);
      if (ui && ui.masTarde && ui.masTarde(ctx, J, c)) return; // su propia hoja (un recordatorio pide una fecha)
      const horas = Z.horasMasTarde(Date.now());
      const lista = h("div", { class: "cj-horas" }, ...horas.map((o) => h("button", { class: "cj-r", type: "button", onclick: () => {
        cerrarHoja();
        const x = E.c, it = c.dato;
        const cuando = o.id === "manana" ? /*tr*/"mañana" : o.detalle;
        const txt = c.grupo && c.grupo.n > 1 ? `Las ${c.grupo.n} vuelven ${cuando}` : `Pospuesta hasta ${cuando}`;
        decidir(J, c, txt, (s) => (c.fuente === "tarea"
          ? x.posponerTarea(it, o.hasta, s)
          : Promise.all(clavesDe(c).map((key) => apiSeguro("/api/mazo/posponer", { cuerpo: { key, hasta: o.hasta.toISOString() }, etiqueta: "Más tarde", seguir: s })))), "mas-tarde", inversoPosponer(c));
      } }, h("b", {}, o.etiqueta), h("small", {}, o.detalle))));
      // No es cuestión de fecha sino de orden: antes van otras cosas; se lo dice al usuario el árbol de objetivos.
      if (GANCHOS.aunNo && (c.fuente === "tarea" || c.fuente === "chat") && !c.grupo && c.dato && (c.dato.puedeApartar || (c.dato.editor === "publicada" && !(c.dato.redaccion && c.dato.redaccion.fija)))) lista.append(h("button", { class: "cj-r", type: "button", "data-resp": "aun-no", onclick: () => GANCHOS.aunNo(ctx, J, c) }, h("b", {}, "Aún no toca"), h("small", {}, "Antes va otra cosa")));
      const atras = h("button", { class: "cj-r sec", type: "button", onclick: () => cerrarHoja() }, "Atrás");
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "Dejarla para más tarde" }, h("p", { class: "cj-hoja-t" }, c.grupo && c.grupo.n > 1 ? `Dejar las ${c.grupo.n} para más tarde` : etiquetaDe(c, "tituloTarde", "Dejarla para más tarde")), lista, atras);
      J.vista.el.append(hoja);
      J.hoja = hoja; J.hojaDe = null;
      (lista.querySelector("button") || atras).focus();
    }

    // Desde qué vista y cómo se resolvió cada carta. Se apunta al confirmar, no al elegir: lo
    // que se deshace en sus 8 s no llega a resolverse y va aparte como «deshacer». Sin red o con error, la respuesta no se estropea.
    const apuntarVista = (accion, p) => {
      try {
        api("/api/mazo/vista", { metodo: "POST", cuerpo: { vista: "mazo", accion, ...(p.gesto ? { gesto: p.gesto } : {}), key: p.key, tipo: p.c && p.c.tipo }, seguir: true }).catch(() => null);
      } catch (_) { /* medir no puede estropear nada */ }
    };
    // `inverso(p)`: cómo se deshace ya enviado; sin él, tras salir no se puede deshacer y el ↶ lo dice.
    function decidir(J, c, texto, commit, accion, inverso, leida) {
      const claves = clavesDe(c); // un grupo oculta todas sus preguntas a la vez (y las devuelve a la vez al deshacer)
      if (claves.some((k) => E.ocultas.has(k))) return; // la misma carta no sale dos veces
      if (accion !== "mas-tarde" && faltaDictado(J, c)) return;
      vozCancelar(J, ""); // contesta el usuario: lo que la voz tenía retenido se cancela y solo se envía lo suyo
      if (J.vozHecha) { clearTimeout(J.vozHecha.t); J.vozHecha = null; } // y su «Deshacer» pasa a ser el único a la vista
      J.ocupada = true; // y un segundo toque seguido no contesta la carta que entra
      setTimeout(() => { J.ocupada = false; }, 380);
      const p = { key: c.key, keys: claves, texto, commit, hecho: false, enviada: false, resultado: null, inverso: inverso || null, timer: null, t0: Date.now(), c, st: J.sel.get(c.key), accion: accion || "respuesta", leida: !!leida, gesto: E.gesto || "toque" };
      E.gesto = null;
      for (const k of claves) E.ocultas.add(k);
      if (J === E.feed) { J.sale.add(c.key); J.idas.add(c.key); }
      E.pend.push(p);
      E.hechas.push(p);
      if (E.hechas.length > HECHAS_MAX) E.hechas.splice(0, E.hechas.length - HECHAS_MAX);
      J.cartas = J.cartas.filter((x) => x.key !== c.key);
      J.i = Math.min(J.i, J.cartas.length - 1);
      J.pend = p;
      mostrarAviso(J, p);
      pintarCarta(true);
      E.c.repintar(); // el título y los chips de la Bandeja
      pintarVista();
      refrescarUndo();
      p.timer = setTimeout(() => confirmar(p, false), DESHACER_MS);
    }
    function mostrarAviso(J, p, extra) {
      if (J.voz || J.vozHecha) { pintarAviso(J, extra); return; } // un solo «Deshacer»: manda el de la voz
      J.aviso.hidden = false;
      const gastado = Math.max(0, Date.now() - (p.t0 || Date.now())); // la barra sigue donde va el temporizador real
      poner(J.aviso, h("span", { class: "cj-aviso-t" }, p.texto, extra ? h("small", { class: "cj-aviso-x" }, ` · ${extra}`) : null), h("button", { class: "cj-deshacer", type: "button", onclick: () => deshacer(p) }, "Deshacer"),
        h("span", { class: "cj-cuenta", "aria-hidden": "true", style: `--ms:${DESHACER_MS}ms;animation-delay:-${gastado}ms` })); // la cuenta atrás se ve
    }
    function ocultarAviso(J) { if (J) { J.pend = null; pintarAviso(J); } }
    async function confirmar(p, alIrse) {
      if (p.hecho) return;
      p.hecho = true;
      clearTimeout(p.timer);
      // Con la página cerrándose, el documento se descarga antes de que vuelva la respuesta: el apunte sale junto al envío (keepalive).
      // Si el envío falla al irse, sobra un apunte; es mucho menos frecuente que perderlo siempre.
      if (alIrse) apuntarVista(p.accion, p);
      const antes = new Set(BandejaExt.enCola ? BandejaExt.enCola() : []);
      try { p.resultado = await p.commit(alIrse); p.enviada = true; }
      catch (e) { await fallar(p, e); return; }
      // Si el PC no contestó a tiempo, la respuesta quedó guardada en el móvil (cola de reintento): la carta sigue fuera del
      // montón hasta que el PC la confirme (si volviera ahora, se contestaría dos veces); si la rechaza, entonces vuelve.
      const guardadas = BandejaExt.enCola ? BandejaExt.enCola().filter((id) => !antes.has(id)) : [];
      if (guardadas.length && BandejaExt.esperarEnvios) {
        p.enviada = false; // aún no está en el PC: sin «deshacer» hasta entonces (el ↶ dice que se está enviando)
        E.pend = E.pend.filter((x) => x !== p);
        if (E.juego && E.juego.pend === p) ocultarAviso(E.juego);
        if (E.feed && E.feed.pend === p) ocultarAviso(E.feed);
        refrescarUndo();
        pintarVista();
        BandejaExt.esperarEnvios(guardadas).then((r) => {
          if (r.ok) { p.resultado = r.resp === undefined ? null : r.resp; p.enviada = true; return cerrar(p, alIrse); }
          return fallar(p, new Error(r.error || "el PC lo rechazó"));
        }).catch((e) => console.error("mazo: respuesta en cola", e));
        return;
      }
      await cerrar(p, alIrse);
    }
    const soltarClaves = (p) => { for (const k of p.keys || [p.key]) E.ocultas.delete(k); };
    async function fallar(p, e) {
      soltarClaves(p);
      E.pend = E.pend.filter((x) => x !== p);
      E.hechas = E.hechas.filter((x) => x !== p);
      refrescarUndo();
      const msg = e && e.status === 409 ? "Esa carta ya había cambiado: la recargo." : `No se pudo enviar: ${(e && e.message) || "error"}`;
      if (E.feed && E.feed.pend === p) { E.feed.pend = null; pintarAviso(E.feed); } // en el feed la carta vuelve sola al repintar
      const J2 = E.juego;
      if (J2 && !J2.cerrada) { // el aviso del paquete queda bajo el juego: aquí se ve, y la carta vuelve
        if (J2.pend === p) J2.pend = null;
        if (!J2.cartas.some((x) => x.key === p.key)) { J2.cartas.splice(Math.max(0, Math.min(J2.i + 1, J2.cartas.length)), 0, p.c); J2.i = J2.cartas.findIndex((x) => x.key === p.key); }
        pintarCarta(true);
        avisoBreve(J2, msg);
      }
      await E.c.recargar();
      E.c.aviso(msg); // después de recargar: una recarga que sale bien borra el aviso que hubiera
      pintarVista();
    }
    async function cerrar(p, alIrse) {
      E.pend = E.pend.filter((x) => x !== p);
      if (!alIrse) apuntarVista(p.accion, p);
      // Una respuesta ya enviada: la app ha servido (`estrella.js` decide si es la vez de pedir la estrella).
      if (!alIrse && p.accion === "respuesta" && !p.leida) window.dispatchEvent(new CustomEvent("sb:respondida"));
      liberar(p);
      refrescarUndo();
      await E.c.recargar();
      soltarClaves(p);
      if (E.juego && E.juego.pend === p) ocultarAviso(E.juego);
      if (E.feed && E.feed.pend === p) ocultarAviso(E.feed);
      pintarVista();
    }
    function liberar(p) {
      const st = p.st;
      if (st && E.c.liberarPrevias) for (const l of st.adj) E.c.liberarPrevias(l || []);
    }
    function deshacer(p) {
      if (p.hecho) return;
      apuntarVista("deshacer", p);
      clearTimeout(p.timer);
      E.pend = E.pend.filter((x) => x !== p);
      E.hechas = E.hechas.filter((x) => x !== p);
      reponer(p);
    }
    // La carta vuelve al montón (ya deshecha, antes o después de salir) y se pinta donde esté el usuario: el juego o la portada.
    function reponer(p) {
      soltarClaves(p);
      const J = E.juego;
      if (J && !J.cerrada) {
        const todas = delMonton(J.scope, repartir());
        J.cartas = todas;
        J.i = Math.max(0, todas.findIndex((c) => c.key === p.key));
        ocultarAviso(J);
        pintarCarta(true);
      }
      if (E.feed && E.feed.pend === p) ocultarAviso(E.feed); // deshecho en el feed: el aviso de «enviada» se va con la carta que vuelve
      E.c.repintar();
      pintarVista(true);
      refrescarUndo();
    }
    const decir = (texto) => {
      const J = E.juego || (E.modo === "feed" && E.feed && E.feed.aviso.isConnected ? E.feed : null); // en el feed el aviso va en su propio suelo (solo si la pestaña está a la vista)
      if (J && !J.cerrada) avisoBreve(J, texto); else if (E.c.aviso) E.c.aviso(texto);
    };

    // --- ↶: deshace la última respuesta y, repetido, las anteriores ------------------------------------------------
    // Pila `E.hechas` (la más reciente al final). Si aún espera sus 50 s, no ha salido: se recoge sin más. Si ya salió, solo se deshace
    // lo que tiene vuelta atrás fuera (más tarde, apartar, aún no toca): contestar a la IA, valorar, pagar o borrar no se recoge, y el botón
    // lo dice en vez de fingirlo.
    const svgUndo = () => svg("svg", { viewBox: "0 0 24 24", width: "18", height: "18", "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round" }, svg("path", { d: "M9 14L4 9l5-5" }), svg("path", { d: "M4 9h10.5a5.5 5.5 0 0 1 0 11H11" }));
    function botonUndo() {
      const b = h("button", { class: "cj-undo", type: "button", hidden: true, "aria-label": "Deshacer la última respuesta", title: "Deshacer la última respuesta" });
      b.append(svg("svg", { class: "cj-undo-anillo", viewBox: "0 0 36 36", "aria-hidden": "true" }, svg("circle", { cx: "18", cy: "18", r: "16.5", pathLength: "100" })), svgUndo(), h("b", { class: "cj-undo-n", hidden: true }));
      b.addEventListener("click", (ev) => { ev.stopPropagation(); deshacerUltima(); });
      return b;
    }
    // La que deshace el ↶: la más reciente que aún tiene vuelta atrás. Una respuesta ya enviada sin vuelta (contestar a la IA, pagar…) no
    // tapa a las anteriores: el ↶ salta por encima de ella (y el contador solo cuenta lo que de verdad se puede deshacer).
    const deshacible = (p) => !p.hecho || !!p.inverso;
    const ultimaDeshacible = () => { for (let i = E.hechas.length - 1; i >= 0; i--) if (deshacible(E.hechas[i])) return E.hechas[i]; return null; };
    function refrescarUndo() {
      const J = E.juego && !E.juego.cerrada ? E.juego : null;
      const botones = [...E.vistas.map((V) => V.btnUndo), ...(J ? [J.btnUndo] : [])].filter(Boolean);
      const voz = !!(J && (J.voz || (J.vozHecha && J.vozHecha.alDeshacer)));
      const util = ultimaDeshacible();
      const ultima = util || E.hechas[E.hechas.length - 1] || null; // sin nada deshacible, la última (sin vuelta) da el motivo
      const quedan = E.hechas.filter(deshacible).length + (voz ? 1 : 0);
      for (const b of botones) {
        const portada = !J && E.vistas.some((V) => V.btnUndo === b);
        const enJuego = !!(J && b === J.btnUndo);
        b.hidden = !(enJuego || (portada && (ultima || voz)));
        if (b.hidden) continue;
        const n = b.querySelector(".cj-undo-n");
        n.hidden = quedan < 2; n.textContent = String(quedan);
        const sinVuelta = !voz && !util;
        b.classList.toggle("sin-vuelta", sinVuelta);
        b.setAttribute("aria-disabled", String(!ultima && !voz));
        const nombre = voz ? "lo que dice la voz" : ultima ? ultima.texto : "";
        const etiqueta = !ultima && !voz ? "Nada que deshacer" : sinVuelta ? `Ya enviada, no se puede deshacer: ${nombre}` : `Deshacer: ${nombre}`;
        b.title = etiqueta; b.setAttribute("aria-label", etiqueta);
        const anillo = b.querySelector(".cj-undo-anillo circle");
        const espera = !voz && ultima && !ultima.hecho; // la cuenta atrás de la que aún no ha salido
        anillo.style.animation = "none";
        b.classList.toggle("cuenta", !!espera);
        if (espera) {
          anillo.style.setProperty("--ms", `${DESHACER_MS}ms`);
          anillo.style.animationDelay = `-${Math.max(0, Date.now() - ultima.t0)}ms`;
          void anillo.getBoundingClientRect();
          anillo.style.animation = "";
        }
      }
    }
    async function deshacerUltima() {
      const J = E.juego && !E.juego.cerrada ? E.juego : null;
      if (J && J.voz) { vozDeshacer(J.voz); return; } // lo que la voz retiene: su «Deshacer» manda
      if (J && J.vozHecha && J.vozHecha.alDeshacer) { J.vozHecha.alDeshacer(); return; }
      const p = ultimaDeshacible() || E.hechas[E.hechas.length - 1];
      if (!p) { decir("No hay nada que deshacer."); return; }
      if (!p.hecho) { deshacer(p); return; }
      if (!p.enviada) { decir("Se está enviando: espera un momento."); return; }
      if (!p.inverso) { decir("Ya enviada: no se puede deshacer."); return; }
      if (p.deshaciendo) return;
      p.deshaciendo = true;
      try { await p.inverso(p); }
      catch (e) { p.deshaciendo = false; decir(`No se pudo deshacer: ${(e && e.message) || "error"}`); return; }
      p.deshaciendo = false;
      apuntarVista("deshacer", p);
      E.hechas = E.hechas.filter((x) => x !== p);
      soltarClaves(p);
      try { await E.c.recargar(); } catch (_) { /* la próxima recarga lo trae */ }
      reponer(p);
      decir(`Deshecho: ${p.texto}`);
    }
    // Con la página cerrándose, lo que espera su turno se manda ya.
    function irse() { for (const p of [...E.pend]) confirmar(p, true); }
    document.addEventListener("visibilitychange", () => { if (document.hidden) irse(); });
    window.addEventListener("pagehide", irse);
    window.addEventListener("sb-salir", irse); // se cierra la sesión

    // --- el medio: imagen (con zoom y arrastre), vídeo o HTML, a todo el ancho -----------------------------------------
    function medioDom(c, onCarga) {
      const lista = c.medios;
      const M = { i: 0, z: { z: 1, x: 0, y: 0 } };
      const caja = h("div", { class: "cj-medio", "data-n": String(lista.length) });
      const cuerpo = h("div", { class: "cj-medio-c" });
      const pie = h("div", { class: "cj-medio-pie" });
      const ampliar = h("button", { class: "cj-ampliar", type: "button", "aria-label": "Ver en grande" }, svgAmpliar());
      const ant = h("button", { class: "cj-m-paso ant", type: "button", "aria-label": "Medio anterior" }, "‹");
      const sig = h("button", { class: "cj-m-paso sig", type: "button", "aria-label": "Medio siguiente" }, "›");
      const cuenta = h("span", { class: "cj-m-cuenta" });
      caja.append(cuerpo, pie);
      const ruta = (m) => `/api/visuales/${m.id}`;
      function pintar() {
        const m = lista[M.i];
        M.z = { z: 1, x: 0, y: 0 };
        M.activo = false;
        let nodo;
        if (m.clase === "imagen") {
          const img = h("img", { src: ruta(m), alt: m.titulo || "", decoding: "async", draggable: "false" });
          img.addEventListener("load", () => { if (img.naturalWidth && img.naturalHeight) cuerpo.style.setProperty("--ar", `${img.naturalWidth} / ${img.naturalHeight}`); if (onCarga) onCarga(); });
          img.addEventListener("error", () => poner(cuerpo, h("span", { class: "cj-medio-err" }, "No se pudo cargar la imagen.")));
          nodo = img; M.img = img;
          cuerpo.dataset.clase = "imagen";
        } else if (m.clase === "video") {
          nodo = h("video", { src: ruta(m), controls: true, playsinline: true, preload: "metadata", "aria-label": m.titulo || "Vídeo" });
          cuerpo.dataset.clase = "video"; M.img = null;
        } else if (m.clase === "pdf" || m.clase === "url") {
          nodo = (window.SBV && window.SBV.portada(m, lista.length > 1 ? lista : undefined)) || h("span", { class: "cj-medio-err" }, "No se pudo mostrar.");
          cuerpo.dataset.clase = m.clase; M.img = null;
        } else {
          nodo = h("iframe", { src: ruta(m), sandbox: "allow-scripts", title: m.titulo || "HTML", referrerpolicy: "no-referrer", loading: "lazy" });
          cuerpo.dataset.clase = "html"; M.img = null;
        }
        poner(cuerpo, nodo);
        const sl = window.SBV && m.origen ? window.SBV.sello({ origen: m.origen }) : null;
        poner(pie, lista.length > 1 ? [ant, cuenta, sig] : null, m.clase === "imagen" ? h("span", { class: "cj-pista", title: "Pellizca para ampliar" }, svgLupa(), h("span", { class: "sr" }, "Pellizca para ampliar")) : null, sl, h("span", { class: "spacer" }), m.clase === "pdf" || m.clase === "url" ? null : ampliar);
        cuenta.textContent = `${M.i + 1}/${lista.length}`;
        ant.disabled = M.i <= 0; sig.disabled = M.i >= lista.length - 1;
        cuerpo.style.removeProperty("--ar");
        if (m.clase === "html") cuerpo.style.setProperty("--ar", "4 / 3");
      }
      ant.addEventListener("click", () => { if (M.i > 0) { M.i--; pintar(); } });
      sig.addEventListener("click", () => { if (M.i < lista.length - 1) { M.i++; pintar(); } });
      ampliar.addEventListener("click", () => { if (window.SBV) window.SBV.abrir({ ...lista[M.i], clase: lista[M.i].clase }, { lista: lista.length > 1 ? lista.map((x) => ({ ...x })) : undefined }); });
      zoomEn(cuerpo, M);
      pintar();
      return { el: caja, M };
    }
    const svgLupa = () => svg("svg", { viewBox: "0 0 24 24", width: "14", height: "14", "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": "2", "stroke-linecap": "round" }, svg("circle", { cx: "10.5", cy: "10.5", r: "5.5" }), svg("path", { d: "M15 15l4.5 4.5" }));
    const svgAmpliar = () => svg("svg", { viewBox: "0 0 24 24", width: "18", height: "18", "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round" }, svg("path", { d: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" }));

    // Zoom de pellizco, doble toque, rueda y arrastre de una imagen (la matemática es la del zoom del mazo). Con un solo dedo y
    // sin zoom no se captura nada: el gesto es de la carta (pasar a la siguiente).
    function zoomEn(cuerpo, M) {
      const dedos = new Map();
      let prev = null, ultimoToque = 0, ultimoX = 0, ultimoY = 0;
      const med = () => {
        const img = M.img;
        if (!img || !img.naturalWidth) return null;
        const vw = cuerpo.clientWidth, vh = cuerpo.clientHeight, k = Math.min(vw / img.naturalWidth, vh / img.naturalHeight);
        return { vw, vh, iw: img.naturalWidth * k, ih: img.naturalHeight * k };
      };
      const aplicar = () => {
        if (!M.img) return;
        const { z, x, y } = M.z;
        M.img.style.transform = z === 1 && !x && !y ? "" : `translate(${x}px, ${y}px) scale(${z})`;
        M.activo = z > 1.001;
        cuerpo.classList.toggle("ampliada", M.activo);
      };
      const centro = (e) => { const r = cuerpo.getBoundingClientRect(); return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2]; };
      cuerpo.addEventListener("pointerdown", (ev) => {
        if (!M.img || cuerpo.dataset.clase !== "imagen") return;
        dedos.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
        if (dedos.size === 2) { M.pellizco = true; cuerpo.setPointerCapture(ev.pointerId); }
        else if (M.activo) { try { cuerpo.setPointerCapture(ev.pointerId); } catch (_) { /* nada */ } }
        const ahora = Date.now();
        if (dedos.size === 1 && ahora - ultimoToque < 320 && Math.hypot(ev.clientX - ultimoX, ev.clientY - ultimoY) < 30) {
          const m = med();
          if (m) { const [cx, cy] = centro(ev); M.z = Z.dobleToque(M.z, cx, cy, m.vw, m.vh, m.iw, m.ih); aplicar(); }
          ultimoToque = 0; dedos.clear(); return;
        }
        ultimoToque = ahora; ultimoX = ev.clientX; ultimoY = ev.clientY;
        prev = null;
      });
      cuerpo.addEventListener("pointermove", (ev) => {
        const d = dedos.get(ev.pointerId);
        if (!d) return;
        const m = med();
        if (!m) return;
        if (dedos.size >= 2) {
          const otro = [...dedos.entries()].find(([id]) => id !== ev.pointerId)[1];
          const dist0 = Math.hypot(d.x - otro.x, d.y - otro.y);
          d.x = ev.clientX; d.y = ev.clientY;
          const dist1 = Math.hypot(d.x - otro.x, d.y - otro.y);
          if (dist0 > 4) {
            const r = cuerpo.getBoundingClientRect();
            const cx = (d.x + otro.x) / 2 - r.left - r.width / 2, cy = (d.y + otro.y) / 2 - r.top - r.height / 2;
            M.z = Z.zoomEn(M.z, dist1 / dist0, cx, cy, m.vw, m.vh, m.iw, m.ih); aplicar();
          }
          return;
        }
        if (M.activo) {
          M.z = Z.limitar({ z: M.z.z, x: M.z.x + (ev.clientX - d.x), y: M.z.y + (ev.clientY - d.y) }, m.vw, m.vh, m.iw, m.ih);
          aplicar();
        }
        d.x = ev.clientX; d.y = ev.clientY;
      });
      const suelta = (ev) => { dedos.delete(ev.pointerId); if (dedos.size < 2) M.pellizco = false; };
      cuerpo.addEventListener("pointerup", suelta); cuerpo.addEventListener("pointercancel", suelta);
      cuerpo.addEventListener("wheel", (ev) => {
        const m = med();
        if (!m || cuerpo.dataset.clase !== "imagen") return;
        ev.preventDefault();
        const [cx, cy] = centro(ev);
        M.z = Z.zoomEn(M.z, ev.deltaY < 0 ? 1.2 : 1 / 1.2, cx, cy, m.vw, m.vh, m.iw, m.ih); aplicar();
      }, { passive: false });
    }


    // --- gestos: derecha elige la recomendada, izquierda descarta ------------------------------------------------------------------
    // El dedo mueve la carta y la etiqueta de arriba dice lo que hará soltar. Pasado el umbral (o rápido): a la derecha contesta con la
    // recomendada (8 s para deshacer; lo legal, lo irreversible y el dinero solo se contestan tocando) y a la izquierda descarta. No capta
    // lo que es de otro: los botones de dentro, el texto que se escribe, el zoom de la imagen y el HTML o el vídeo.
    function gestos(J, v) {
      const el = v.el, c = v.c;
      let ini = null;
      el.style.touchAction = "pan-y";
      const suelta = () => { el.style.transform = ""; el.classList.remove("arrastrando"); v.gDer.style.opacity = "0"; v.gIzq.style.opacity = "0"; };
      el.addEventListener("pointerdown", (ev) => {
        if (ev.pointerType === "mouse" && ev.button !== 0) return;
        if (J.hoja || J.ocupada || E.voz) return;
        if (ev.target.closest("textarea, input, iframe, video, .cj-hoja, .cj-ampliar, .cj-m-paso, .pasos-pc code, a")) return; // un comando se desliza dentro de su línea
        const enMedio = ev.target.closest(".cj-medio-c");
        if (enMedio && (v.medio && (v.medio.M.activo || v.medio.M.pellizco))) return;
        ini = { x: ev.clientX, y: ev.clientY, t: performance.now(), id: ev.pointerId, vivo: false };
      });
      // con el ratón, arrastrar sobre el texto lo selecciona y el navegador cancela el gesto (pointercancel): ni selección ni arrastre nativo
      el.addEventListener("dragstart", (ev) => { if (!ev.target.closest("textarea, input")) ev.preventDefault(); });
      el.addEventListener("selectstart", (ev) => { if (ini && !ev.target.closest?.("textarea, input")) ev.preventDefault(); });
      el.addEventListener("pointermove", (ev) => {
        if (!ini || ev.pointerId !== ini.id) return;
        if (v.medio && (v.medio.M.activo || v.medio.M.pellizco)) { ini = null; suelta(); return; }
        const dx = ev.clientX - ini.x, dy = ev.clientY - ini.y;
        if (!ini.vivo) {
          if (Math.abs(dx) < 8 || Math.abs(dx) < Math.abs(dy) * 1.2) return;
          ini.vivo = true;
          try { el.setPointerCapture(ev.pointerId); } catch (_) { /* nada */ }
          el.classList.add("arrastrando");
          try { window.getSelection().removeAllRanges(); } catch (_) { /* nada */ }
        }
        el.style.transform = `translateX(${dx}px) rotate(${dx / 70}deg)`;
        const p = Math.min(1, Math.abs(dx) / UMBRAL);
        v.gDer.style.opacity = dx > 0 ? String(p) : "0";
        v.gIzq.style.opacity = dx < 0 ? String(p) : "0";
      });
      const fin = (ev) => {
        if (!ini || ev.pointerId !== ini.id) return;
        const dx = ev.clientX - ini.x, vel = Math.abs(dx) / Math.max(1, performance.now() - ini.t), vivo = ini.vivo;
        ini = null;
        if (!vivo) return;
        suelta();
        if (Math.abs(dx) > UMBRAL || (vel > 0.5 && Math.abs(dx) > 40)) {
          E.gesto = "arrastre"; // `decidir` lo recoge y lo borra; si no llega a decidir, no se queda para el siguiente toque
          try { if (dx > 0) derecha(J, v); else izquierda(J, c); } finally { E.gesto = null; }
        }
        el.dataset.swiped = "1"; // el click que sigue a un arrastre no cuenta; si no llega (en el móvil), no se queda esperándolo
        setTimeout(() => { delete el.dataset.swiped; }, 80);
      };
      el.addEventListener("pointerup", fin);
      el.addEventListener("pointercancel", (ev) => { if (ini && ev.pointerId === ini.id) { ini = null; suelta(); } });
      // un arrastre que acaba sobre un botón no lo pulsa
      el.addEventListener("click", (ev) => { if (el.dataset.swiped) { delete el.dataset.swiped; ev.stopPropagation(); ev.preventDefault(); } }, true);
    }
    function derecha(J, v) {
      if (J.hoja || J.ocupada || J.cerrada || J.vista !== v) return;
      if (!v.der.r) { avisoBreve(J, `Esta se contesta tocando: ${v.der.motivo}.`); return; }
      resolver(J, v.c, v.der.r, null, "");
    }
    function izquierda(J, c) {
      if (J.hoja || J.ocupada || J.cerrada) return;
      const ui = uiDe(c);
      if (ui && ui.izquierda) { avisoBreve(J, ui.izquierda); return; }
      descartar(J, c);
    }

    // La voz resuelve una carta: se ve decidida (sale del montón con su aviso) y después se recarga la Bandeja. `false` si esa
    // carta no es la que se ve (quien llama recarga sin efecto). La marca y la cuenta atrás de la voz acaban aquí, y la carta
    // sigue 30 s con «Enviada: B · Piper local» y su único «Deshacer» (`o.enviada` y `o.alDeshacer`, que es el de la llamada).
    // El servidor pospone la carta que le dio la voz (la primera del grupo): el resto va detrás, a la misma hora.
    async function aplazarRestoDelGrupo(clave, o) {
      E.vozResto = null;
      if (o.accion !== "mas_tarde" || !o.hasta) return;
      const c = (E.juego && E.juego.cartas.find((x) => esLa(x, clave))) || (hayDatos() ? P.agruparPreguntas(repartir()).find((x) => esLa(x, clave)) : null);
      if (!c || !c.grupo || c.grupo.keys.length < 2) return;
      const resto = c.grupo.keys.filter((k) => k !== clave);
      E.vozResto = { clave, resto };
      await Promise.all(resto.map((key) => apiSeguro("/api/mazo/posponer", { cuerpo: { key, hasta: o.hasta }, etiqueta: "Más tarde" })));
    }
    async function resueltaPorVoz(clave, o) {
      await aplazarRestoDelGrupo(clave, o || {});
      const J = E.juego;
      const c = J && !J.cerrada ? J.cartas[J.i] : null;
      if (!c || E.ocultas.has(c.key) || !esLa(c, clave)) return false;
      vozLimpiar(J);
      E.ocultas.add(c.key);
      E.voz = c.key; // mientras dura, la carta no se desliza ni se contesta: se iría otra
      J.cartas = J.cartas.filter((x) => x.key !== c.key);
      J.i = Math.max(0, Math.min(J.i, J.cartas.length - 1));
      if (o && o.enviada) {
        clearTimeout(J.vozHecha && J.vozHecha.t);
        // «Enviada: B · ejemplo.com · Elegir el dominio»: aparece sobre la carta siguiente, así que dice de cuál era (el aviso corta con «…»).
        const titulo = String(c.titulo || "").trim();
        const x = { texto: titulo && /^Enviada/.test(o.enviada) ? `${o.enviada} · ${titulo}` : o.enviada, alDeshacer: o.alDeshacer || null, t: 0 };
        x.t = setTimeout(() => { if (J.vozHecha === x) { J.vozHecha = null; pintarAviso(J); } }, VENTANA_ENVIADA_MS);
        J.vozHecha = x;
      }
      avisoBreve(J, (o && o.texto) || "Respondida");
      pintarCarta(true);
      E.voz = null; // la recarga de `despues` tiene que poder pintar; la carta sigue fuera porque está en `ocultas`
      try { if (o && o.despues) await o.despues(); } finally { E.ocultas.delete(c.key); pintarVista(); }
      return true;
    }

    // --- La voz sobre el Mazo de cartas --------------------------------------------------------------------------------
    // La voz no mueve ninguna otra pantalla: abre la carta (`abrirCarta`), marca la opción, la retiene con su «Deshacer» y manda lo
    // que se ve. Un solo temporizador: el de la carta; la llamada solo le dice qué hacer al vencer o al deshacer.
    const VENTANA_ENVIADA_MS = 30000;
    const juegoVivo = () => { const J = E.juego; return J && !J.cerrada ? J : null; };
    const cartaAbierta = () => { const J = juegoVivo(); return J && J.cartas[J.i] ? J.cartas[J.i] : null; };
    const esLa = (c, clave) => !!c && (c.key === clave || c.id === clave || (c.dato && c.dato.id) === clave || !!(c.grupo && c.grupo.keys.includes(clave)));
    // El servidor no sabe de grupos: a la voz se le da la clave de la primera carta (con `g:…` actuaría sobre otra).
    const claveVoz = (c) => (c.grupo ? c.grupo.keys[0] : c.key);
    const vozDe = (J, clave) => !!(J && J.voz && (J.voz.key === clave || J.voz.claves.includes(clave)));
    const marcaVoz = (J, c, n) => !!(J && J.voz && J.voz.key === c.key && J.voz.n === n);
    // La opción marcada se repinta con la carta (también al llegar datos nuevos): `respuestasDom` lee `J.voz`.
    function pintarMarcaVoz() {
      const J = juegoVivo();
      const c = J && J.cartas[J.i];
      if (!c || !J.vista) return;
      if (J.vista.repintarResp) J.vista.repintarResp();
      const d = J.vista.el.querySelector(".cj-decide");
      if (d) d.classList.toggle("voz-elegida", !!(J.voz && J.voz.key === c.key && J.voz.accion === "decide_equipo"));
    }
    function vozLimpiar(J) {
      const v = J && J.voz;
      if (!v) return null;
      clearTimeout(v.t); clearInterval(v.iv);
      J.voz = null;
      if (!J.cerrada) { pintarMarcaVoz(); pintarAviso(J); }
      return v;
    }
    // El usuario toca algo: manda su mano. Lo retenido por la voz se cancela (nada se envía de lo suyo) y se le avisa en una línea.
    function vozCancelar(J, aviso) {
      const v = J && J.voz;
      if (!v || v.enviando) return;
      vozLimpiar(J);
      if (aviso && !J.cerrada) avisoBreve(J, aviso);
      try { if (v.alCancelar) v.alCancelar(); } catch (_) { /* la llamada se entera solo si puede */ }
    }
    function vozDeshacer(v) { try { if (v.alDeshacer) v.alDeshacer(); } catch (_) { /* nada */ } }
    // Venció la cuenta: se envía lo retenido (lo hace la llamada, con su petición) y mientras la marca se queda y el aviso lo dice.
    function vozEnviando(v) {
      const J = E.juego;
      clearTimeout(v.t); clearInterval(v.iv);
      if (!J || J.voz !== v || v.enviando) return false;
      v.enviando = true;
      if (v.nodos) v.nodos.c.remove();
      pintarAviso(J);
      return true;
    }
    function vozVence(v) {
      const J = E.juego;
      if (!vozEnviando(v)) return;
      Promise.resolve().then(() => v.alVencer && v.alVencer()).catch(() => null).then(() => {
        const K = E.juego;
        if (K && K.voz === v) vozLimpiar(K); // no se llegó a enviar: la carta sigue y la marca se va
      });
    }
    // Una elección de la voz en la carta abierta: marca la opción y abre la cuenta atrás de la carta. `false` si esa carta no es la que
    // se ve (la llamada retiene entonces por su cuenta, en la pastilla).
    function retener(clave, o) {
      const J = juegoVivo(), c = cartaAbierta();
      if (!J || !c || !esLa(c, clave) || E.ocultas.has(c.key) || !o) return false;
      vozLimpiar(J);
      const ms = Math.max(0, Number(o.ms) || 0) || DESHACER_MS;
      const v = { key: c.key, claves: clavesDe(c), n: Number.isInteger(o.opcion) ? o.opcion : null, accion: String(o.accion || ""), texto: String(o.texto || ""), ms, t0: Date.now(), vence: Date.now() + ms,
        alVencer: o.alVencer, alDeshacer: o.alDeshacer, alCancelar: o.alCancelar, alSoltarse: o.alSoltarse, t: 0, iv: 0, enviando: false, nodos: null };
      J.voz = v;
      pintarMarcaVoz();
      pintarAviso(J);
      v.iv = setInterval(() => { if (J.voz === v && !v.enviando) pintarAviso(J); }, 1000);
      v.t = setTimeout(() => vozVence(v), ms);
      return true;
    }
    // Se cierra el juego con algo retenido: la carta ya no puede enseñarlo; la llamada sigue con el tiempo que quedaba.
    function vozAlCerrar(J) {
      const v = J && J.voz;
      if (!v) return;
      clearTimeout(v.t); clearInterval(v.iv);
      J.voz = null;
      if (v.enviando) return;
      try { if (v.alSoltarse) v.alSoltarse(Math.max(0, v.vence - Date.now())); } catch (_) { /* nada */ }
    }
    // «Deshecho»: la marca se va y la misma carta sigue ahí, sin avanzar (2 s de aviso).
    function deshechoPorVoz(texto, clave) {
      const x = E.vozResto;
      if (x && x.clave === clave) {
        E.vozResto = null;
        Promise.all(x.resto.map((key) => apiSeguro("/api/mazo/restaurar", { cuerpo: { key }, etiqueta: "Deshacer" }))).then(() => E.c.recargar()).catch(() => null);
      }
      const J = juegoVivo();
      if (!J) return false;
      clearTimeout(J.vozHecha && J.vozHecha.t);
      J.vozHecha = null;
      vozLimpiar(J);
      avisoBreve(J, texto || "Deshecho");
      return true;
    }
    // Una línea quieta para lo que la voz no resuelve («La decides tú en pantalla»); `false` si no hay carta delante.
    function avisoVoz(texto, largo) {
      const J = juegoVivo();
      if (!J || !texto) return false;
      avisoBreve(J, texto, largo ? 7000 : 0);
      return true;
    }
    // Las claves en el orden que está pintado (montón a montón): el servidor no reordena, así que «la 3» y «siguiente» son las de la pantalla.
    function ordenPintado() {
      if (!hayDatos()) return [];
      const g = P.agrupar(repartir(), (sc) => E.c.nombreScope(sc));
      const out = [...g.proyectos, ...(g.paraTodos ? [g.paraTodos] : [])].map((m) => ({ scope: m.scope, nombre: m.scope === "*" ? "Para todos" : String(m.nombre), claves: m.cartas.map(claveVoz) }));
      const J = juegoVivo();
      if (J && J.scope === "top") out.unshift({ scope: "top", nombre: "Top 5", claves: J.cartas.map(claveVoz) });
      return out;
    }
    function estadoVoz() {
      const J = juegoVivo(), c = J && J.cartas[J.i] ? J.cartas[J.i] : null, v = J && J.voz;
      return { ocultas: [...E.ocultas], pendientes: E.pend.length, abierto: !!J, actual: c ? claveVoz(c) : null, actualTitulo: c ? String(c.titulo || "") : "",
        actualSesion: c ? String(c.sesion || (c.dato && c.dato.session) || "") : "", actualTarea: c ? String(c.tarea || "") : "", // de qué conversación o tarea es la carta que se ve
        monton: J ? J.scope : null, n: c ? J.i + 1 : null, de: J ? J.cartas.length : null, puesto: J && c ? J.pos.textContent : "",
        retenida: v ? { opcion: v.n, accion: v.accion, vence: v.vence, enviando: v.enviando } : null, enviada: !!(J && J.vozHecha) };
    }
    // La carta que se ve, resumida y de solo lectura: la llamada a pantalla completa la enseña. Las opciones llevan la letra de la carta.
    function tarjetaActiva() {
      const J = E.juego;
      const c = J && !J.cerrada ? J.cartas[J.i] : null;
      if (!c || c.grupo || E.ocultas.has(c.key) || !CON_OTRA.has(c.tipo)) return null; // un grupo no se contesta por voz
      const rs = P.respuestasDe(c, 0).filter((r) => r.id !== "otra" && r.id !== "noimporta");
      const p = (c.pasos || [])[0] || {};
      return { key: c.key, proyecto: c.scope === "*" ? "Para todos" : E.c.nombreScope(c.scope), titulo: String(c.titulo || "").trim(), opciones: rs.map((r) => r.label).filter(Boolean).slice(0, 6),
        otra: rs.length ? (p.informativo ? "Comentar…" : "Otra…") : "", tuDecides: !!rs.length && c.tipo !== "accion", puesto: J.pos.textContent,
        // la que la carta marca «Recomendada» (índice entre las opciones, 0 = la A) para que el panel de la llamada la marque igual
        recomendada: rs.findIndex((r) => r.rec && r.label) };
    }

    // Lo que las extensiones usan de aquí: el estado, los ayudantes de pantalla y los pasos de contestar. Se arma antes del primer pintado
    // (la sección y la pestaña se registran justo debajo): así los tipos y la valoración de una extensión ya valen al dibujar las primeras cartas.
    const ctx = {
      h, poner, api, apiSeguro, E, P, Z, plural, corto, estadoDe, decidir, resolver, responder, avisoBreve, faltaDictado, abrirCuadro, cerrarHoja, mostrarAviso, apuntarVista, pintarVista, registrarAviso,
      vivas: (lista) => (lista || []).filter((x) => !E.ocultas.has(x.key)).length,
      enEmpresa: (lista, id) => (lista || []).filter((x) => !E.ocultas.has(x.key) && Z.deEmpresa(x, id)).length,
      empresasDe: (lista) => [...new Set((lista || []).flatMap((x) => [x.scope, ...(x.scopes || [])]).filter((s) => s && s !== "*"))],
      irAlMazo: () => { if (BandejaExt.irA) BandejaExt.irA("cartas"); },
    };
    // `window.SBCARTAS_EXT`: las extensiones se apuntan con `window.SBCARTAS_EXT.push((api) => …)`, antes o después de que arranque el Mazo.
    //   api.tipo(def)       un tipo de carta: `def` es de `P.registrarTipo` y su `def.ui` el aspecto y las respuestas (ver DESIGN.md)
    //   api.usuario(nombre) cómo se llama a quien usa la bandeja en lo que se escribe a la conversación (por defecto, «El usuario»)
    //   api.valoracion(v)   cómo se valora lo que se da por visto: `{ dom, guardar, comentario?, max?, opcional?, escrito?, falta? }`
    //   api.gancho(n, fn)   `malPlanteada`, `aunNo`, `verYa`, `noPreguntar`
    //   api.tipoMazo        fuente → tipo que se puede silenciar; api.P, api.Z y api.ctx, lo que pueden usar
    const API_EXT = {
      P, Z, ctx, tipoMazo: TIPO_MAZO,
      tipo(def) { P.registrarTipo(def); if (def.ui) UI[def.id] = def.ui; if (hayDatos()) pintarVista(true); },
      valoracion(v) { VALORACION = v; },
      usuario(nombre) { USUARIO = String(nombre); },
      accionDe: (J, c, r) => accionDe(J, c, r, ""),
      gancho(nombre, fn) { GANCHOS[nombre] = fn; if (hayDatos()) pintarVista(true); },
    };
    const cola = Array.isArray(window.SBCARTAS_EXT) ? window.SBCARTAS_EXT.slice() : [];
    window.SBCARTAS_EXT = { push: (fn) => { try { fn(API_EXT); } catch (e) { console.error("cartas: una extensión falló", e); } } };
    for (const fn of cola) window.SBCARTAS_EXT.push(fn);

    // ================================================================================================================
    BandejaExt.seccion("bandeja", {
      id: "cartas", orden: 10,
      montar(caja) { montarVista(caja, false); },
      pintar(ctx) { E.c = ctx; pintarVista(); },
    });
    // La pestaña «Mazo» del menú: los mismos montones, a pantalla completa y sin pasar por la Bandeja. Los datos son
    // los de la Bandeja (`ctxBandeja`) y llegan en cada recarga (`alBandeja`), esté o no la Bandeja a la vista.
    let propia = null;
    nube.impl = {
      montada: () => !!propia && propia.raiz.isConnected,
      montar(donde) {
        if (!E.c && BandejaExt.ctxBandeja) E.c = BandejaExt.ctxBandeja();
        if (!propia) propia = montarVista(null, true);
        if (donde) donde.replaceWith(propia.raiz); // sin hueco, ya está en la página: solo se pone al día
        pintarVista(true);
      },
      alBandeja(ctx) { E.c = ctx; pintarVista(); },
      // El número de cartas que esperan, como el de la Bandeja (lo decidido y en su «Deshacer» ya no cuenta).
      insignia() { const n = total(); return n > 0 ? { n, titulo: `${plural(n, "carta", "cartas")} en el Feed` } : null; },
    };
    // Tras recargar con una carta abierta, la entrada del historial conserva `sbCarta`: sin quitarla, el «atrás» no cerraría la siguiente.
    try { if (history.state && history.state.sbCarta) { const { sbCarta, ...resto } = history.state; history.replaceState(resto, ""); } } catch (_) { /* sin historial */ }
    // La Bandeja pudo cargar antes de que llegara esta lógica (scripts en paralelo y datos ya precargados): su `alBandeja` se
    // perdió, así que se toma el contexto vivo para que la insignia cuente desde el primer pintado.
    if (!E.c && BandejaExt.ctxBandeja) E.c = BandejaExt.ctxBandeja();
    BandejaExt.repintar(); // la pestaña ya puede contar y, si se entró por ella, montarse
    // La voz (o un aviso) abre una carta del Mazo (sin tocar el montón de nadie más): si ya hay una abierta del mismo
    // montón, salta a ella; si es de otro, cierra la abierta y abre la suya. `false` si la carta ya no está.
    const abrirCarta = (key) => {
      if (!hayDatos()) return false;
      const todas = repartir();
      const c = todas.find((x) => esLa(x, key) || x.tarea === key);
      if (!c) return false;
      const J = E.juego;
      if (J && !J.hoja) {
        const i = J.cartas.findIndex((x) => x.key === c.key);
        if (i >= 0) { J.i = i; pintarCarta(true); return true; }
      }
      if (J) cerrarJuego(true);
      abrirJuego(c.scope, delMonton(c.scope, todas).findIndex((x) => x.key === c.key), null);
      return true;
    };
    // Lo que la voz de la llamada usa del Mazo de cartas (nada de otra pantalla): abrir y recorrer cartas, la que se ve, el orden
    // pintado, marcar y retener una opción con su «Deshacer», resolverla y deshacerla.
    window.SBCARTAS = {
      ocultas: () => E.ocultas, estado: estadoVoz, cerrar: () => cerrarJuego(false), abrir: abrirCarta,
      orden: ordenPintado, tarjetaActiva, retener, soltar: (clave) => { const J = juegoVivo(); if (!vozDe(J, clave) || !J.voz.enviando) return false; vozLimpiar(J); return true; }, enviando: (clave) => { const J = juegoVivo(); return !!(vozDe(J, clave) && vozEnviando(J.voz)); }, resuelta: (clave, o) => resueltaPorVoz(clave, o || {}), deshecho: deshechoPorVoz, aviso: avisoVoz,
      // Lo retenido, cancelado antes de tiempo (el botón «Deshacer» de la carta hace lo mismo).
      deshacer: () => { const J = juegoVivo(); if (!J || !J.voz) return false; const v = J.voz; vozLimpiar(J); try { if (v.alCancelar) v.alCancelar(); } catch (_) { /* nada */ } return true; },
    };
  }

  // La pestaña se registra ya, antes de que lleguen las dos lógicas de abajo: la web decide al arrancar qué vista abre (la que se
  // recuerda en esta pestaña del navegador) con las que están registradas, y una que llega después se perdería en cada recarga.
  const nube = { impl: null, rota: false };
  BandejaExt.vista("cartas", {
    rota: () => nube.rota, // sin su lógica no cuenta como Feed: la web devuelve «Bandeja» para poder contestar
    montar(donde) {
      if (!donde && !this.montada()) return;
      if (nube.impl) nube.impl.montar(donde);
      else donde.replaceChildren(BandejaExt.h("div", { class: "loading" }, "Cargando el Feed…")); // al llegar la lógica, la web se repinta y vuelve a montar la vista
    },
    montada() { return !!nube.impl && nube.impl.montada(); }, // un repintado del tablero no la mueve: ni scroll perdido ni HTML recargado
    alBandeja(ctx) { if (nube.impl) nube.impl.alBandeja(ctx); },
    insignia() { return nube.impl ? nube.impl.insignia() : null; },
  });

  // Las dos lógicas sin DOM antes que nada (los scripts de extensión se cargan en paralelo y sin orden): si aún no están, se piden.
  const aqui = (document.currentScript && document.currentScript.src) || "";
  function pedir(nombre, ya, alCargar, alError = () => alFallar()) {
    if (ya()) { alCargar(); return; }
    const el = document.createElement("script");
    el.src = aqui ? aqui.replace(/cartas\.js(\?.*)?$/, (_m, q) => nombre + (q || "")) : `/ext/mazo/${nombre}`;
    el.addEventListener("load", alCargar);
    el.addEventListener("error", () => { console.error("cartas: no se pudo cargar", nombre); alError(); });
    document.head.append(el);
  }
  // El Mazo registra sus contadores en `arrancar`, tras pedir sus dos lógicas; la Bandeja espera a esa promesa antes de
  // marcarse lista (si no, su título subía después de la señal de «lista»). Si una lógica no llega, se resuelve igual (sin Mazo).
  let alFallar = () => {};
  const arrancado = new Promise((ok) => {
    alFallar = ok;
    pedir("mazo-puro.js", () => !!window.SBM_PURO, () => pedir("cartas-puro.js", () => !!window.SBC_PURO, () => { try { arrancar(); } finally { ok(); } }));
  });
  arrancado.then(() => { if (!nube.impl) { nube.rota = true; BandejaExt.repintar(); } });
  // Recordatorios, «Mal planteada» y los pulgares: solo si las pone el Feed (no si otra extensión trae las suyas, `piezas.py`). Van
  // aparte: si no llegan, el Feed sigue sin ellas.
  const valorando = arrancado.then(() => BandejaExt.api("/api/mazo/piezas")).then((p) => {
    if (!p || !p.activas) return null;
    pedir("recordatorios.js", () => false, () => {}, () => {});
    pedir("resultados.js", () => false, () => {}, () => {});
    pedir("regla.js", () => false, () => {}, () => {});
    pedir("editor.js", () => false, () => {}, () => {});
    pedir("vencer.js", () => false, () => {}, () => {});
    pedir("reparto-semanal.js", () => false, () => {}, () => {});
    pedir("rumbo-carta.js", () => false, () => {}, () => {});
    pedir("oportunidades-carta.js", () => false, () => {}, () => {});
    return new Promise((ok) => pedir("valorar.js", () => !!window.SBVAL, () => window.SBVAL.listo.then(ok), ok));
  }).catch((e) => console.error("cartas: no se cargaron las piezas del Feed", e));
  if (BandejaExt.esperar) BandejaExt.esperar(Promise.all([arrancado, valorando]));
})();
