"use strict";
// La bienvenida, una cosa por pantalla: lo encontrado → elegir proyecto → permiso → leyendo → la marca → los objetivos → Feed,
// donde quedan dos posts (la marca y el primer paso). Busca sola al abrirse; a Claude no se envía nada hasta «Analizar».
// El motor es `/api/bienvenida` (bienvenida.py). Todo lo que viene del proyecto o del modelo se pinta con textContent.
(function () {
  const { api, h, poner } = window.SBN;
  const CLAVE = "sb.bienvenida";
  const PLUGIN = "p-lanza-tu-marca";
  const FILA_MS = 400; // entre lo que se encuentra y lo siguiente
  const LEYENDO_MS = 1200; // lo que se ve «Leyendo» como poco: un parpadeo no se entiende
  const CONSULTA_MS = 1000;
  // Sin respuesta en este tiempo, se dice y se deja reintentar. Buscar proyectos tiene unos 10 s de tope en el PC y
  // casi todo lo demás es al momento. `GET /api/bienvenida` además pregunta a los programas, uno tras otro: 10 s a
  // Claude Code y dos veces 15 s a Codex (`agentes.detectar`). Su límite va por encima de eso, o a un PC lento se le
  // cortaría en cada reintento. El análisis no entra: se consulta cómo va.
  const ESPERA_MS = 20000;
  const ESPERA_AGENTES_MS = 45000;
  const NO_CONTESTA = "Tu ordenador no contesta.";
  // `__sbEsperaMs`: para las pruebas.
  const limite = (ms) => window.__sbEsperaMs || ms;
  const conLimite = (ruta, o) => api(ruta, { ...o, limiteMs: limite(/^\/api\/bienvenida(\?|$)/.test(ruta) ? ESPERA_AGENTES_MS : ESPERA_MS) });
  // La consulta se repite sola: dice por qué está esperando. Lento no es lo mismo que sin conexión.
  const sigoProbando = (e) => (e && e.limitado ? "Tu ordenador no contesta. Sigo probando." : "Sin conexión con tu ordenador. Sigo probando.");
  const POR_PAGINA = 5;

  const leer = () => { try { const x = JSON.parse(localStorage.getItem(CLAVE)); return x && typeof x === "object" ? x : null; } catch (_) { return null; } };
  const guardar = (x) => { try { localStorage.setItem(CLAVE, JSON.stringify(x)); } catch (_) { /* sin almacenamiento: la recarga empieza de cero */ } };

  // `?bienvenida` en la dirección la vuelve a abrir, como `?guia`.
  let pedida = !location.hash && /[?&]bienvenida\b/.test(location.search) && !/[?&]abrir=/.test(location.search);
  let V = null; // lo abierto: null si no está en pantalla

  // `pantalla`: inicio, proyectos, carpetas, nueva, aviso u obra. En la obra, `etapa`: leyendo, marca u objetivos.
  const nuevoEstado = (ctx) => ({
    ctx, pantalla: "inicio", etapa: "leyendo", agentes: null, sinRespuesta: false, sinClaudeVale: false,
    lista: null, buscando: false, errorLista: "", filtro: "", pagina: 0, incompleto: false, error: "", ocupado: false, perdidos: new Set(), elegido: null,
    analisis: null, atascada: false, carpeta: null, mirando: false, errorCarpeta: "", nombreNuevo: "", errorRuta: "", desdeCarpetas: "", volverA: "", marcas: new Map(), cambiando: null, texto: "", logoViejo: "", pedido: 0, ruta: "", resueltas: 0, ritmo: 0, reloj: 0, paso: 0, desde: 0,
    animadas: new Set(), abiertos: new Set(), sinRed: "", mudo: false, firma: "",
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
    // Recargó mientras se añadía el proyecto: vuelve al permiso con la carpeta elegida.
    const aMedias = !scope && !!g && g.paso === /*id*/"anadiendo" && !!g.ruta;
    if (!conEnlace && !scope && !aMedias && !(ctx.enlace && ctx.nueva && !(g && g.fin))) {
      if (g && g.fin === "hecha") prepararFeed(g.scope);
      return;
    }
    V = nuevoEstado(ctx);
    V.atascada = !!(scope && g.atascada);
    pintarMarco();
    if (scope && !conEnlace) {
      V.elegido = { ruta: g.ruta, nombre: g.nombre, corta: g.corta, ultimo: g.ultimo, vacia: g.vacia, scope };
      if (g.etapa === /*id*/"objetivos") V.etapa = g.etapa;
      retomar(scope);
    } else if (aMedias && !conEnlace) {
      V.elegido = { ruta: g.ruta, nombre: g.nombre, corta: g.corta, ultimo: g.ultimo, vacia: g.vacia };
      ir("aviso");
    } else {
      guardar({ paso: "inicio" });
      ir("inicio");
      buscar();
    }
    mirarAgentes(scope);
  }

  function cerrar() {
    if (!V) return;
    clearTimeout(V.reloj);
    clearTimeout(V.paso);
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
    if (deNuevo) { V.agentes = null; V.resueltas = 0; V.sinRespuesta = false; pintar(); }
    try {
      const r = await conLimite("/api/bienvenida" + (deNuevo ? "?comprobar=1" : scope ? `?scope=${encodeURIComponent(scope)}` : ""));
      if (V !== mia) return;
      V.agentes = r.agentes;
      V.sinRespuesta = false;
    } catch (err) {
      if (V !== mia || V.agentes) return; // otra petición ya lo trajo: este fallo llega tarde
      V.agentes = [];
      V.sinRespuesta = frase(err);
    }
    pintar();
    // El botón que pulsó ya no está: al título, que dice cómo ha quedado.
    if (deNuevo && !V.nodo.contains(document.activeElement)) alTitulo();
  }

  // Mientras contesta, la persona puede haberse ido a la lista o a otro proyecto: entonces no la mueve.
  async function retomar(scope, otraVez) {
    const mia = V, e = V.elegido;
    const sigueAqui = () => V === mia && V.elegido === e && V.pantalla === /*id*/"obra";
    V.mudo = false;
    if (!otraVez) ir("obra");
    try {
      const r = await conLimite(`/api/bienvenida?scope=${encodeURIComponent(scope)}`);
      if (V !== mia || V.elegido !== e) return;
      V.sinRed = "";
      V.sinRespuesta = false;
      V.agentes = r.agentes;
      if (r.analisis && !sigueAqui()) { V.analisis = r.analisis; pintar(); return; } // en la lista: «Seguir con…»
      if (!r.analisis) { // recargó antes de que arrancara
        // La lista pintada puede ser una copia de antes de añadirlo: se pregunta al PC.
        const hay = (await V.ctx.proyectos({ limiteMs: limite(ESPERA_MS) })).some((s) => s.id === scope);
        if (!sigueAqui()) return;
        if (hay) ir("aviso");
        else { guardar({ paso: "inicio" }); V.elegido = null; ir("inicio"); buscar(); }
        return;
      }
      V.analisis = r.analisis;
      pintar();
      seguir();
    } catch (err) {
      if (!sigueAqui()) return;
      if (err.limitado) { V.mudo = true; pintar(); alTitulo(); return; } // no se repite sola: «Reintentar»
      V.sinRed = sigoProbando(err);
      pintar();
      V.reloj = setTimeout(() => { if (sigueAqui()) retomar(scope, true); }, CONSULTA_MS * 2);
    }
  }

  // --- el análisis -----------------------------------------------------------------------------

  const claude = () => (V.agentes || []).find((a) => a.id === "claude");
  const sinClaude = () => { const c = claude(); return !!c && (!c.instalado || c.sesion === false); };

  const piezas = (tipo) => ((V.analisis && V.analisis.piezas) || []).filter((p) => p.tipo === tipo);
  const paso = (id) => ((V.analisis && V.analisis.pasos) || []).find((p) => p.id === id);
  const acabado = () => !!V.analisis && V.analisis.estado === "listo";
  const dibujando = () => !!V.analisis && !!V.analisis.dibujando;
  const enCurso = () => !!V.analisis && V.analisis.estado === "en_curso";

  function aEtapa(etapa) {
    V.etapa = etapa;
    V.error = ""; // lo que falló en una pantalla no se lee en la siguiente
    guardar({ ...leer(), etapa });
    ir("obra");
  }

  // De «Leyendo» se sale solo: a la marca en cuanto la hay, o a los objetivos si acaba sin marca.
  function avanzar() {
    if (V.pantalla !== /*id*/"obra" || V.etapa !== "leyendo" || !V.analisis || V.paso) return;
    const destino = piezas("marca").length ? /*id*/"marca" : enCurso() ? "" : /*id*/"objetivos";
    if (!destino) return;
    const mia = V;
    V.paso = setTimeout(() => {
      if (V !== mia) return;
      V.paso = 0;
      if (V.pantalla === /*id*/"obra" && V.etapa === "leyendo" && V.analisis) aEtapa(piezas("marca").length ? /*id*/"marca" : /*id*/"objetivos");
    }, Math.max(0, V.desde + LEYENDO_MS - Date.now()));
  }

  function seguir() {
    clearTimeout(V.reloj);
    if (V.pantalla !== /*id*/"obra") return; // volvió a la lista: el análisis sigue en el PC
    avanzar();
    if (!enCurso() && !dibujando()) return;
    const mia = V, e = V.elegido, pedido = V.pedido;
    V.reloj = setTimeout(async () => {
      let r = null, fallo = null;
      try { r = await conLimite(`/api/bienvenida?scope=${encodeURIComponent(e.scope)}`); } catch (err) { fallo = err; }
      if (V !== mia || V.elegido !== e || V.pedido !== pedido) return; // lo que contesta es de antes de pedir otro logo
      V.sinRed = r ? "" : sigoProbando(fallo);
      if (r && r.analisis) V.analisis = r.analisis;
      if (V.logoViejo && !dibujando()) { // el que pidió ya está, o no ha salido
        const m = piezas("marca")[0];
        if (m && V.etapa === "marca" && (m.marca.logo || SIN_LOGO) === V.logoViejo) V.error = "No me ha salido.";
        V.logoViejo = "";
      }
      seguir();
      pintar();
    }, CONSULTA_MS);
  }

  const frase = (e) => (e && e.limitado ? NO_CONTESTA : e && e.status === 0 ? "Sin conexión con tu ordenador. Comprueba que Scroll Builder sigue encendido y vuelve a intentarlo." : (e && e.message) || "Algo ha fallado. Vuelve a probar.");

  function recordar() {
    const e = V.elegido;
    guardar({ paso: "analisis", scope: e.scope, ruta: e.ruta, nombre: e.nombre, corta: e.corta, ultimo: e.ultimo, vacia: e.vacia });
  }

  async function analizar() {
    if (V.ocupado) return;
    const mia = V, e = V.elegido;
    V.ocupado = true;
    V.error = "";
    pintar();
    try {
      if (e.vacia) { // si ya le han metido algo, antes se enseña el permiso entero
        const c = await conLimite("/api/bienvenida/carpetas/comprobar", { metodo: "POST", cuerpo: { ruta: e.ruta } });
        if (V !== mia) return;
        if (!c.vacia) { e.llena = true; V.ocupado = false; ir("aviso"); return; } // también desde «Volver a analizar»
      }
      let ya = false; // lo añadió otra pestaña, o esta antes de recargar: se sigue con lo que haya
      if (!e.scope) {
        guardar({ paso: /*id*/"anadiendo", ruta: e.ruta, nombre: e.nombre, corta: e.corta, ultimo: e.ultimo, vacia: e.vacia });
        try {
          const r = await conLimite("/api/proyectos", { metodo: "POST", cuerpo: { ruta: e.ruta } });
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
      // Si un intento anterior se perdió, el PC puede tenerlo ya hecho: se recoge en vez de gastar plan otra vez.
      ya = ya || V.perdidos.has(e.scope);
      let a = ya ? (await conLimite(`/api/bienvenida?scope=${encodeURIComponent(e.scope)}`)).analisis : null;
      if (!a || a.estado === "fallo") a = await conLimite("/api/bienvenida/analizar", { metodo: "POST", cuerpo: { scope: e.scope, vacia: !!e.vacia } });
      if (V !== mia) return;
      V.perdidos.delete(e.scope);
      Object.assign(V, { analisis: a, ocupado: false, marcas: new Map(), animadas: new Set(), desde: Date.now() });
      aEtapa("leyendo");
      seguir();
    } catch (err) {
      if (V !== mia) return;
      if (e.scope && !(err.status && err.status < 500)) V.perdidos.add(e.scope); // no se sabe si llegó
      V.ocupado = false;
      V.error = frase(err);
      if (V.pantalla === "aviso") pintar(); else ir("aviso");
    }
  }

  // Los proyectos del PC. Se piden al abrir la bienvenida y al volver a la lista sin tenerlos.
  async function buscar() {
    const mia = V;
    Object.assign(V, { lista: null, buscando: true, filtro: "", pagina: 0, errorLista: "" });
    pintar();
    try {
      const r = await conLimite("/api/bienvenida/proyectos", { metodo: "POST", cuerpo: {} });
      if (V !== mia) return;
      V.lista = r.proyectos;
      V.incompleto = r.incompleto;
    } catch (e) {
      if (V !== mia) return;
      V.lista = [];
      V.errorLista = frase(e);
    }
    V.buscando = false;
    if (!V.lista.length && V.ctx.puedeAnadir) abrirCarpeta(null); // sin proyectos, las carpetas a la vista
    pintar();
  }

  // --- las carpetas ----------------------------------------------------------------------------

  // Sin `ruta`, la carpeta personal.
  async function abrirCarpeta(ruta) {
    if (V.mirando) return;
    const mia = V;
    Object.assign(V, { mirando: true, errorCarpeta: "" });
    pintar();
    try {
      const r = await conLimite("/api/bienvenida/carpetas", { metodo: "POST", cuerpo: ruta ? { ruta } : {} });
      if (V !== mia) return;
      if (V.carpeta && V.carpeta.ruta !== r.ruta) { // lo escrito era de la anterior, y la nueva se ve desde arriba
        Object.assign(V, { ruta: "", errorRuta: "" });
        V.abiertos.delete("otra");
      }
      Object.assign(V, { carpeta: r, filtro: "", pagina: 0 });
    } catch (e) {
      if (V !== mia) return;
      V.errorCarpeta = frase(e);
    }
    V.mirando = false;
    pintar();
  }

  function aCarpetas() {
    Object.assign(V, { error: "", errorCarpeta: "", errorRuta: "", filtro: "", pagina: 0 });
    ir(/*id*/"carpetas");
    if (V.carpeta === null) abrirCarpeta(null);
  }

  function aNombrar(nombre) {
    Object.assign(V, { error: "", nombreNuevo: nombre || "", desdeCarpetas: V.pantalla });
    ir(/*id*/"nueva");
  }

  async function crear() {
    if (V.ocupado || !V.nombreNuevo.trim()) return;
    const mia = V, madre = V.carpeta && V.carpeta.ruta;
    Object.assign(V, { ocupado: true, error: "" });
    pintar();
    try {
      const c = await conLimite("/api/bienvenida/carpetas/nueva", { metodo: "POST", cuerpo: { madre, nombre: V.nombreNuevo } });
      if (V !== mia) return;
      V.ocupado = false;
      if (V.pantalla === /*id*/"nueva") elegir(c);
      abrirCarpeta(madre); // la lista, ya con la nueva
    } catch (e) {
      if (V !== mia) return;
      Object.assign(V, { ocupado: false, error: frase(e) });
      pintar();
    }
  }

  // Lo que se estaba escribiendo o esperando en una pantalla no pasa a la siguiente.
  function soltar() {
    V.errorRuta = "";
    clearTimeout(V.reloj);
    clearTimeout(V.paso);
    Object.assign(V, { paso: 0, cambiando: null, texto: "", logoViejo: "" });
  }

  function aLaLista() {
    soltar();
    V.error = "";
    ir(/*id*/"proyectos");
    if (V.lista === null && !V.buscando) buscar(); // al recargar en otra pantalla no se había buscado
  }

  function continuar() {
    ir("obra");
    seguir();
  }

  function elegir(p) {
    const e = V.elegido;
    if (V.analisis && e && (p.ruta === e.ruta || (p.scope && p.scope === e.scope))) { continuar(); return; } // el que ya se está leyendo
    const volverA = V.pantalla === /*id*/"nueva" ? V.desdeCarpetas : V.pantalla;
    soltar();
    Object.assign(V, { volverA, elegido: { ...p, vacia: !!p.vacia && !p.scope }, analisis: null, etapa: "leyendo", error: "", sinRed: "", atascada: false, marcas: new Map() });
    ir("aviso");
  }

  // La ruta escrita se comprueba antes de pedir el permiso: un nombre suelto no llega a él.
  async function otraCarpeta(ruta) {
    const limpia = ruta.trim().replace(/(?<=.)\/+$/, "");
    if (!limpia || V.ocupado) return;
    const ya = (V.lista || []).find((p) => p.ruta === limpia || p.corta === limpia);
    if (ya) { elegir(ya); return; }
    if (nombreSuelto()) { verRuta(); return; } // ya está dicho: Intro otra vez no lo quita y lo vuelve a poner
    const mia = V, desde = V.pantalla;
    Object.assign(V, { ocupado: true, errorRuta: "" });
    pintar();
    try {
      const c = await conLimite("/api/bienvenida/carpetas/comprobar", { metodo: "POST", cuerpo: { ruta: limpia } });
      if (V !== mia) return;
      V.ocupado = false;
      if (V.pantalla === desde) elegir(c); else pintar();
    } catch (e) {
      if (V !== mia) return;
      Object.assign(V, { ocupado: false, errorRuta: frase(e) });
      pintar();
      verRuta(); // el aviso y «Crear la carpeta» quedan bajo la lista: se traen a la vista
    }
  }

  function verRuta() {
    const n = V.cuerpo.querySelector(".bv-otra");
    if (n) n.scrollIntoView({ block: "nearest" });
  }

  function atras() {
    V.error = "";
    V.cambiando = null;
    V.errorRuta = "";
    if (V.pantalla === /*id*/"proyectos") ir("inicio");
    else if (V.pantalla === /*id*/"carpetas") ir(/*id*/"proyectos");
    else if (V.pantalla === /*id*/"nueva") ir(V.desdeCarpetas);
    else if (V.pantalla === /*id*/"aviso" && V.volverA === /*id*/"carpetas") ir(/*id*/"carpetas");
    else if (V.pantalla === /*id*/"obra" && V.etapa === /*id*/"objetivos" && piezas("marca").length) aEtapa(/*id*/"marca");
    else aLaLista();
  }

  // --- aceptar los objetivos -------------------------------------------------------------------

  const propuestos = () => piezas(/*id*/"objetivo").filter((o) => o.estado === "propuesta");
  const marcado = (o) => V.marcas.get(o.id) !== false;

  async function decidir(id, accion, titulo) {
    return conLimite(`/api/bienvenida/piezas/${encodeURIComponent(id)}`, { metodo: "POST", cuerpo: titulo ? { accion, titulo } : { accion } });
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
    const mia = V, e = V.elegido;
    try {
      const a = await decidir(o.id, /*id*/"cambiar", titulo);
      if (V !== mia || V.elegido !== e) return;
      V.analisis = a;
      V.cambiando = null;
      V.error = "";
    } catch (err) {
      if (V !== mia || V.elegido !== e) return;
      V.error = frase(err);
    }
    pintar();
  }

  // --- pintar ----------------------------------------------------------------------------------

  function pintarMarco() {
    const cuerpo = h("div", { class: "bv-cuerpo" }), pie = h("div", { class: "bv-pie" });
    const volver = h("button", { class: "bv-enlace bv-atras", type: "button", "data-f": /*id*/"atras", onclick: atras }, /*tr*/"‹ Atrás");
    const saltar = h("button", { class: "bv-enlace", type: "button", onclick: () => terminar("saltada") }, "Empezar sin proyecto");
    const nodo = h("div", { class: "bv", role: "dialog", "aria-modal": "true", "aria-label": "Te damos la bienvenida" },
      h("header", { class: "bv-cab" }, volver, saltar),
      h("div", { class: "bv-centro" }, cuerpo, pie));
    Object.assign(V, { nodo, cuerpo, pie, volver, saltar });
    document.body.append(nodo);
    const root = document.getElementById("root");
    if (root) root.inert = true;
  }

  function ir(pantalla) {
    V.pantalla = pantalla;
    V.firma = "";
    pintar(true);
    V.cuerpo.scrollTop = 0;
    alTitulo();
  }

  function alTitulo() {
    const t = V.cuerpo.querySelector("h1");
    if (t) t.focus({ preventScroll: true });
  }

  function pintar(entra) {
    if (!V) return;
    if (V.pantalla === "inicio") resolver1();
    const firma = JSON.stringify([V.pantalla, V.etapa, V.resueltas, !!V.ritmo, V.agentes, V.sinRespuesta, V.lista, V.errorLista, V.incompleto, V.error, V.ocupado, V.elegido,
      V.analisis, [...V.marcas], V.cambiando, [...V.abiertos], V.sinRed, V.mudo, V.atascada, V.carpeta, V.mirando, V.errorCarpeta, V.errorRuta]);
    if (firma === V.firma) return; // sin cambios no se rehace: ni foco perdido ni piezas que vuelven a emerger
    V.firma = firma;
    // Con el análisis acabado se sale por el botón principal, salvo que guardar haya fallado.
    const enObra = V.pantalla === "obra";
    V.saltar.hidden = enObra && !V.atascada && !!V.analisis && !enCurso();
    V.saltar.textContent = enObra || V.analisis ? "Saltar" : "Empezar sin proyecto";
    V.volver.hidden = V.pantalla === "inicio";
    V.volver.disabled = V.ocupado;
    const activo = V.nodo.contains(document.activeElement) ? document.activeElement : null;
    const foco = activo && activo.getAttribute("data-f");
    const enTitulo = !!activo && activo.tagName === "H1";
    const cursor = activo && typeof activo.selectionStart === "number" ? [activo.selectionStart, activo.selectionEnd] : null;
    const [cuerpo, pie] = { inicio: inicio, proyectos: proyectos, carpetas: carpetas, nueva: nueva, aviso: aviso, obra: obra }[V.pantalla]();
    const vista = !enObra ? (V.pantalla === /*id*/"carpetas" || V.pantalla === /*id*/"nueva" ? /*id*/"proyectos" : V.pantalla) : V.etapa === /*id*/"objetivos" && !acabado() ? "espera" : V.etapa;
    V.cuerpo.className = `bv-cuerpo bv-${vista}${entra === true ? " bv-emerge" : ""}`;
    poner(V.cuerpo, ...cuerpo);
    poner(V.pie, ...pie);
    V.pie.hidden = !pie.filter(Boolean).length;
    const n = enTitulo ? V.cuerpo.querySelector("h1") : foco && V.nodo.querySelector(`[data-f="${foco}"]`);
    if (n) n.focus({ preventScroll: true });
    if (n && cursor && typeof n.selectionStart === "number") n.setSelectionRange(...cursor);
  }

  const titulo = (texto, sub) => [h("h1", { tabindex: "-1" }, texto), sub ? h("p", { class: "bv-sub" }, sub) : null];
  const boton = (texto, alPulsar, { pri, f, apagado } = {}) => h("button", { class: pri ? "bv-boton" : "bv-enlace", type: "button", disabled: apagado, "data-f": f, onclick: alPulsar }, texto);
  const error = (texto = V.error) => (texto ? h("p", { class: "bv-error", role: "alert" }, texto) : null);
  const nota = (texto) => h("p", { class: "bv-nota" }, texto);
  const girando = () => h("span", { class: "bv-giro", "aria-hidden": "true" });

  // Lo legal y el detalle: a un toque. Abierto se queda abierto al repintar.
  function plegado(clave, resumen, texto, clase) {
    const caja = h("details", { class: `bv-plegado ${clase || ""}`, open: V.abiertos.has(clave) }, h("summary", { "data-f": `ver-${clave}` }, resumen), h("p", {}, texto));
    caja.addEventListener("toggle", () => { if (V) { if (caja.open) V.abiertos.add(clave); else V.abiertos.delete(clave); } });
    return caja;
  }

  // Solo la primera vez que sale: un repintado no la hace emerger otra vez.
  const emerge = (clave) => { const nuevo = !V.animadas.has(clave); V.animadas.add(clave); return nuevo ? " bv-emerge" : ""; };

  // Dibujos propios: los programas de otros van sin su logo.
  const DIBUJOS = { terminal: /*id*/"M5 7l4 4-4 4M11.5 15.5H17", codigo: /*id*/"M8 6.5L3.5 11 8 15.5M14 6.5l4.5 4.5L14 15.5", carpeta: /*id*/"M3.5 6.5h5l1.8 2h8.2v8.5h-15z" };
  function dibujo(cual) {
    const NS = "http://www.w3.org/2000/svg";
    const s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    s.setAttribute("viewBox", "0 0 22 22");
    p.setAttribute("d", DIBUJOS[cual]);
    s.append(p);
    return h("span", { class: "bv-icono", "aria-hidden": "true" }, s);
  }

  // --- 1. lo encontrado ------------------------------------------------------------------------

  // `bien`: true pone el ✓, null aún se busca, false no lleva marca.
  const hallado = (id, icono, nombre, dato, bien) => h("li", { class: `bv-hallado${bien === null ? "" : emerge(id)}`, "data-hallado": id },
    dibujo(icono), h("span", { class: "bv-h-texto" }, h("b", {}, nombre), dato ? h("small", {}, dato) : null),
    bien === null ? girando() : bien ? h("span", { class: "bv-bien", role: "img", "aria-label": /*tr*/"Listo" }, "✓") : null);

  const instalados = () => (V.agentes || []).filter((a) => a.instalado);
  const sinMoverse = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Las filas se resuelven de una en una y en orden, aunque el PC las conteste juntas: se ve cómo lo va encontrando.
  function resolver1() {
    if (V.ritmo || V.agentes === null) return;
    const n = instalados().length;
    if (V.resueltas > n || (V.resueltas === n && V.lista === null)) return;
    if (sinMoverse()) { V.resueltas = V.lista === null ? n : n + 1; return; }
    V.resueltas += 1;
    const mia = V;
    V.ritmo = setTimeout(() => { if (V !== mia) return; V.ritmo = 0; pintar(); }, FILA_MS);
  }

  function filaAgente(a) {
    const estado = a.sesion ? /*tr*/"sesión iniciada" : a.sesion === false ? /*tr*/"sin sesión" : /*tr*/"instalado";
    // Sin el nombre del plan: a quien se la instaló otro le hace dudar de quién paga.
    const dato = a.sesion ? /*tr*/"Sesión iniciada" : a.sesion === false ? /*tr*/"Sin sesión" : /*tr*/"Instalado";
    // Fuera de quien programa, «Codex» solo no dice qué es.
    return hallado(a.id, a.id === "claude" ? "terminal" : "codigo", a.nombre, a.id === "codex" ? /*tr*/`De OpenAI · ${estado}` : dato, !!a.sesion);
  }

  function filaProyectos(espera) {
    if (espera) return hallado(/*id*/"proyectos", "carpeta", "Buscando tus proyectos…", "", null);
    if (V.errorLista) return hallado(/*id*/"proyectos", "carpeta", "No he podido buscar tus proyectos", "", false);
    const n = V.lista.length;
    if (!n) return hallado(/*id*/"proyectos", "carpeta", "No veo ningún proyecto", "Elige su carpeta o crea una", false);
    const nombres = V.lista.slice(0, 2).map((p) => p.nombre).join(", ");
    return hallado(/*id*/"proyectos", "carpeta", n === 1 ? "1 proyecto" : /*tr*/`${n} proyectos`, n > 2 ? /*tr*/`${nombres} y ${n - 2} más` : nombres, true);
  }

  // Siempre a mano donde se haya buscado, haya Claude Code o no.
  const loMirado = () => plegado("mirado", "Qué he mirado", "Miro tus carpetas con git y las que has usado con Claude Code o con Codex, el asistente de OpenAI. De ese historial solo saco la carpeta y la fecha: lo que hablaste no se guarda ni se envía. Para saber cuáles son tuyos miro tu nombre y correo de git, sin guardarlos ni enviarlos.");

  function faltaClaude() {
    const c = claude();
    const otraVez = () => mirarAgentes(null, true);
    return [[
      ...titulo(c.instalado ? "Falta iniciar sesión en Claude Code." : "Falta Claude Code.", "Es quien lee tu proyecto y propone tus objetivos."),
      c.instalado ? h("div", { class: "bv-falta" }, h("p", {}, "Escribe esto en una terminal y vuelve aquí:"), h("code", {}, "claude auth login")) : null,
    ], [
      ...(c.instalado ? [boton("Comprobar otra vez", otraVez, { pri: true, f: /*id*/"comprobar" })]
        : [h("a", { class: "bv-boton", href: "https://code.claude.com/docs/en/overview", target: "_blank", rel: "noopener noreferrer" }, "Instalar Claude Code"),
          boton("Ya lo tengo, comprobar", otraVez, { f: /*id*/"comprobar" })]),
      boton("Seguir sin Claude Code", aLaLista, { f: /*id*/"seguir" }),
      nota("Sin él puedo sacar tu marca, pero no los objetivos."),
      loMirado(),
    ]];
  }

  function inicio() {
    const logo = h("img", { class: "bv-app", src: "/static/icon.svg", alt: "Scroll Builder" });
    if (V.sinRespuesta) return [[logo, ...titulo("No puedo mirar tu ordenador."), error(V.sinRespuesta)],
      [boton("Comprobar otra vez", () => { mirarAgentes(null, true); if (V.errorLista) buscar(); }, { pri: true, f: /*id*/"comprobar" })]];
    if (V.agentes !== null && sinClaude()) return faltaClaude();
    const vistos = instalados();
    const c = claude();
    // La última también se ve un momento antes de cambiar el título.
    const buscando = V.agentes === null || V.lista === null || V.resueltas <= vistos.length || !!V.ritmo;
    const hay = !!V.lista && V.lista.length > 0;
    let cabeza;
    if (buscando) cabeza = titulo("Buscando lo que ya tienes…", "Miro en tu ordenador. Son unos segundos.");
    else {
      const texto = !c || !c.sesion ? "Esto es lo que he encontrado." : hay && vistos.every((a) => a.sesion) ? "Ya está todo conectado." : "Claude Code ya está conectado.";
      cabeza = titulo(texto, hay && c && c.sesion ? "He encontrado tu cuenta y tus proyectos en tu ordenador." : hay ? "He encontrado tus proyectos en tu ordenador." : "Ahora dime cuál es tu proyecto.");
    }
    return [[
      logo, ...cabeza,
      h("div", { class: "bv-hallados" }, h("ul", { class: "bv-filas", "aria-label": "Lo que hay en tu ordenador" },
        ...(V.resueltas ? vistos.slice(0, V.resueltas).map(filaAgente) : [hallado("agentes", "terminal", "Buscando tu cuenta…", "", null)]),
        filaProyectos(V.agentes === null || V.lista === null || V.resueltas <= vistos.length))),
      h("p", { class: "bv-oculto", role: "status" }, buscando ? "" : "Búsqueda terminada."),
    ], [
      boton(V.lista && !V.lista.length ? "Elegir o crear carpeta" : "Elegir un proyecto", aLaLista, { pri: true, f: /*id*/"elegir", apagado: buscando }),
      nota("Buscar no envía nada de tus proyectos."),
      loMirado(),
    ]];
  }

  // --- 2. elegir proyecto ----------------------------------------------------------------------

  function hace(iso) {
    const dias = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
    if (!iso || !Number.isFinite(dias)) return "";
    if (dias < 1) return /*tr*/"hoy";
    return dias === 1 ? "ayer" : `hace ${dias} días`;
  }

  // Para buscar: sin mayúsculas ni tildes.
  const llano = (t) => String(t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  const fila = (p, n) => h("li", {},
    h("button", { class: "bv-proyecto", type: "button", "data-f": `proyecto-${n}`, onclick: () => elegir(p) },
      h("span", { class: "bv-p-nombre" }, h("b", {}, p.nombre), h("small", {}, p.corta)),
      h("span", { class: "bv-p-dato" }, hace(p.ultimo))));

  // Cinco por página. Escribir o pasar de página solo cambia las filas y el recuento: el foco y el cursor se quedan.
  function listaPaginada(todas, pintaFila, { nombre, buscar: rotulo, uno, varios, ninguno }) {
    const muchos = todas.length > POR_PAGINA;
    const filas = h("ul", { class: "bv-filas", "aria-label": nombre });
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
      const hay = busco ? todas.filter((p) => llano(p.nombre).includes(busco) || llano(p.corta).includes(busco)) : todas;
      const total = Math.ceil(hay.length / POR_PAGINA);
      V.pagina = Math.max(0, Math.min(V.pagina, total - 1));
      const desde = V.pagina * POR_PAGINA;
      poner(filas, ...hay.slice(desde, desde + POR_PAGINA).map((p, i) => pintaFila(p, i)));
      filas.hidden = !hay.length;
      const texto = !hay.length ? ninguno : hay.length === 1 ? uno : varios(hay.length);
      if (cuantos.textContent !== texto) cuantos.textContent = texto;
      numero.textContent = /*tr*/`${V.pagina + 1} de ${total}`;
      paginas.style.visibility = total ? "" : /*id*/"hidden";
      anterior.setAttribute("aria-disabled", String(V.pagina <= 0));
      siguiente.setAttribute("aria-disabled", String(V.pagina >= total - 1));
    }
    refrescar();
    if (!muchos) return h("div", {}, cuantos, filas);
    const buscador = h("input", { class: nombreSuelto() && !V.filtro ? /*id*/"bv-ruta bv-busca bv-sobra" : /*id*/"bv-ruta bv-busca", type: "search", "aria-label": rotulo, placeholder: rotulo, autocomplete: "off", autocapitalize: "off", spellcheck: "false", "data-f": /*id*/"filtro", value: V.filtro });
    buscador.addEventListener("input", () => { buscador.classList.remove("bv-sobra"); V.filtro = buscador.value; V.pagina = 0; dicha.textContent = ""; refrescar(); });
    return h("div", { class: "bv-lista" }, buscador, cuantos, h("div", { class: "bv-hoja" }, filas), paginas, dicha);
  }

  const listaProyectos = () => listaPaginada(V.lista, fila, {
    nombre: "Tus proyectos", buscar: "Buscar por nombre o carpeta", uno: "1 proyecto",
    varios: (n) => /*tr*/`${n} proyectos`, ninguno: "Ningún proyecto coincide con lo que buscas.",
  });

  // Pulsar una carpeta la elige. La que no se puede elegir (guarda algo protegido) solo se abre.
  const filaCarpeta = (c, n) => {
    const tal = () => (c.elegible ? elegir(c) : abrirCarpeta(c.ruta));
    return h("li", { class: "bv-dos" },
      h("button", { class: "bv-proyecto bv-fila-carpeta", type: "button", "data-f": `carpeta-${n}`, onclick: tal },
        dibujo(/*id*/"carpeta"),
        h("span", { class: "bv-p-nombre" }, h("b", {}, c.nombre), c.scope ? h("small", {}, "Ya es un proyecto") : null)),
      c.dentro ? h("button", { class: "bv-enlace bv-dentro", type: "button", "data-f": `dentro-${n}`, "aria-label": /*tr*/`Ver dentro de ${c.nombre}`, onclick: () => abrirCarpeta(c.ruta) }, "Ver dentro ›") : null);
  };

  // El nombre escrito sin decir dónde está, tras pedirlo: el botón principal pasa a crearlo.
  const nombreSuelto = () => (V.errorRuta && V.ruta.trim() && !/[\/\\~]/.test(V.ruta) ? V.ruta.trim() : "");

  // Para quien prefiere escribirla. Un nombre suelto no es una ruta: se ofrece crear la carpeta.
  function escribirRuta() {
    const caja = h("input", { class: "bv-ruta", type: "text", placeholder: "~/proyectos/mi-web", "aria-label": "Dónde está la carpeta", autocomplete: "off", autocapitalize: "off", spellcheck: "false", "data-f": /*id*/"ruta", value: V.ruta });
    caja.addEventListener("keydown", (ev) => { if (ev.key === "Enter") otraCarpeta(caja.value); });
    // Un solo botón, el de abajo, que dice lo que hará con lo escrito. Un nombre suelto no es un fallo de la persona.
    const ayuda = h("p", { class: "bv-nota", role: "status" }, "¿Es nueva? Créala abajo. Si ya la tienes, elígela en la lista.");
    const fallo = error(V.errorRuta);
    const d = h("details", { class: "bv-otra", open: V.abiertos.has("otra") }, h("summary", { "data-f": /*id*/"otra" }, "¿No ves tu carpeta?"),
      h("div", { class: "bv-carpeta" }, caja, ayuda, fallo));
    const ajustar = () => { const suelto = !!nombreSuelto(); ayuda.hidden = !suelto; if (fallo) fallo.hidden = suelto || !V.errorRuta; d.classList.toggle(/*id*/"bv-suelto", suelto); };
    ajustar();
    // Quien escribe la tiene abierta: el aviso de «toggle» puede llegar después de la primera letra.
    caja.addEventListener("input", () => {
      const era = !!nombreSuelto();
      V.ruta = caja.value;
      if (!era || !nombreSuelto()) V.errorRuta = ""; // el aviso era de lo de antes: corregir no lo trae en rojo
      V.abiertos.add("otra"); ajustar(); ponerPrincipal();
    });
    d.addEventListener("toggle", () => {
      if (!V) return;
      if (!d.open) { V.abiertos.delete("otra"); ponerPrincipal(); return; }
      // Un repintado la vuelve a abrir solo: la vista se mueve únicamente cuando la abre la persona.
      if (!V.abiertos.has("otra")) { V.abiertos.add("otra"); ponerPrincipal(); verRuta(); }
    });
    return d;
  }

  function explorador() {
    const c = V.carpeta;
    if (!c) {
      return [V.errorCarpeta ? error(V.errorCarpeta) : h("p", { role: "status", class: "bv-buscando" }, girando(), "Mirando tus carpetas…"),
        V.errorCarpeta ? boton("Volver a probar", () => abrirCarpeta(null), { f: /*id*/"mirar" }) : null, escribirRuta()];
    }
    const lugar = c.arriba === null ? null : h("div", { class: "bv-lugar" },
      boton(/*tr*/"‹ Subir", () => abrirCarpeta(c.arriba), { f: /*id*/"subir" }),
      h("span", { class: "bv-camino" }, c.corta),
      c.elegible ? boton("Usar esta", () => elegir(c), { f: /*id*/"usar-esta" }) : null);
    return [
      error(V.errorCarpeta),
      lugar,
      c.carpetas.length ? listaPaginada(c.carpetas, filaCarpeta, {
        nombre: "Tus carpetas", buscar: "Buscar una carpeta", uno: /*tr*/"1 carpeta",
        varios: (n) => /*tr*/`${n} carpetas`, ninguno: "Ninguna carpeta coincide con lo que buscas.",
      }) : nota("Aquí no hay más carpetas."),
      c.hay_mas ? nota("Hay más carpetas de las que enseño: si falta la tuya, escribe dónde está.") : null,
      escribirRuta(),
    ];
  }

  // El botón principal sigue a lo escrito: una ruta se usa, un nombre se crea.
  function botonCrear() {
    if (!V.ctx.puedeAnadir) return null;
    const escrito = V.abiertos.has("otra") ? V.ruta.trim() : "";
    if (/[\/\\~]/.test(escrito)) return boton("Usar esta carpeta", () => otraCarpeta(V.ruta), { pri: true, apagado: V.ocupado, f: /*id*/"usar" });
    return escrito ? boton(/*tr*/`Crear la carpeta «${escrito}»`, () => aNombrar(escrito), { pri: true, f: /*id*/"crear-suelto" })
      : boton("Crear una carpeta nueva", () => aNombrar(""), { pri: true, apagado: !V.carpeta, f: /*id*/"nueva" });
  }
  function ponerPrincipal() {
    const viejo = V.pie.querySelector(".bv-boton"), nuevo = botonCrear();
    if (viejo && nuevo) viejo.replaceWith(nuevo);
  }
  const seguirCon = () => (V.analisis ? boton(/*tr*/`Seguir con ${V.elegido.nombre}`, continuar, { f: /*id*/"continuar" }) : null);
  // Dentro de una carpeta, su línea («‹ Subir · ruta») ocupa el sitio de la frase.
  const dondeEsta = () => titulo("¿Dónde está tu proyecto?", V.carpeta && V.carpeta.arriba !== null ? "" : "Elige su carpeta o crea una nueva.");

  function proyectos() {
    const vacia = !!V.lista && !V.lista.length;
    let lista;
    if (V.lista === null) lista = h("p", { role: "status", class: "bv-buscando" }, girando(), "Buscando en tu ordenador… (unos segundos)");
    else if (vacia) lista = null;
    else lista = listaProyectos();
    return [[
      ...(vacia ? dondeEsta() : titulo("Selecciona 1 proyecto", V.lista ? "Primero los tuyos, del más reciente al más antiguo." : null)),
      error(V.errorLista),
      lista,
      V.incompleto ? nota("No me ha dado tiempo a mirar todo: si falta, búscalo en tus carpetas.") : null,
      ...(vacia && V.ctx.puedeAnadir ? explorador() : []),
      !vacia && V.ctx.puedeAnadir ? boton("Otra carpeta o una nueva…", aCarpetas, { f: /*id*/"carpetas" }) : null,
    ], [
      vacia ? botonCrear() : null,
      V.errorLista ? boton("Buscar otra vez", buscar, { f: /*id*/"buscar" }) : null,
      seguirCon(),
    ]];
  }

  function carpetas() {
    return [[...dondeEsta(), ...explorador()], [botonCrear(), seguirCon()]];
  }

  function nueva() {
    const caja = h("input", { class: "bv-ruta", type: "text", maxlength: "60", "aria-label": "Nombre de la carpeta", placeholder: "Nombre de tu proyecto", autocomplete: "off", "data-f": /*id*/"nombre", value: V.nombreNuevo });
    caja.addEventListener("input", () => {
      V.nombreNuevo = caja.value;
      if (V.error) { V.error = ""; V.cuerpo.querySelector(".bv-error").remove(); } // era del nombre anterior
    });
    caja.addEventListener("keydown", (ev) => { if (ev.key === "Enter") crear(); });
    const donde = V.carpeta && V.carpeta.arriba !== null ? V.carpeta.corta : null;
    return [[
      ...titulo("Ponle un nombre", donde ? /*tr*/`Creo una carpeta vacía en ${donde}.` : "Creo una carpeta vacía en tu carpeta personal."),
      caja,
      error(),
    ], [boton(V.ocupado ? "Creando…" : "Crear carpeta", crear, { pri: true, apagado: V.ocupado, f: /*id*/"crear" })]];
  }

  // --- 3. el permiso ---------------------------------------------------------------------------

  // Lo que cuesta, sin nombrar el plan y sin afirmar lo que no se sabe: con una suscripción va incluido; con clave de API,
  // Bedrock o Vertex se paga; Enterprise y lo que el PC no reconoce dependen de su contrato.
  function coste() {
    const c = claude();
    const frase = c && c.porUso ? "Esto sí se paga: se cobra cada uso. Scroll Builder no cobra nada."
      : c && c.plan && c.plan !== "Enterprise" ? "Va incluido en tu suscripción a Claude. Scroll Builder no cobra nada."
      : "Puede que se pague: depende de cómo esté contratado tu Claude. Scroll Builder no cobra nada.";
    return h("p", { class: "bv-legal" }, frase);
  }

  // Vacía no hay nada que leer: se dice lo único que sale, sin el aviso de código y claves.
  function avisoVacia() {
    const e = V.elegido;
    return [[
      ...titulo(/*tr*/`¿Te propongo objetivos para ${e.nombre}?`),
      h("p", { class: "bv-camino" }, e.corta),
      h("p", { class: "bv-legal" }, sinClaude() ? "La carpeta está vacía. Para proponerte una marca y objetivos necesito Claude Code: cuando lo tengas, solo le enviaré su nombre, con tu cuenta." : "La carpeta está vacía: no hay nada que leer. Solo envío su nombre a Claude (Anthropic), con tu cuenta."),
      coste(),
      error(),
    ], [boton(V.ocupado ? "Empezando…" : sinClaude() ? "Continuar" : "Proponer objetivos", analizar, { pri: true, apagado: V.ocupado, f: /*id*/"analizar" })]];
  }

  function aviso() {
    const e = V.elegido;
    if (e.vacia && !e.llena) return avisoVacia();
    // Solo pulsar aquí da el permiso entero: con «Atrás», «Volver a analizar» trae otra vez a esta pantalla.
    const aceptar = () => { e.vacia = false; analizar(); };
    return [[
      ...titulo(/*tr*/`¿Analizo ${e.nombre}?`),
      h("p", { class: "bv-camino" }, e.corta),
      h("p", { class: "bv-legal" }, "Envío partes de este proyecto, también trozos de código, a Claude (Anthropic), con tu cuenta. Intento tachar claves y correos, pero puedo fallar. Si es de tu trabajo o tiene datos de otras personas, comprueba antes que puedes."),
      coste(),
      plegado("envio", "Qué se envía y qué no", "Envío el README, la descripción, los últimos commits, nombres de ficheros, trozos de código y los objetivos que ya aceptaste. Dejo fuera .env, ficheros con pinta de claves y lo que git ignora."),
      sinClaude() ? nota("Sin Claude Code solo sacaré tu marca: los objetivos, cuando lo tengas.") : null,
      error(),
    ], [boton(V.ocupado ? "Empezando…" : "Analizar", aceptar, { pri: true, apagado: V.ocupado, f: /*id*/"analizar" })]];
  }

  // --- 4. leyendo ------------------------------------------------------------------------------

  const TARDA = "Suele tardar menos de un minuto. Si recargas, sigue donde estaba.";
  const espera = () => h("p", { class: "bv-nota", role: "status" }, V.sinRed || TARDA);

  function leyendo() {
    const marca = paso("marca");
    return [[
      girando(),
      ...titulo(/*tr*/`Leyendo ${V.elegido.nombre}…`, (marca && marca.texto) || "Un momento…"),
      V.analisis && V.analisis.descripcion ? h("p", { class: "bv-que" }, V.analisis.descripcion) : null,
    ], [espera()]];
  }

  // --- 5. la marca -----------------------------------------------------------------------------

  const coloresDe = (m) => (m.colores || []).filter((c) => /^#[0-9a-f]{6}$/i.test(c));

  const SIN_LOGO = /*id*/"ninguno";

  // Sin logo, la inicial sobre su color, en blanco o en negro según se lea mejor.
  function logoDe(m) {
    const logo = /^\/api\/bienvenida\/logo\//.test(m.logo || "") ? m.logo : "";
    if (logo) return h("img", { class: `bv-logo${V && emerge(logo) ? " bv-aparece" : ""}`, src: logo, alt: "" });
    const n = h("span", { class: "bv-logo bv-inicial", "aria-hidden": "true" }, Array.from(m.nombre || "?")[0].toUpperCase());
    const c = coloresDe(m)[0];
    if (c) {
      const [r, g, b] = [1, 3, 5].map((i) => (parseInt(c.slice(i, i + 2), 16) / 255) ** 2.2);
      n.style.background = c;
      n.style.color = 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 ? "#000" : "#fff";
    }
    return n;
  }

  async function otroLogo(m) {
    const mia = V, e = V.elegido;
    clearTimeout(V.reloj);
    V.pedido += 1;
    V.error = "";
    V.logoViejo = m.logo || SIN_LOGO;
    V.analisis = { ...V.analisis, dibujando: true };
    pintar();
    try {
      const a = await api(`/api/bienvenida/logo/${encodeURIComponent(e.scope)}`, { metodo: "POST", cuerpo: {} });
      if (V !== mia || V.elegido !== e) return;
      V.analisis = a;
    } catch (err) {
      if (V !== mia || V.elegido !== e) return;
      V.analisis = { ...V.analisis, dibujando: false };
      V.logoViejo = "";
      V.error = err && err.status === 0 ? "Sin conexión con tu ordenador." : frase(err); // corta: va en la línea del logo
    }
    pintar();
    seguir();
  }

  // Una sola línea, siempre la misma, si el logo no es el del proyecto: al llegar el dibujo no se mueve nada.
  function delLogo(m) {
    if (m.logo && !m.dibujado) return m.origen === "propuesta" ? h("p", { class: "bv-nota bv-dibujo" }, "Marca propuesta por Claude") : null;
    const deQuien = m.origen === "propuesta" ? "Marca propuesta por Claude" : m.logo ? "Logo dibujado por Claude" : null;
    const pedir = dibujando() ? (m.logo ? "Dibujando otro…" : "Dibujando un logo…") : m.logo ? "Otro logo" : "Dibujar un logo";
    return h("div", { class: "bv-nota bv-dibujo" },
      h("span", { role: "status" }, V.error || deQuien),
      sinClaude() ? null : boton(pedir, () => otroLogo(m), { f: /*id*/"otro-logo", apagado: dibujando() }));
  }

  function marca() {
    const m = piezas("marca")[0].marca;
    const que = paso("que_es");
    const queEs = que && que.estado === "listo" ? que.texto : V.analisis.descripcion;
    return [[
      logoDe(m),
      delLogo(m),
      ...titulo(m.nombre),
      queEs ? h("p", { class: "bv-que" }, queEs) : null,
      h("ul", { class: "bv-colores", "aria-label": "Colores" }, ...coloresDe(m).map((c) => {
        const punto = h("span", { class: "bv-color", role: "img", title: c, "aria-label": c });
        punto.style.background = c;
        return h("li", {}, punto);
      })),
    ], [
      boton(V.analisis.estado === "fallo" ? "Continuar" : "Ver mis objetivos", () => aEtapa(/*id*/"objetivos"), { pri: true, f: /*id*/"objetivos" }),
      enCurso() ? h("p", { class: "bv-nota", role: "status" }, V.sinRed || "Los estoy preparando.") : null,
    ]];
  }

  // --- 6. los objetivos ------------------------------------------------------------------------

  const HORIZONTE = { mes: "Este mes", semana: "Esta semana" };

  function filaObjetivo(o, i) {
    const hecho = o.estado === "aceptada";
    const casilla = h("input", { type: "checkbox", "aria-labelledby": `bv-t-${o.id}`, "data-f": `casilla-${o.id}`, disabled: hecho || V.ocupado });
    casilla.checked = hecho || marcado(o);
    casilla.addEventListener("change", () => { V.marcas.set(o.id, casilla.checked); pintar(); });
    let medio;
    if (V.cambiando === o.id) {
      const caja = h("input", { class: "bv-ruta", type: "text", maxlength: "120", "aria-label": "Título del objetivo", "data-f": /*id*/"titulo", value: V.texto });
      caja.addEventListener("input", () => { V.texto = caja.value; });
      caja.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") cambiarTitulo(o);
        else if (ev.key === "Escape") { V.cambiando = null; pintar(); }
      });
      medio = h("div", { class: "bv-o-texto" }, caja, h("span", { class: "bv-o-pie" },
        boton("Guardar", () => cambiarTitulo(o), { f: /*id*/"guardar" }), boton("Dejarlo como estaba", () => { V.cambiando = null; pintar(); })));
    } else {
      const abierto = V.abiertos.has(o.id);
      medio = h("div", { class: "bv-o-texto" }, h("b", { id: `bv-t-${o.id}` }, o.titulo),
        o.porque ? h("span", { class: "bv-porque" }, o.porque) : null,
        h("span", { class: "bv-o-pie" }, h("small", {}, HORIZONTE[o.horizonte] || ""),
          hecho ? null : h("button", { class: "bv-enlace", type: "button", "aria-label": `Cambiar: ${o.titulo}`, "data-f": `cambiar-${o.id}`, disabled: V.ocupado, onclick: () => {
            V.cambiando = o.id;
            V.texto = o.titulo;
            pintar();
            const caja = V.nodo.querySelector('[data-f="titulo"]');
            if (caja) caja.focus();
          } }, "Cambiar"),
          // En el móvil el motivo se abre al pedirlo.
          o.porque ? h("button", { class: "bv-enlace bv-ver", type: "button", "aria-expanded": String(abierto), "data-f": `ver-${o.id}`, onclick: () => {
            if (abierto) V.abiertos.delete(o.id); else V.abiertos.add(o.id);
            pintar();
          } }, abierto ? "Ver menos" : "Ver por qué") : null));
    }
    const fila = h("li", { class: `bv-objetivo${casilla.checked ? "" : /*id*/" sin"}${V.abiertos.has(o.id) ? /*id*/" abierto" : ""}${emerge(o.id)}` },
      h("label", { class: "bv-casilla" }, casilla), medio);
    fila.style.animationDelay = `${i * 80}ms`;
    return fila;
  }

  function textoBoton() {
    const todos = propuestos();
    const si = todos.filter(marcado).length, no = todos.length - si;
    if (!todos.length) return "Abrir mi Feed";
    if (!no) return si === 1 ? "Aceptar el objetivo y abrir mi Feed" : `Aceptar los ${si} y abrir mi Feed`;
    if (!si) return no === 1 ? "Descartarlo y abrir mi Feed" : `Descartar los ${no} y abrir mi Feed`;
    return `Aceptar ${si} y descartar ${no}`;
  }

  function objetivosFallo() {
    const conMarca = !!piezas("marca").length;
    const sinInstalar = !!claude() && !claude().instalado;
    const otraVez = sinClaude() && conMarca;
    return [[
      ...titulo(conMarca ? "Tengo tu marca. Faltan los objetivos." : "No he podido analizarlo."),
      error(sinInstalar ? "Falta Claude Code, que propone tus objetivos. Cuando lo tengas, vuelve a analizar." : V.analisis.error || ""),
      sinClaude() && !sinInstalar ? nota("Los objetivos los propone Claude Code. Cuando lo tengas con la sesión iniciada, vuelve a analizar.") : null,
      error(),
    ], [
      boton(otraVez ? "Abrir mi Feed" : "Volver a analizar", otraVez ? () => terminar("hecha") : analizar, { pri: true, apagado: V.ocupado, f: /*id*/"primero" }),
      boton(otraVez ? "Volver a analizar" : "Abrir mi Feed", otraVez ? analizar : () => terminar("hecha"), { apagado: V.ocupado, f: /*id*/"segundo" }),
    ]];
  }

  function objetivos() {
    if (enCurso()) return [[
      girando(), ...titulo("Pensando tus objetivos…", "Leo tu proyecto y busco por dónde seguir."),
    ], [espera()]];
    if (!acabado()) return objetivosFallo();
    const lista = piezas(/*id*/"objetivo").filter((o) => o.estado !== /*id*/"descartada");
    const falta = paso("falta"), tenia = V.analisis.tenia;
    if (!lista.length) return [[...titulo("Sin objetivos nuevos.", (paso(/*id*/"objetivos") || {}).texto), error()],
      [boton("Abrir mi Feed", aceptar, { pri: true, apagado: V.ocupado, f: /*id*/"aceptar" })]];
    return [[
      ...titulo(lista.length === 3 ? "Tres objetivos para empezar." : "Tus objetivos para empezar.",
        tenia === 1 ? "Los propone Claude y se suman al que ya tenías." : tenia > 1 ? `Los propone Claude y se suman a los ${tenia} que ya tenías.` : "Los propone Claude. Quita o cambia los que no te encajen."),
      h("ol", { class: "bv-filas bv-objetivos" }, ...lista.map(filaObjetivo)),
      falta && falta.estado === "listo" && falta.texto ? plegado("falta", "Qué le falta a tu proyecto", falta.texto) : null,
      error(),
    ], [
      boton(V.ocupado ? "Guardando…" : textoBoton(), aceptar, { pri: true, apagado: V.ocupado || V.cambiando !== null, f: /*id*/"aceptar" }),
      nota("No he cambiado nada en tus archivos."),
    ]];
  }

  function obra() {
    if (!V.analisis && V.mudo) return [[...titulo(NO_CONTESTA)], [boton("Reintentar", () => retomar(V.elegido.scope), { pri: true, f: /*id*/"reintentar" })]];
    if (!V.analisis) return [[girando(), ...titulo("Un momento…"), error(V.sinRed)], []];
    if (V.etapa === /*id*/"marca" && piezas("marca").length) return marca();
    return V.etapa === "leyendo" ? leyendo() : objetivos();
  }

  // --- lo que queda en el Feed -----------------------------------------------------------------

  let F = null; // {scope, piezas, guardados, enlaces, nodo, vigia, reloj, version}

  async function prepararFeed(scope) {
    if (!scope || F) return;
    F = { scope, piezas: [], guardados: 0, enlaces: "", ocupado: false, error: "", nodo: h("div", { class: "bv-posts" }), vigia: null, reloj: 0, version: 0 };
    try {
      const r = await api(`/api/bienvenida?scope=${encodeURIComponent(scope)}`);
      ponerPiezas(r.analisis);
    } catch (_) { F = null; }
    if (F && !releyendo) { releyendo = true; window.BandejaExt.alCambiarVista(releerPaso); }
  }

  // Quien pide algo en el chat ya no está en su «primer paso»: al volver de otra vista se mira si sigue.
  let releyendo = false;
  async function releerPaso() {
    if (!F || F.ocupado || !F.piezas.some((p) => p.tipo === /*id*/"primer_paso")) return;
    const version = F.version;
    try {
      const r = await api(`/api/bienvenida?scope=${encodeURIComponent(F.scope)}`);
      if (F.version === version && !F.ocupado) ponerPiezas(r.analisis);
    } catch (_) { /* se mira al siguiente cambio de vista */ }
  }

  // El logo que Claude aún dibuja cuando se llega al Feed: se pregunta hasta que acaba y solo se cambia el dibujo, para
  // no quitar el foco ni mover nada. `version`: lo que contesta después de decidir un post ya no vale.
  function esperarLogo(analisis) {
    clearTimeout(F.reloj);
    if (!analisis || !analisis.dibujando || !F.piezas.some((p) => p.tipo === /*id*/"marca")) return;
    const version = F.version;
    F.reloj = setTimeout(async () => {
      let a = null;
      try { a = (await api(`/api/bienvenida?scope=${encodeURIComponent(F.scope)}`)).analisis; } catch (_) { /* se vuelve a preguntar */ }
      if (F.version !== version) return;
      if (!a || a.dibujando || F.ocupado) return esperarLogo(analisis);
      const p = F.piezas.find((x) => x.tipo === /*id*/"marca");
      const nueva = ((a.piezas) || []).find((x) => x.id === p.id);
      if (!nueva || nueva.marca.logo === p.marca.logo) return;
      p.marca = nueva.marca;
      const viejo = F.nodo.querySelector('[data-post="marca"] .bv-logo');
      if (viejo) viejo.replaceWith(logoDe(p.marca));
    }, CONSULTA_MS);
  }

  function ponerPiezas(analisis) {
    F.version += 1;
    clearTimeout(F.reloj);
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
    esperarLogo(analisis);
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
