"use strict";
// La bienvenida: agentes → «Buscar mis proyectos» → elegir → aviso y «Analizar» → Antes / Ahora → aceptar → Feed,
// donde quedan dos posts (la marca y el primer paso). El motor es `/api/bienvenida` (bienvenida.py). Todo lo que viene
// del proyecto o del modelo se pinta con textContent.
(function () {
  const { api, h, poner } = window.SBN;
  const CLAVE = "sb.bienvenida";
  const PLUGIN = "p-lanza-tu-marca";
  const HUECO_MS = 400; // cada pieza se ve al menos este rato antes de la siguiente
  const CONSULTA_MS = 1000;
  const POR_PAGINA = 5;

  const leer = () => { try { const x = JSON.parse(localStorage.getItem(CLAVE)); return x && typeof x === "object" ? x : null; } catch (_) { return null; } };
  const guardar = (x) => { try { localStorage.setItem(CLAVE, JSON.stringify(x)); } catch (_) { /* sin almacenamiento: la recarga empieza de cero */ } };

  // `?bienvenida` en la dirección la vuelve a abrir, como `?guia`.
  let pedida = !location.hash && /[?&]bienvenida\b/.test(location.search) && !/[?&]abrir=/.test(location.search);
  let V = null; // lo abierto: null si no está en pantalla

  const nuevoEstado = (ctx) => ({
    ctx, pantalla: "inicio", agentes: null, lista: null, filtro: "", pagina: 0, incompleto: false, error: "", ocupado: false, elegido: null,
    analisis: null, atascada: false, marcas: new Map(), cambiando: null, texto: "", reloj: 0, ritmo: 0, vistas: new Set(),
    animadas: new Set(), abiertos: new Set(), plegado: true, sinRed: false, firma: "",
  });

  // --- entrar y salir --------------------------------------------------------------------------

  // `ctx`: {nueva, enlace, scopes, puedeAnadir, proyectos() (los de ahora, sin copia), salir(como)}. Sale sola solo en una instalación sin proyectos ni
  // conversaciones; con una bienvenida a medias, la retoma.
  function entrar(ctx) {
    if (V) return;
    const g = leer();
    const conEnlace = pedida;
    if (pedida) {
      pedida = false;
      history.replaceState(history.state, "", location.pathname + location.hash); // recargar ya no la abre
    }
    // La lista de proyectos con la que se arranca puede ser una copia de antes de añadirlo: el análisis manda.
    const scope = (g && !g.fin && g.scope) || null;
    // Recargó mientras se añadía el proyecto: vuelve al aviso con la carpeta elegida.
    const aMedias = !scope && !!g && g.paso === /*id*/"anadiendo" && !!g.ruta;
    if (!conEnlace && !scope && !aMedias && !(ctx.enlace && ctx.nueva && !(g && g.fin))) {
      if (g && g.fin === "hecha") prepararFeed(g.scope);
      return;
    }
    V = nuevoEstado(ctx);
    V.atascada = !!(scope && g.atascada);
    pintarMarco();
    if (scope && !conEnlace) {
      V.elegido = { ruta: g.ruta, nombre: g.nombre, corta: g.corta, ultimo: g.ultimo, scope };
      retomar(scope);
    } else if (aMedias && !conEnlace) {
      V.elegido = { ruta: g.ruta, nombre: g.nombre, corta: g.corta, ultimo: g.ultimo };
      ir("aviso");
    } else {
      guardar({ paso: "inicio" });
      ir("inicio");
    }
    mirarAgentes(scope);
  }

  function cerrar() {
    if (!V) return;
    clearTimeout(V.reloj);
    clearTimeout(V.ritmo);
    V.nodo.remove();
    V = null;
    const root = document.getElementById("root");
    if (root) root.inert = false;
  }

  async function terminar(como) {
    const { ctx, elegido } = V;
    const scope = elegido && elegido.scope;
    guardar({ fin: como, scope });
    cerrar();
    await ctx.salir(como);
    if (como === "hecha") prepararFeed(scope);
  }

  // `deNuevo`: «Comprobar otra vez» no se conforma con lo que se miró hace un momento.
  async function mirarAgentes(scope, deNuevo) {
    const mia = V;
    if (deNuevo) { V.agentes = null; pintar(); }
    try {
      const r = await api("/api/bienvenida" + (deNuevo ? "?comprobar=1" : scope ? `?scope=${encodeURIComponent(scope)}` : ""));
      if (V !== mia) return;
      V.agentes = r.agentes;
    } catch (_) {
      if (V !== mia) return;
      V.agentes = [];
    }
    pintar();
  }

  async function retomar(scope) {
    const mia = V;
    ir("obra");
    try {
      const r = await api(`/api/bienvenida?scope=${encodeURIComponent(scope)}`);
      if (V !== mia) return;
      V.agentes = r.agentes;
      if (!r.analisis) { // recargó antes de que arrancara
        // La lista pintada puede ser una copia de antes de añadirlo: se pregunta al PC.
        const hay = (await V.ctx.proyectos()).some((s) => s.id === scope);
        if (V !== mia) return;
        if (hay) ir("aviso");
        else { guardar({ paso: "inicio" }); V.elegido = null; ir("inicio"); }
        return;
      }
      V.analisis = r.analisis;
      // Lo que ya había al recargar sale de golpe: solo emerge lo nuevo.
      for (const k of piezasListas()) { V.vistas.add(k); V.animadas.add(k); }
      pintar();
      seguir();
    } catch (_) {
      if (V !== mia) return;
      V.sinRed = true;
      pintar();
      V.reloj = setTimeout(() => { if (V === mia) retomar(scope); }, CONSULTA_MS * 2);
    }
  }

  // --- el análisis -----------------------------------------------------------------------------

  const claude = () => (V.agentes || []).find((a) => a.id === "claude");
  const sinClaude = () => { const c = claude(); return !!c && (!c.instalado || c.sesion === false); };

  const piezas = (tipo) => ((V.analisis && V.analisis.piezas) || []).filter((p) => p.tipo === tipo);
  const paso = (id) => ((V.analisis && V.analisis.pasos) || []).find((p) => p.id === id);

  // Lo que ya ha llegado, en el orden en que se enseña.
  function piezasListas() {
    const out = [];
    const listo = (id) => { const p = paso(id); return !!p && p.estado === "listo"; };
    if (piezas("marca").length) out.push("marca");
    if (listo("que_es")) out.push("que_es");
    if (listo("falta")) out.push("falta");
    for (const o of piezas(/*id*/"objetivo")) out.push(o.id);
    return out;
  }
  const porEnsenar = () => piezasListas().filter((k) => !V.vistas.has(k));
  // El salto: el análisis acabó bien y ya se ha enseñado todo.
  const acabado = () => !!V.analisis && V.analisis.estado === "listo" && !porEnsenar().length;

  function ensenar() {
    if (!V || V.ritmo) return;
    const siguiente = porEnsenar()[0];
    if (!siguiente) return;
    V.vistas.add(siguiente);
    const mia = V;
    V.ritmo = setTimeout(() => { if (V !== mia) return; V.ritmo = 0; ensenar(); pintar(); }, HUECO_MS);
  }

  function seguir() {
    clearTimeout(V.reloj);
    ensenar();
    if (!V.analisis || V.analisis.estado !== "en_curso") return;
    const mia = V;
    V.reloj = setTimeout(async () => {
      try {
        const r = await api(`/api/bienvenida?scope=${encodeURIComponent(mia.elegido.scope)}`);
        if (V !== mia) return;
        if (r.analisis) V.analisis = r.analisis;
        V.sinRed = false;
      } catch (_) {
        if (V !== mia) return;
        V.sinRed = true;
      }
      seguir();
      pintar();
    }, CONSULTA_MS);
  }

  const frase = (e) => (e && e.status === 0 ? "Sin conexión con tu ordenador. Comprueba que Scroll Builder sigue encendido y vuelve a intentarlo." : (e && e.message) || "Algo ha fallado. Vuelve a probar.");

  function recordar() {
    const e = V.elegido;
    guardar({ paso: "analisis", scope: e.scope, ruta: e.ruta, nombre: e.nombre, corta: e.corta, ultimo: e.ultimo });
  }

  async function analizar() {
    if (V.ocupado) return;
    const mia = V, e = V.elegido;
    V.ocupado = true;
    V.error = "";
    pintar();
    try {
      let ya = false; // lo añadió otra pestaña, o esta antes de recargar: se sigue con lo que haya
      if (!e.scope) {
        guardar({ paso: /*id*/"anadiendo", ruta: e.ruta, nombre: e.nombre, corta: e.corta, ultimo: e.ultimo });
        try {
          const r = await api("/api/proyectos", { metodo: "POST", cuerpo: { ruta: e.ruta } });
          if (V !== mia) return;
          e.scope = r.id;
          e.nombre = r.name;
        } catch (err) {
          if (V !== mia) return;
          ya = !!(err.body && err.body.scope);
          if (!ya) {
            if (err.status) guardar({ paso: "inicio" }); // el PC dijo que no: no hay nada a medias
            throw err;
          }
          e.scope = err.body.scope;
        }
      }
      recordar();
      let a = ya ? (await api(`/api/bienvenida?scope=${encodeURIComponent(e.scope)}`)).analisis : null;
      if (!a || a.estado === "fallo") a = await api("/api/bienvenida/analizar", { metodo: "POST", cuerpo: { scope: e.scope } });
      if (V !== mia) return;
      Object.assign(V, { analisis: a, ocupado: false, vistas: new Set(), animadas: new Set(), marcas: new Map() });
      ir("obra");
      seguir();
    } catch (err) {
      if (V !== mia) return;
      V.ocupado = false;
      V.error = frase(err);
      if (V.pantalla === "aviso") pintar(); else ir("aviso");
    }
  }

  async function buscar() {
    const mia = V;
    Object.assign(V, { lista: null, filtro: "", pagina: 0, error: "" });
    ir(/*id*/"proyectos");
    try {
      const r = await api("/api/bienvenida/proyectos", { metodo: "POST", cuerpo: {} });
      if (V !== mia) return;
      V.lista = r.proyectos;
      V.incompleto = r.incompleto;
    } catch (e) {
      if (V !== mia) return;
      V.lista = [];
      V.error = frase(e);
    }
    pintar();
  }

  function elegir(p) {
    V.elegido = { ...p };
    V.error = "";
    ir("aviso");
  }

  function otraCarpeta(ruta) {
    const limpia = ruta.trim().replace(/\/+$/, "");
    if (!limpia) return;
    const ya = (V.lista || []).find((p) => p.ruta === limpia || p.corta === limpia);
    elegir(ya || { ruta: limpia, corta: limpia, nombre: limpia.split("/").pop() || limpia });
  }

  // --- aceptar los objetivos -------------------------------------------------------------------

  const propuestos = () => piezas(/*id*/"objetivo").filter((o) => o.estado === "propuesta");
  const marcado = (o) => V.marcas.get(o.id) !== false;

  async function decidir(id, accion, titulo) {
    return api(`/api/bienvenida/piezas/${encodeURIComponent(id)}`, { metodo: "POST", cuerpo: titulo ? { accion, titulo } : { accion } });
  }

  async function aceptar() {
    if (V.ocupado) return;
    const mia = V;
    V.ocupado = true;
    V.error = "";
    V.cambiando = null;
    const lista = propuestos().map((o) => [o.id, marcado(o) ? /*id*/"aceptar" : /*id*/"descartar"]);
    pintar();
    try {
      for (const [id, accion] of lista) { // de uno en uno y el del mes primero: los de semana cuelgan de él
        const a = await decidir(id, accion);
        if (V !== mia) return;
        V.analisis = a;
        for (const k of piezasListas()) V.vistas.add(k);
      }
      await terminar("hecha");
    } catch (e) {
      if (V !== mia) return;
      V.ocupado = false;
      V.error = frase(e);
      // Si guardar falla siempre, tiene que haber por dónde salir, también al recargar. Lo ya aceptado se queda.
      V.atascada = true;
      guardar({ ...leer(), atascada: true });
      pintar();
    }
  }

  async function cambiarTitulo(o) {
    const titulo = V.texto.trim();
    if (!titulo || titulo === o.titulo) { V.cambiando = null; pintar(); return; }
    const mia = V;
    try {
      const a = await decidir(o.id, /*id*/"cambiar", titulo);
      if (V !== mia) return;
      V.analisis = a;
      V.cambiando = null;
      V.error = "";
    } catch (e) {
      if (V !== mia) return;
      V.error = frase(e);
    }
    pintar();
  }

  // --- pintar ----------------------------------------------------------------------------------

  function pintarMarco() {
    const cuerpo = h("div", { class: "bv-cuerpo" }), pie = h("div", { class: "bv-pie" });
    const saltar = h("button", { class: "bv-enlace", type: "button", onclick: () => terminar("saltada") }, "Empezar sin proyecto");
    const nodo = h("div", { class: "bv", role: "dialog", "aria-modal": "true", "aria-label": "Te damos la bienvenida" },
      h("header", { class: "bv-cab" },
        h("img", { src: "/static/icon.svg", alt: "", width: "24", height: "24" }),
        h("span", { class: "bv-marca-app" }, "Scroll Builder"),
        h("span", { class: "bv-hueco" }),
        saltar),
      cuerpo, pie);
    Object.assign(V, { nodo, cuerpo, pie, saltar });
    document.body.append(nodo);
    const root = document.getElementById("root");
    if (root) root.inert = true;
  }

  function ir(pantalla) {
    V.pantalla = pantalla;
    V.firma = "";
    pintar();
    V.cuerpo.scrollTop = 0;
    const t = V.cuerpo.querySelector("h1");
    if (t) t.focus({ preventScroll: true });
  }

  function pintar() {
    if (!V) return;
    const firma = JSON.stringify([V.pantalla, V.agentes, V.lista, V.incompleto, V.error, V.ocupado, V.elegido, V.analisis,
      [...V.marcas], V.cambiando, [...V.vistas], [...V.abiertos], V.plegado, V.sinRed]);
    if (firma === V.firma) return; // sin cambios no se rehace: ni foco perdido ni piezas que vuelven a emerger
    V.firma = firma;
    // Con el proyecto dentro (o el análisis fallido) la salida es la del pie, salvo que guardar haya fallado; a medias, se
    // salta. En la lista, ya está en el pie.
    const enObra = V.pantalla === "obra";
    V.saltar.hidden = V.pantalla === /*id*/"proyectos" || (enObra && !V.atascada && !!V.analisis && (acabado() || V.analisis.estado === "fallo"));
    V.saltar.textContent = enObra ? "Saltar" : "Empezar sin proyecto";
    const activo = V.nodo.contains(document.activeElement) ? document.activeElement : null;
    const foco = activo && activo.getAttribute("data-f");
    const cursor = activo && typeof activo.selectionStart === "number" ? [activo.selectionStart, activo.selectionEnd] : null;
    const [cuerpo, pie] = { inicio: inicio, proyectos: proyectos, aviso: aviso, obra: obra }[V.pantalla]();
    V.cuerpo.className = `bv-cuerpo bv-${V.pantalla}`;
    poner(V.cuerpo, ...cuerpo);
    poner(V.pie, ...pie);
    V.pie.hidden = !pie.filter(Boolean).length;
    const n = foco && V.nodo.querySelector(`[data-f="${foco}"]`);
    if (n) n.focus({ preventScroll: true });
    if (n && cursor && typeof n.selectionStart === "number") n.setSelectionRange(...cursor);
  }

  const titulo = (texto, sub) => [h("h1", { tabindex: "-1" }, texto), sub ? h("p", { class: "bv-sub" }, sub) : null];
  const boton = (texto, alPulsar, { pri, f, apagado } = {}) => h("button", { class: pri ? "bv-boton" : "bv-enlace", type: "button", disabled: apagado, "data-f": f, onclick: alPulsar }, texto);
  const error = () => (V.error ? h("p", { class: "bv-error", role: "alert" }, V.error) : null);

  function estadoAgente(a) {
    if (!a.instalado) return [/*tr*/"No está", "falta"];
    if (a.sesion === false) return ["Sin sesión", "falta"];
    return a.sesion ? ["Listo", /*id*/"bien"] : ["Instalado", ""];
  }

  function ayudaClaude() {
    const c = claude();
    if (!c || !sinClaude()) return null;
    return h("div", { class: "bv-falta" },
      h("p", {}, c.instalado ? "Claude Code no tiene la sesión iniciada. En una terminal, ejecuta:" : "Falta Claude Code, que propone tus objetivos: sin él solo puedo sacar tu marca."),
      c.instalado ? h("code", {}, "claude auth login")
        : h("a", { href: "https://code.claude.com/docs/en/overview", target: "_blank", rel: "noopener noreferrer" }, "Cómo instalar Claude Code"),
      c.instalado ? h("p", {}, "Sin él puedo sacar tu marca, pero no los objetivos.") : null,
      boton("Comprobar otra vez", () => mirarAgentes(null, true), { f: /*id*/"comprobar" }));
  }

  function inicio() {
    const vistos = (V.agentes || []).filter((a) => a.instalado || a.id === "claude");
    return [[
      ...titulo("Primero, tu proyecto.", "Lo leo, te enseño su marca y te propongo por dónde seguir."),
      V.agentes === null ? h("p", { role: "status", class: "bv-nota" }, "Mirando qué agentes tienes…")
        : h("ul", { class: "bv-filas", "aria-label": "Agentes en tu ordenador" }, ...vistos.map((a) => {
          const [texto, clase] = estadoAgente(a);
          return h("li", { class: "bv-agente", "data-agente": a.id }, h("b", {}, a.nombre),
            h("span", { class: `bv-estado ${clase}` }, a.plan ? `${texto} · ${a.plan}` : texto));
        })),
      ayudaClaude(),
      h("p", { class: "bv-legal" }, "Miro tus carpetas con git y las que has usado con Claude Code o Codex. De ese historial solo saco la carpeta y la fecha: lo que hablaste no se guarda ni se envía. Para saber cuáles son tuyos miro tu nombre y correo de git, sin guardarlos ni enviarlos."),
    ], [boton("Buscar mis proyectos", buscar, { pri: true, f: /*id*/"buscar" })]];
  }

  function hace(iso) {
    const dias = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
    if (!iso || !Number.isFinite(dias)) return "";
    if (dias < 1) return /*tr*/"hoy";
    return dias === 1 ? "ayer" : `hace ${dias} días`;
  }
  const FUENTES = { claude: "Claude Code", codex: "Codex", git: "git" };

  // Para buscar: sin mayúsculas ni tildes.
  const llano = (t) => String(t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  const fila = (p, n) => h("li", {},
    h("button", { class: "bv-proyecto", type: "button", "data-f": `proyecto-${n}`, onclick: () => elegir(p) },
      h("span", { class: "bv-p-nombre" }, h("b", {}, p.nombre), h("small", {}, p.corta)),
      h("span", { class: "bv-p-dato" }, h("span", {}, hace(p.ultimo)), h("small", {}, (p.fuentes || []).map((f) => FUENTES[f] || f).join(" · ")))));

  // Cinco por página. Escribir o pasar de página solo cambia las filas y el recuento: el foco y el cursor se quedan.
  function listaProyectos() {
    const muchos = V.lista.length > POR_PAGINA;
    const filas = h("ul", { class: "bv-filas", "aria-label": "Tus proyectos" });
    const cuantos = h("p", { class: muchos ? "bv-nota bv-cuantos" : "bv-oculto", role: "status", "aria-live": "polite" });
    const numero = h("span", { class: "bv-pagina" });
    // La página se dice solo al pasarla: al escribir ya se oye el recuento.
    const dicha = h("p", { class: "bv-oculto bv-dicha", "aria-live": "polite" });
    const pasar = (paso) => (ev) => {
      if (ev.currentTarget.getAttribute("aria-disabled") === "true") return;
      V.pagina += paso;
      refrescar();
      dicha.textContent = numero.textContent;
    };
    // `aria-disabled` y no `disabled`: un botón apagado de verdad suelta el foco.
    const anterior = h("button", { class: "bv-enlace", type: "button", "data-f": /*id*/"anterior", onclick: pasar(-1) }, /*tr*/"‹ Anterior");
    const siguiente = h("button", { class: "bv-enlace", type: "button", "data-f": /*id*/"siguiente", onclick: pasar(1) }, /*tr*/"Siguiente ›");
    const paginas = h("nav", { class: "bv-paginas", "aria-label": "Páginas" }, anterior, numero, siguiente);

    function refrescar() {
      const busco = llano(V.filtro.trim());
      const hay = busco ? V.lista.filter((p) => llano(p.nombre).includes(busco) || llano(p.corta).includes(busco)) : V.lista;
      const total = Math.ceil(hay.length / POR_PAGINA);
      V.pagina = Math.max(0, Math.min(V.pagina, total - 1));
      const desde = V.pagina * POR_PAGINA;
      poner(filas, ...hay.slice(desde, desde + POR_PAGINA).map((p, i) => fila(p, i)));
      filas.hidden = !hay.length;
      const texto = !hay.length ? "Ningún proyecto coincide con lo que buscas." : hay.length === 1 ? "1 proyecto" : /*tr*/`${hay.length} proyectos`;
      if (cuantos.textContent !== texto) cuantos.textContent = texto;
      numero.textContent = /*tr*/`${V.pagina + 1} de ${total}`;
      paginas.style.visibility = total ? "" : /*id*/"hidden";
      anterior.setAttribute("aria-disabled", String(V.pagina <= 0));
      siguiente.setAttribute("aria-disabled", String(V.pagina >= total - 1));
    }
    refrescar();
    if (!muchos) return h("div", {}, cuantos, filas);
    const buscador = h("input", { class: "bv-ruta bv-busca", type: "search", "aria-label": "Buscar por nombre o ruta", placeholder: "Buscar por nombre o ruta", autocomplete: "off", autocapitalize: "off", spellcheck: "false", "data-f": /*id*/"filtro", value: V.filtro });
    buscador.addEventListener("input", () => { V.filtro = buscador.value; V.pagina = 0; dicha.textContent = ""; refrescar(); });
    return h("div", { class: "bv-lista" }, buscador, cuantos, h("div", { class: "bv-hoja" }, filas), paginas, dicha);
  }

  function proyectos() {
    const caja = h("input", { class: "bv-ruta", type: "text", placeholder: "~/proyectos/mi-web", "aria-label": "Ruta de la carpeta", autocomplete: "off", autocapitalize: "off", spellcheck: "false", "data-f": /*id*/"ruta", value: V.texto });
    caja.addEventListener("input", () => { V.texto = caja.value; });
    caja.addEventListener("keydown", (ev) => { if (ev.key === "Enter") otraCarpeta(caja.value); });
    const otra = h("details", { class: "bv-otra", open: !!V.lista && !V.lista.length },
      h("summary", { "data-f": /*id*/"otra" }, "Otra carpeta…"),
      h("div", {}, caja, boton("Usar esta carpeta", () => otraCarpeta(caja.value), { pri: !!V.lista && !V.lista.length, f: /*id*/"usar" })));
    if (!V.ctx.puedeAnadir) otra.hidden = true;
    let lista;
    if (V.lista === null) lista = h("p", { role: "status", class: "bv-nota" }, "Buscando en tu ordenador… (unos segundos)");
    else if (!V.lista.length) lista = h("p", { class: "bv-nota" }, "No veo ningún proyecto. Escribe la ruta de su carpeta o empieza sin proyecto.");
    else lista = listaProyectos();
    return [[
      ...titulo("Selecciona 1 proyecto", V.lista && V.lista.length ? "Primero los tuyos, del más reciente al más antiguo." : null),
      error(),
      lista,
      V.incompleto ? h("p", { class: "bv-nota" }, "No me ha dado tiempo a mirar todo: si falta, escribe la ruta.") : null,
      otra,
    ], [V.error ? boton("Buscar otra vez", buscar, { f: /*id*/"buscar" }) : null, boton("Empezar sin proyecto", () => terminar("saltada"), { f: /*id*/"sin" })]];
  }

  function aviso() {
    const e = V.elegido;
    return [[
      ...titulo(/*tr*/`¿Analizo ${e.nombre}?`),
      h("p", { class: "bv-camino" }, e.corta),
      h("p", { class: "bv-legal" }, "Para analizarlo envío a Claude (Anthropic), con tu cuenta, partes de este proyecto: README, descripción, últimos commits, nombres de ficheros, trozos de código y los objetivos que ya aceptaste. Dejo fuera .env, ficheros con pinta de claves y lo que git ignora, e intento tachar claves y correos (puedo fallar). Gasta de tu plan. Si es un proyecto de tu trabajo o tiene datos de otras personas, comprueba antes que puedes."),
      sinClaude() ? h("p", { class: "bv-nota" }, "Sin Claude Code solo sacaré tu marca: los objetivos, cuando lo tengas.") : null,
      error(),
    ], [
      boton("Elegir otro", () => (V.lista === null ? buscar() : ir(/*id*/"proyectos")), { f: /*id*/"otro" }),
      boton(V.ocupado ? "Empezando…" : "Analizar", analizar, { pri: true, apagado: V.ocupado, f: /*id*/"analizar" }),
    ]];
  }

  // --- Antes / Ahora ---------------------------------------------------------------------------

  const NOMBRE_PASO = { que_es: "Qué es", marca: "Marca", falta: "Le falta", objetivos: "Objetivos" };
  const HORIZONTE = { mes: "Este mes", semana: "Esta semana" };

  // Solo la primera vez que sale: un repintado no la hace emerger otra vez.
  const emerge = (clave) => { const nuevo = !V.animadas.has(clave); V.animadas.add(clave); return nuevo ? " bv-emerge" : ""; };

  function datosAntes() {
    const out = [];
    const e = V.elegido;
    if (e.ultimo) out.push(["Último cambio", hace(e.ultimo)]);
    if (acabado()) {
      const n = V.analisis.tenia;
      if (Number.isInteger(n)) out.push(["Objetivos", n === 0 ? "Sin objetivos" : n === 1 ? "Ya tenías 1" : `Ya tenías ${n}`]);
      const m = piezas("marca")[0];
      if (m) out.push(["Marca", m.marca.origen === "detectada" ? "Ya tenías marca" : "Sin marca definida"]);
    }
    return out;
  }

  function antes() {
    const e = V.elegido, a = V.analisis;
    const listo = acabado();
    // El último que sigue en marcha es el que dice por qué se está esperando.
    const enCurso = !listo && a && a.estado !== "fallo" ? (a.pasos.filter((p) => p.estado === "en_curso").pop() || {}).texto : "";
    const linea = h("button", { class: "bv-antes-linea", type: "button", "aria-expanded": String(!V.plegado), "data-f": /*id*/"antes", onclick: () => { V.plegado = !V.plegado; pintar(); } },
      h("b", {}, !listo && a && a.estado !== "fallo" ? "Leyendo" : "Antes"),
      h("span", {}, listo && a.tenia === 0 ? `${e.corta} · Sin objetivos` : enCurso || e.corta));
    const pasos = !listo && a ? h("ol", { class: "bv-pasos", "aria-live": "polite" }, ...a.pasos.map((p) => h("li", { class: `bv-paso ${p.estado}`, "data-paso": p.id },
      h("span", { class: "bv-punto", "aria-hidden": "true" }, p.estado === "listo" ? "✓" : p.estado === "fallo" ? "✕" : ""),
      h("span", {}, h("b", {}, NOMBRE_PASO[p.id] || p.id), p.texto && p.id !== "que_es" ? h("small", {}, p.texto) : null)))) : null;
    return h("section", { class: `bv-antes${V.plegado ? " plegado" : ""}`, "aria-label": "Antes" }, linea,
      h("div", { class: "bv-antes-cuerpo" },
        h("h2", {}, "Antes"),
        h("p", { class: "bv-camino" }, e.corta),
        datosAntes().length ? h("dl", {}, ...datosAntes().flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])) : null,
        pasos));
  }

  const coloresDe = (m) => (m.colores || []).filter((c) => /^#[0-9a-f]{6}$/i.test(c));
  function logoDe(m) {
    const logo = /^\/api\/bienvenida\/logo\//.test(m.logo || "") ? m.logo : "";
    return logo ? h("img", { class: "bv-logo", src: logo, alt: "" }) : h("span", { class: "bv-logo bv-inicial", "aria-hidden": "true" }, Array.from(m.nombre || "?")[0].toUpperCase());
  }

  // En el móvil los textos largos salen cortados: «Ver» los abre enteros.
  function ver(clave) {
    const abierto = V.abiertos.has(clave);
    return h("button", { class: "bv-enlace bv-ver", type: "button", "aria-expanded": String(abierto), "data-f": `ver-${clave}`, onclick: () => {
      if (abierto) V.abiertos.delete(clave); else V.abiertos.add(clave);
      pintar();
    } }, abierto ? "Ver menos" : "Ver");
  }

  function bloqueMarca() {
    const p = piezas("marca")[0];
    if (!p || !V.vistas.has("marca")) return null;
    const m = p.marca;
    const colores = coloresDe(m);
    // Un nombre largo va más pequeño: si no, empuja los objetivos fuera de la pantalla.
    const largo = String(m.nombre || "").length > 18 ? /*id*/" larga" : "";
    return h("div", { class: `bv-marca${largo}${emerge("marca")}` },
      logoDe(m),
      h("div", { class: "bv-marca-t" },
        h("small", { class: "bv-rotulo" }, m.origen === "propuesta" ? "Marca propuesta" : "Tu marca"),
        h("h3", {}, m.nombre),
        (m.fuentes || []).length ? h("p", { class: "bv-letras" }, /*tr*/`Letra: ${m.fuentes.join(" · ")}`) : null,
        m.origen === "propuesta" ? h("p", { class: "bv-firma" }, "Propuesto por Claude") : null),
      h("ul", { class: "bv-colores", "aria-label": "Colores" }, ...colores.map((c) => {
        const punto = h("span", { class: "bv-color", "aria-hidden": "true" });
        punto.style.background = c;
        return h("li", {}, punto, h("small", {}, c));
      })));
  }

  function filaObjetivo(o, n) {
    const hecho = o.estado === "aceptada";
    const quitado = o.estado === /*id*/"descartada";
    let medio;
    if (V.cambiando === o.id) {
      const caja = h("input", { class: "bv-ruta", type: "text", maxlength: "120", "aria-label": "Título del objetivo", "data-f": /*id*/"titulo", value: V.texto });
      caja.addEventListener("input", () => { V.texto = caja.value; });
      caja.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") cambiarTitulo(o);
        else if (ev.key === "Escape") { V.cambiando = null; pintar(); }
      });
      medio = h("span", { class: "bv-o-texto" }, caja, h("span", { class: "bv-o-pie" },
        boton("Guardar", () => cambiarTitulo(o), { f: /*id*/"guardar" }), boton("Dejarlo como estaba", () => { V.cambiando = null; pintar(); })));
    } else {
      medio = h("span", { class: "bv-o-texto" }, h("b", { id: `bv-t-${o.id}` }, o.titulo), h("span", { class: "bv-porque" }, o.porque),
        h("span", { class: "bv-o-pie" }, h("small", {}, HORIZONTE[o.horizonte] || ""),
          acabado() && o.estado === "propuesta" ? h("button", { class: "bv-enlace", type: "button", "aria-label": `Cambiar: ${o.titulo}`, "data-f": `cambiar-${o.id}`, onclick: () => {
            V.cambiando = o.id;
            V.texto = o.titulo;
            pintar();
            const caja = V.nodo.querySelector('[data-f="titulo"]');
            if (caja) caja.focus();
          } }, "Cambiar") : null,
          o.porque ? ver(o.id) : null));
    }
    const casilla = h("input", { type: "checkbox", "aria-labelledby": `bv-t-${o.id}`, "data-f": `casilla-${o.id}`, disabled: o.estado !== "propuesta" || !acabado() || V.ocupado });
    casilla.checked = hecho || (!quitado && marcado(o));
    casilla.addEventListener("change", () => { V.marcas.set(o.id, casilla.checked); pintar(); });
    return h("li", { class: `bv-objetivo${casilla.checked ? "" : /*id*/" sin"}${V.abiertos.has(o.id) ? /*id*/" abierto" : ""}${emerge(o.id)}` },
      h("span", { class: "bv-n", "aria-hidden": "true" }, String(n)), medio,
      h("label", { class: "bv-casilla" }, casilla));
  }

  function ahora() {
    const a = V.analisis;
    const que = paso("que_es"), falta = paso("falta");
    const objetivos = piezas(/*id*/"objetivo").filter((o) => V.vistas.has(o.id) && o.estado !== /*id*/"descartada");
    const fallo = a.estado === "fallo";
    // Los huecos de lo que viene, sin inventar cuánto queda.
    const huecos = a.estado === "en_curso" || porEnsenar().length ? Math.max(0, 3 - objetivos.length) : 0;
    const descripcion = que && (que.estado === "listo" ? V.vistas.has("que_es") && que.texto : "");
    return h("section", { class: "bv-ahora", "aria-label": "Ahora" },
      h("h2", {}, "Ahora"),
      bloqueMarca() || (fallo ? null : h("div", { class: "bv-marca bv-espera", "aria-hidden": "true" }, h("span", { class: "bv-logo" }), h("span", { class: "bv-barra" }))),
      descripcion ? h("p", { class: `bv-que${emerge("que_es")}` }, descripcion) : null,
      falta && falta.estado === "listo" && V.vistas.has("falta") && falta.texto ? h("div", { class: `bv-le-falta${V.abiertos.has("falta") ? /*id*/" abierto" : ""}${emerge("falta")}` },
        h("div", { class: "bv-le-falta-cab" }, h("small", { class: "bv-rotulo" }, "Le falta"), ver("falta")), h("p", {}, falta.texto)) : null,
      objetivos.length || huecos ? h("div", { class: "bv-objetivos" },
        h("small", { class: "bv-rotulo" }, "Objetivos"),
        h("ol", {}, ...objetivos.map((o, i) => filaObjetivo(o, i + 1)),
          ...Array.from({ length: huecos }, (_, i) => h("li", { class: "bv-objetivo bv-espera", "aria-hidden": "true" }, h("span", { class: "bv-n" }, String(objetivos.length + i + 1)), h("span", { class: "bv-barra" })))),
        objetivos.length ? h("p", { class: "bv-firma" }, "Propuesto por Claude") : null) : null,
      acabado() && !objetivos.length && paso(/*id*/"objetivos") ? h("p", { class: "bv-nota" }, paso(/*id*/"objetivos").texto) : null);
  }

  function textoBoton() {
    const todos = propuestos();
    const si = todos.filter(marcado).length, no = todos.length - si;
    if (!todos.length) return "Abrir mi Feed";
    if (!no) return si === 1 ? "Aceptar el objetivo y abrir mi Feed" : `Aceptar los ${si} y abrir mi Feed`;
    if (!si) return no === 1 ? "Descartarlo y abrir mi Feed" : `Descartar los ${no} y abrir mi Feed`;
    return `Aceptar ${si} y descartar ${no}`;
  }

  function obra() {
    const a = V.analisis;
    if (!a) return [[...titulo("Un momento…"), V.sinRed ? h("p", { class: "bv-error", role: "alert" }, "Sin conexión con tu ordenador. Sigo probando.") : null], []];
    const listo = acabado(), fallo = a.estado === "fallo";
    const conMarca = !!piezas("marca").length;
    let cabeza, pie;
    if (listo) {
      cabeza = titulo("Tu proyecto ya está dentro.", "Esto es lo que he entendido:");
      pie = [h("span", { class: "bv-pie-nota bv-fin" }, "No he cambiado nada en tus archivos."),
        boton(V.ocupado ? "Guardando…" : textoBoton(), aceptar, { pri: true, apagado: V.ocupado || V.cambiando !== null, f: /*id*/"aceptar" })];
    } else if (fallo) {
      cabeza = titulo(conMarca ? "Tengo tu marca. Faltan los objetivos." : "No he podido analizarlo.");
      const sinInstalar = !!claude() && !claude().instalado;
      cabeza.push(h("p", { class: "bv-error", role: "alert" }, sinInstalar ? "Falta Claude Code, que propone tus objetivos. Cuando lo tengas, vuelve a analizar." : a.error || ""),
        sinClaude() && !sinInstalar ? h("p", { class: "bv-nota" }, "Los objetivos los propone Claude Code. Cuando lo tengas con la sesión iniciada, vuelve a analizar.") : null);
      const otraVez = sinClaude() && conMarca;
      pie = [boton(otraVez ? "Volver a analizar" : "Abrir mi Feed", otraVez ? analizar : () => terminar("hecha"), { apagado: V.ocupado, f: /*id*/"segundo" }),
        boton(otraVez ? "Abrir mi Feed" : "Volver a analizar", otraVez ? () => terminar("hecha") : analizar, { pri: true, apagado: V.ocupado, f: /*id*/"primero" })];
    } else {
      cabeza = [h("h1", { tabindex: "-1", class: "bv-oculto" }, "Analizando tu proyecto")];
      pie = [h("span", { class: "bv-pie-nota", role: "status" }, V.sinRed ? "Sin conexión con tu ordenador. Sigo probando." : "Puede tardar un minuto. Si recargas, sigue donde estaba.")];
    }
    return [[...cabeza, error(), h("div", { class: "bv-dos" }, antes(), ahora())], pie];
  }

  // --- lo que queda en el Feed -----------------------------------------------------------------

  let F = null; // {scope, piezas, guardados, enlaces, nodo, vigia}

  async function prepararFeed(scope) {
    if (!scope || F) return;
    F = { scope, piezas: [], guardados: 0, enlaces: "", ocupado: false, error: "", nodo: h("div", { class: "bv-posts" }), vigia: null };
    try {
      const r = await api(`/api/bienvenida?scope=${encodeURIComponent(scope)}`);
      ponerPiezas(r.analisis);
    } catch (_) { F = null; }
  }

  function ponerPiezas(analisis) {
    F.guardados = ((analisis && analisis.piezas) || []).filter((p) => p.tipo === /*id*/"objetivo" && p.estado === "aceptada").length;
    F.piezas = ((analisis && analisis.piezas) || []).filter((p) => p.estado === "propuesta" && (p.tipo === "marca" || p.tipo === "primer_paso"));
    // Una marca aceptada arriba (al «Mejorarla») tampoco vuelve.
    if (!F.piezas.length) {
      if (F.vigia) F.vigia.disconnect();
      F.nodo.remove();
      return;
    }
    pintarPosts();
    if (!F.vigia) {
      // El Feed lo monta su extensión cuando quiere: los posts se cuelgan en cuanto esté.
      F.vigia = new MutationObserver(colgar);
      F.vigia.observe(document.body, { childList: true, subtree: true });
    }
    colgar();
  }

  // Las vistas a las que llevan los posts pueden registrarse después de pintarlos.
  const enlaces = () => [/*id*/"objetivos", PLUGIN].filter((v) => window.SBN.hayVista(v)).join();

  function colgar() {
    if (F.enlaces !== enlaces()) pintarPosts();
    const feed = document.querySelector(".cj-feed");
    if (feed && F.nodo.parentNode !== feed) feed.prepend(F.nodo);
  }

  async function enPost(p, hacer) {
    if (F.ocupado) return;
    F.ocupado = true;
    F.error = "";
    pintarPosts();
    try {
      await hacer();
    } catch (e) {
      F.error = frase(e);
    }
    F.ocupado = false;
    pintarPosts();
  }

  const resolver = (p, accion) => enPost(p, async () => ponerPiezas(await decidir(p.id, accion)));

  const mejorar = (p) => enPost(p, async () => {
    ponerPiezas(await decidir(p.id, /*id*/"aceptar")); // así la marca llega al plugin antes de abrirlo
    window.BandejaExt.irA(PLUGIN);
  });

  // Va delante del encargo, que lo escribió un modelo leyendo el proyecto: así Claude sabe de dónde sale y el mensaje
  // nunca empieza por «/» (sería una orden suya).
  const DE_DONDE = "Este primer paso lo propuso un análisis de mi proyecto. Antes de ejecutar programas, instalar algo o enviar algo fuera, pregúntame y espera mi respuesta, aunque otra regla te deje hacerlo sin preguntar. Si te falta un dato que solo sé yo, pregúntamelo.";

  const encargar = (p) => enPost(p, async () => {
    // `cid`: repetir tras un corte no crea otra conversación.
    const r = await api("/api/sesiones", { metodo: "POST", cuerpo: { scope: F.scope, cid: p.id, texto: `${DE_DONDE}\n\n${p.titulo}\n\n${p.porque}` } });
    // La conversación ya está en marcha: si esto falla, el post se queda y lo dice.
    ponerPiezas(await decidir(p.id, /*id*/"aceptar"));
    await window.BandejaExt.abrirConversacion(r.session.id);
  });

  function post(p) {
    const b = (texto, alPulsar, pri) => h("button", { class: pri ? "bv-boton" : "bv-enlace", type: "button", disabled: F.ocupado, onclick: alPulsar }, texto);
    if (p.tipo === "marca") {
      const m = p.marca;
      const mejorable = window.SBN.hayVista(PLUGIN);
      return h("article", { class: "bv-post", "data-post": /*id*/"marca" },
        h("div", { class: "bv-post-marca" }, logoDe(m),
          h("div", {}, h("small", { class: "bv-rotulo" }, window.SBN.nombreScope(F.scope)), h("b", {}, m.nombre))),
        h("h3", {}, m.origen === "propuesta" ? "¿Te quedas con esta marca?" : "¿Esta es tu marca?"),
        h("p", {}, p.porque),
        m.origen === "propuesta" ? h("p", { class: "bv-firma" }, "Propuesto por Claude") : null,
        h("ul", { class: "bv-colores" }, ...coloresDe(m).map((c) => {
          const punto = h("span", { class: "bv-color", role: "img", "aria-label": c });
          punto.style.background = c;
          return h("li", {}, punto);
        })),
        h("div", { class: "bv-acciones" }, b("Sí, es esta", () => resolver(p, /*id*/"aceptar"), true),
          mejorable ? b("Mejorarla", () => mejorar(p)) : null),
        mejorable ? h("p", { class: "bv-firma" }, "«Mejorarla» la guarda y abre «Lanza tu Marca» para que la cambies.") : null);
    }
    return h("article", { class: "bv-post", "data-post": /*id*/"primer_paso" },
      h("small", { class: "bv-rotulo" }, /*tr*/`${window.SBN.nombreScope(F.scope)} · Primer paso`),
      h("h3", {}, p.titulo),
      h("p", {}, p.porque),
      h("p", { class: "bv-firma" }, "Propuesto por Claude"),
      h("div", { class: "bv-acciones" }, b("Encargárselo a Claude", () => encargar(p), true), b("Ahora no", () => resolver(p, /*id*/"descartar"))),
      h("p", { class: "bv-firma" }, "Claude recibe este texto en una conversación nueva, con la orden de preguntarte antes de ejecutar, instalar o enviar algo fuera. Puede cambiar archivos del proyecto sin preguntar."));
  }

  function guardados() {
    const n = F.guardados;
    if (!n) return null;
    return h("p", { class: "bv-guardados" }, h("span", {}, n === 1 ? "1 objetivo guardado" : /*tr*/`${n} objetivos guardados`),
      window.SBN.hayVista(/*id*/"objetivos") ? h("button", { class: "bv-enlace", type: "button", onclick: () => window.BandejaExt.irA(/*id*/"objetivos") }, "Ver objetivos") : null);
  }

  function pintarPosts() {
    if (!F) return;
    F.enlaces = enlaces();
    poner(F.nodo, guardados(), ...F.piezas.map(post), F.error ? h("p", { class: "bv-error", role: "alert" }, F.error) : null);
  }

  window.SBBV = { entrar, cerrar, activa: () => !!V };
})();
