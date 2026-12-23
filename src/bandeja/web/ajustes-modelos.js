"use strict";
// Vista «Ajustes»: las pestañas (Modelos, Voz y las que añada una extensión) y el bloque «Modelos».
// Modelos es una sola caja: por tarea, con qué corre (principal) y a qué pasa si se agota (secundaria).
// Arriba se elige la suscripción para todas a la vez. Se guarda solo. Componente en DESIGN.md §5
// («Principal y secundaria»). Todo texto con textContent (CSP). El nodo es persistente.
(function () {
  const { api, h, poner, hace } = window.SBN;
  const S = { datos: null, catalogo: null, error: "", guardando: false, aviso: null, todos: false, ligeras: false, cuando: 0 };
  // Las que se tocan poco van plegadas en «Tareas pequeñas».
  const LIGERAS = ["codigo_ligero", "investigacion_ligera", "resumen"];
  const ORDEN = ["codigo", "conversacion", "investigacion_intensiva", "supervision"];
  const CORTOS = { codigo: "Código", conversacion: "Conversación", investigacion_intensiva: "Investigación", supervision: "Revisión", codigo_ligero: "Arreglos cortos", investigacion_ligera: "Consultas", resumen: "Resúmenes" };

  const nodo = h("div", { class: "aj" });
  const bloque = h("section", { class: "mo", "aria-label": "Modelos" });
  // Los bloques que una extensión añade a Ajustes (`BandejaExt.seccion("ajustes", {id, montar, sitio?})`):
  // los de `sitio: "lado"` van al lado de los modelos (vacío no se ve ni ocupa); el resto, debajo.
  const lado = h("aside", { class: "aj-uso aj-lado", "aria-label": "Más ajustes" });
  const debajo = h("div", { class: "aj-ext" });
  const plegados = h("div", { class: "mo-plegados" });
  const cambiosHechos = h("div", {});
  if (window.SBPareto) plegados.append(window.SBPareto.plegado({ grafico: "codigo" })); // calidad y precio (pareto.js)
  plegados.append(cambiosHechos);

  // Idioma de la app (ADR-045): el servidor lo guarda en su config y sirve la web traducida.
  const falloIdioma = h("p", { class: "mo-nota", role: "alert" });
  async function cambiarIdioma(id) {
    try {
      await api("/api/idioma", { metodo: "POST", cuerpo: { idioma: id } });
      location.reload();
    } catch (e) { falloIdioma.textContent = (e && e.message) || "No se pudo cambiar el idioma."; }
  }
  const actual = document.documentElement.lang === "en" ? "en" : "es";
  const botonIdioma = (id, texto) => h("button", { class: `btn sm${id === actual ? " pri" : ""}`, type: "button", lang: id, "aria-pressed": String(id === actual), onclick: () => { if (id !== actual) cambiarIdioma(id); } }, texto);
  const idioma = h("section", { class: "mo aj-idioma", "aria-label": "Idioma" },
    h("h2", {}, "Idioma"), h("div", { class: "acts" }, botonIdioma("es", "Español"), botonIdioma("en", "English")), falloIdioma);
  nodo.append(h("div", { class: "aj-cols" }, h("div", { class: "mo-col" }, bloque, plegados, idioma), lado), debajo);
  if (window.SBN.secciones) {
    window.SBN.secciones("ajustes", lado, {}, true, (d) => d.sitio === "lado");
    window.SBN.secciones("ajustes", debajo, {}, true, (d) => d.sitio !== "lado");
  }

  // --- qué hay y qué se ha elegido ----------------------------------------------------------------------

  const CLAUDE = "claude";
  const provDe = (ref) => (ref && ref.includes("/") ? ref.split("/")[0] : CLAUDE);
  const fuera = () => (S.catalogo || []).filter((g) => g.id !== CLAUDE && g.modelos.length);
  const grupo = (id) => (S.catalogo || []).find((g) => g.id === id);
  const local = (id) => { const g = grupo(id); return g ? g.acceso === "local" : id === "atomic" || id === "ollama"; };
  const nombreProv = (id) => (id === CLAUDE ? "Claude" : (grupo(id) || {}).nombre || id);
  // Codex no vale en lo que tiene que entregar (commit, internet o tablero).
  const cabe = (prov, t) => prov !== "codex" || (S.datos.codexTipos || []).includes(t);
  const tipos = () => S.datos.tipos.map((t) => t.id);
  const par = (t) => S.datos.orden[t];
  function nombre(ref) {
    if (provDe(ref) === CLAUDE) return (S.datos.modelos.find((m) => m.id === ref) || {}).nombre || ref;
    const m = ((grupo(provDe(ref)) || {}).modelos || []).find((x) => x.ref === ref);
    return m ? visto(m) : ref.split("/").slice(1).join("/");
  }
  // Cerrado, el desplegable no enseña el grupo: «Modelo por defecto» solo no dice de quién es.
  const visto = (m) => (m.ref === "codex/default" ? "Codex" : m.nombre);
  // El modelo de una suscripción para una tarea: en Claude, el que ya tenía; fuera, el mejor de su lista.
  function modeloDe(prov, t) {
    const suyo = par(t).find((r) => r && provDe(r) === prov);
    if (suyo) return suyo;
    return prov === CLAUDE ? S.datos.porDefecto[t] : ((grupo(prov) || {}).destacados || [])[0] || null;
  }
  // Un par siempre válido: Claude no se respalda a sí mismo y lo local no pasa solo a Claude.
  function valido(principal, segunda) {
    const p = provDe(principal);
    if (segunda === principal) segunda = null;
    if (segunda && provDe(segunda) === CLAUDE && (p === CLAUDE || local(p))) segunda = null;
    return [principal, segunda];
  }
  function conPrincipal(t, ref) {
    const [antes, segunda] = par(t);
    const p = provDe(ref);
    if (local(p) && !local(provDe(antes))) return [ref, null]; // lo de tu equipo no sale sin pedirlo
    if (ref === segunda) return valido(ref, antes); // se intercambian
    // Fuera de Claude (y de tu equipo) siempre hay respaldo: el Claude que tenía la tarea.
    if (p !== CLAUDE && !local(p) && !segunda) return [ref, S.datos.porDefecto[t]];
    return valido(ref, segunda);
  }

  // --- guardar (solo, al elegir) ------------------------------------------------------------------------

  async function mandar(cuerpo, aviso) {
    if (S.guardando) return;
    S.guardando = true; S.aviso = null; pintar();
    try {
      S.datos = await api("/api/modelos", { metodo: "PUT", cuerpo: { if_version: S.datos.version, ...cuerpo } });
      S.aviso = aviso;
    } catch (e) {
      const texto = e.status === 409 ? "Se cambió en otra pestaña: ya ves lo último. Vuelve a elegir."
        : e.status === 0 ? "Sin conexión con el PC: no se guardó." : e.message || "No se pudo guardar.";
      if (e.status === 409) await cargarUna();
      S.aviso = { texto, tono: "mal" };
    } finally { S.guardando = false; pintar(); }
  }
  function cambiar(nuevo, sinDeshacer) {
    const orden = {}, antes = {};
    for (const [t, p] of Object.entries(nuevo)) {
      if (p[0] === par(t)[0] && p[1] === par(t)[1]) continue;
      orden[t] = p; antes[t] = par(t);
    }
    if (!Object.keys(orden).length) return pintar();
    return mandar({ orden }, { texto: "Guardado.", tono: "ok", deshacer: sinDeshacer ? null : antes });
  }

  // --- los desplegables ---------------------------------------------------------------------------------

  const op = (valor, texto, elegido) => h("option", { value: valor, selected: elegido ? "" : null }, texto);
  function desplegable(etiqueta, clave, hijos, alElegir) {
    const s = h("select", { class: "mo-sel", "aria-label": etiqueta, "data-clave": clave, disabled: S.guardando ? "" : null }, ...hijos);
    s.addEventListener("change", () => {
      if (s.value === "__mas") { S.todos = true; pintar(); return enfocar(clave); }
      if (s.value === "__conectar") { pintar(); return window.SBT && window.SBT.setView("integraciones"); }
      return Promise.resolve(alElegir(s.value)).then(() => enfocar(clave));
    });
    return s;
  }
  const enfocar = (clave) => { const s = bloque.querySelector(`[data-clave="${clave}"]`); if (s) s.focus(); };

  function modelosPara(t, rol) {
    const [principal, segunda] = par(t), actual = rol ? segunda : principal, p = provDe(principal);
    const out = [];
    const sinClaude = rol && (p === CLAUDE || local(p)); // no serviría de respaldo
    if (rol && (p === CLAUDE || local(p))) out.push(op("", p === CLAUDE ? "Esperar" : "Avisarme", !segunda));
    if (!sinClaude) out.push(h("optgroup", { label: "Claude" }, ...S.datos.modelos.map((m) => op(m.id, m.nombre, m.id === actual))));
    let ocultos = false;
    for (const g of fuera()) {
      const lista = g.modelos.filter((m) => (S.todos || g.destacados.includes(m.ref) || m.ref === actual) && !(rol && m.ref === principal));
      ocultos = ocultos || (!S.todos && g.modelos.length > g.destacados.length);
      const no = !cabe(g.id, t);
      if (lista.length) out.push(h("optgroup", { label: no ? "Codex: aquí no (sin commits ni internet)" : g.nombre, disabled: no ? "" : null }, ...lista.map((m) => op(m.ref, visto(m), m.ref === actual))));
    }
    // Lo elegido no sale en ninguna lista (apagado o aún cargando): se ve igual.
    if (actual && provDe(actual) !== CLAUDE && !((grupo(provDe(actual)) || {}).modelos || []).some((m) => m.ref === actual)) out.push(op(actual, nombre(actual), true));
    if (ocultos) out.push(op("__mas", "Ver más modelos…"));
    if (S.catalogo && !fuera().length) out.push(op("__conectar", "Conectar otra suscripción…"));
    return out;
  }

  function fila(t) {
    const info = S.datos.tipos.find((x) => x.id === t), corto = CORTOS[t] || info.nombre;
    return h("div", { class: "mo-fila", "data-tipo": t },
      h("span", { class: "mo-nom", title: info.ayuda }, corto),
      desplegable(/*tr*/`${corto}: principal`, `${t}-0`, modelosPara(t, 0), (v) => cambiar({ [t]: conPrincipal(t, v) })),
      desplegable(`${corto}: si se agota`, `${t}-1`, modelosPara(t, 1), (v) => cambiar({ [t]: valido(par(t)[0], v || null) })));
  }

  // La suscripción de todas las tareas a la vez; si no coinciden, «Según la tarea».
  function general() {
    const comun = (rol) => { const v = new Set(tipos().map((t) => (par(t)[rol] ? provDe(par(t)[rol]) : ""))); return v.size === 1 ? [...v][0] : null; };
    const p = comun(0), s = comun(1);
    const mixta = (v) => (v === null ? [h("option", { value: "__mixta", selected: "", disabled: "" }, "Según la tarea")] : []);
    const provs = [CLAUDE, ...fuera().map((g) => g.id)];
    for (const x of [p, s]) if (x && !provs.includes(x)) provs.push(x);
    const todas = (v, f) => cambiar(Object.fromEntries(tipos().filter((t) => cabe(v, t)).map((t) => [t, f(t)])));
    const comoSale = (x) => (x === "codex" ? "Codex (solo conversación y resúmenes)" : nombreProv(x));
    const segundas = provs.filter((x) => x === s || (x !== p && !(x === CLAUDE && p && local(p))));
    const puedeNada = p === null || p === CLAUDE || local(p);
    return h("div", { class: "mo-general" },
      h("label", {}, h("span", {}, "Principal"),
        desplegable("Suscripción principal para todo", "todo-0", [...mixta(p), ...provs.map((x) => op(x, comoSale(x), x === p))],
          (v) => todas(v, (t) => conPrincipal(t, modeloDe(v, t))))),
      h("label", {}, h("span", {}, "Si se agota, pasa a"),
        desplegable("Suscripción secundaria para todo", "todo-1", [...mixta(s), ...(puedeNada ? [op("", p && local(p) ? "Avisarme" : "Esperar", s === "")] : []), ...segundas.map((x) => op(x, comoSale(x), x === s)),
          ...(S.catalogo && !fuera().length ? [op("__conectar", "Conectar otra…")] : [])],
          (v) => todas(v, (t) => valido(par(t)[0], v ? modeloDe(v, t) : null)))));
  }

  function ligeras() {
    const suyas = LIGERAS.filter((t) => S.datos.orden[t]);
    const d = h("details", { class: "mo-ligeras", open: S.ligeras ? "" : null },
      h("summary", {}, h("span", { class: "mo-nom" }, "Tareas pequeñas"),
        h("small", {}, [...new Set(suyas.map((t) => nombre(par(t)[0])))].join(", "))),
      ...suyas.map(fila));
    d.addEventListener("toggle", () => { S.ligeras = d.open; });
    return d;
  }

  function pie() {
    const a = S.aviso, rec = Object.fromEntries(tipos().map((t) => [t, [S.datos.propuesta[t], null]]));
    const igual = tipos().every((t) => par(t)[0] === rec[t][0] && !par(t)[1]);
    return h("div", { class: "mo-pie" },
      h("span", { class: a ? a.tono : "", role: "status", "aria-live": "polite" }, S.guardando ? "Guardando…" : a ? a.texto : "Se guarda solo. Vale para las conversaciones nuevas."),
      a && a.deshacer ? h("button", { class: "mo-enlace", type: "button", onclick: () => cambiar(a.deshacer, true) }, "Deshacer") : null,
      igual ? null : h("button", { class: "mo-enlace mo-fin", type: "button", disabled: S.guardando ? "" : null, onclick: () => cambiar(rec) }, "Volver a lo recomendado"));
  }

  // --- pintar -----------------------------------------------------------------------------------------------

  function pintar() {
    if (!S.datos) {
      poner(bloque, h("h2", {}, "Modelos"), S.error
        ? h("div", { class: "aj-error" }, h("p", {}, S.error), h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; pintar(); cargar(); } }, "Reintentar"))
        : h("div", { class: "loading local" }, "Cargando los modelos…"));
      return;
    }
    const propios = Object.values(S.datos.proyectos || {}).filter((p) => Object.keys(p || {}).length).length;
    const otra = tipos().some((t) => par(t).some((r) => r && provDe(r) !== CLAUDE));
    poner(bloque, h("h2", {}, "Modelos"), general(),
      h("div", { class: "mo-caja" },
        h("div", { class: "mo-fila mo-cab", "aria-hidden": "true" }, h("span", {}, "Tarea"), h("span", {}, "Principal"), h("span", {}, "Si se agota")),
        ...ORDEN.filter((t) => S.datos.orden[t]).map(fila), ligeras()),
      pie(),
      otra ? h("p", { class: "mo-nota" }, "Fuera de Claude no hay skills ni preguntas con botones.") : null,
      grupo("codex") ? h("p", { class: "mo-nota" }, `Codex: ${grupo("codex").nota || /*tr*/"conectado."} Solo vale en Conversación y Resúmenes: sin commits, internet ni tablero.`) : null,
      propios ? h("p", { class: "mo-nota" }, /*tr*/`${propios} ${propios === 1 ? "proyecto usa" : "proyectos usan"} otros modelos. `,
        h("button", { class: "mo-enlace", type: "button", onclick: () => window.confirm("Se quitan los modelos propios de los proyectos. ¿Seguir?") && mandar({ quitarProyectos: true }, { texto: "Todos los proyectos usan estos modelos.", tono: "ok" }) }, "Usar estos en todos")) : null);
    const hist = S.datos.historial || [];
    poner(cambiosHechos, hist.length ? h("details", { class: "mo-hist" }, h("summary", {}, "Últimos cambios"),
      h("ol", {}, ...hist.slice(0, 10).map((e) => h("li", {}, h("time", { datetime: e.at, title: e.at }, e.at ? hace(e.at) : ""), ` ${e.summary}`)))) : null);
  }

  // --- datos ------------------------------------------------------------------------------------------------

  async function cargarUna() {
    try {
      S.datos = await api("/api/modelos");
      S.error = "";
      S.cuando = Date.now();
    } catch (e) {
      if (!S.datos) S.error = e.status === 0 ? "Sin conexión con el PC: no se pudieron cargar los modelos." : "No se pudieron cargar los modelos.";
    }
  }
  // Claude se ve al momento; lo demás llega cuando contesten sus proveedores (hasta 3 s).
  async function cargar() {
    const lista = api("/api/modelos/catalogo").then((r) => { S.catalogo = r.grupos; }).catch(() => {});
    await cargarUna();
    repintar();
    await lista;
    repintar();
  }
  // Con un desplegable en uso no se repinta: se cerraría en la mano.
  function repintar() {
    const a = document.activeElement;
    if (S.guardando) return;
    if (a && a.tagName === "SELECT" && bloque.contains(a)) a.addEventListener("blur", () => { if (!S.guardando) pintar(); }, { once: true });
    else pintar();
  }

  // Secciones de Ajustes: Modelos, Voz y las que añada una extensión con `SBAJ.anadir({id, nombre, nodo, montar()})`. En el móvil son dos pestañas arriba; en el escritorio,
  // una lista a la izquierda. Cada una es una pantalla; el nodo de cada una es persistente.
  const SECCIONES = [["modelos", "Modelos"], ["voz", "Voz"]];
  const propias = new Map();
  let seccion = "modelos", vozNodo = null;
  const pestanas = h("div", { class: "aj-secs", role: "tablist", "aria-label": "Ajustes" });
  const cuerpo = h("div", { class: "aj-sec-cuerpo" });
  // Debajo de cualquier sección: que es una beta, dónde contar un fallo y la estrella. Solo enlaces.
  const REPO = "https://github.com/sergimassabates1/scrollbuilder";
  const enlace = (url, texto) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, texto);
  const pieBeta = h("p", { class: "sb-pie" }, h("span", {}, "Scroll Builder ", h("span", { class: "beta" }, "Beta")),
    enlace(`${REPO}/issues`, "Contar un fallo"), enlace(REPO, "Dar una estrella en GitHub"));
  const raiz = h("div", { class: "aj-raiz" }, pestanas, h("div", { class: "aj-columna" }, cuerpo, pieBeta));
  function pintarSecciones() {
    poner(pestanas, ...SECCIONES.map(([id, nombreSec]) => h("button", { type: "button", role: "tab", class: "aj-sec" + (id === seccion ? " on" : ""),
      "aria-selected": String(id === seccion), onclick: () => { seccion = id; pintarSecciones(); } }, nombreSec)));
    if (seccion === "voz" && window.SBVOZ) {
      vozNodo = window.SBVOZ.nodo;
      poner(cuerpo, vozNodo);
      window.SBVOZ.montar();
    } else if (propias.has(seccion)) {
      poner(cuerpo, propias.get(seccion).nodo);
      propias.get(seccion).montar();
    } else {
      seccion = "modelos";
      poner(cuerpo, nodo);
      if (window.SBAC) { // ajustes-acceso.js: debajo, en la misma columna
        if (!nodo.contains(window.SBAC.nodo)) nodo.append(h("div", { class: "aj-cols" }, window.SBAC.nodo));
        window.SBAC.montar();
      }
      pintar();
      if (window.SBN.dentro() && !S.guardando && (!S.datos || Date.now() - S.cuando > 30000)) cargar();
    }
  }

  window.SBAJ = {
    nodo, // `nodo`: ajustes-permisos.js cuelga su bloque debajo
    montar(donde) {
      if (!donde) return;
      donde.replaceWith(raiz);
      pintarSecciones();
    },
    anadir(def) {
      if (SECCIONES.some(([id]) => id === def.id)) return;
      SECCIONES.push([def.id, def.nombre]); propias.set(def.id, def);
      if (raiz.isConnected) pintarSecciones();
    },
    ir(sec) { if (SECCIONES.some(([id]) => id === sec)) { seccion = sec; if (raiz.isConnected) pintarSecciones(); } },
    // `cambios` de /api/cambios: si otra pestaña tocó los modelos, se recarga.
    cambios(lista) {
      if (window.SBAC) window.SBAC.cambios(lista);
      if (lista.some(([c, id]) => c === "config" && id === "modelos") && !S.guardando) cargarUna().then(repintar);
    },
  };
})();
