"use strict";
// Ajustes › «Comprobaciones»: arriba, «En este ordenador» (ajustes-comprobar.js); debajo, si el proyecto está en GitHub,
// lo que GitHub Actions ejecuta en su repo (runners propios, lo que
// corre ahora y la última ejecución de cada flujo). Solo lectura. Va como bloque de «Ajustes» y solo pide los datos
// cuando se ve. Todo texto con textContent (CSP). Suelos de 1 px, bordes duros, sin sombras.
// Una extensión añade sus bloques con `SBCI.bloque({id, orden, pintar(ctx)?, nodo?, montar?(), refrescar?(), ocupado?(),
// ver?(), elegido?(id)})` (`orden`: runners 10, lo de ahora 20 y los flujos 50; con el mismo `id` sustituye al de serie; `nodo` va fijo arriba y
// no espera a GitHub) y cambia los textos de `SBCI.textos`.
(function () {
  const { api, h, poner, hace } = BandejaExt;
  const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro(); // tras el login (la web del paquete)
  const CLAVE = "sb-aj-ci";
  const S = { datos: null, id: null, error: "", cargando: false, aviso: "", turno: 0, montada: false, leido: 0 };
  const bloques = new Map(); // id -> {id, orden, pintar, nodo, montar, refrescar, ocupado}
  const enOrden = () => [...bloques.values()].sort((a, b) => a.orden - b.orden);
  // Lo que una instalación puede decir a su manera.
  const textos = {
    sub: "Se prueba que cada proyecto sigue funcionando después de un cambio.",
    runners: "Runners propios",
    runnersNota: "Un runner propio es un programa de un equipo tuyo que ejecuta las pruebas.",
    sinRunners: "", // vacío: sin runners propios, su bloque no sale
  };
  const RES = {
    success: ["ok", "Pasó"], failure: ["mal", "Falló"], timed_out: ["mal", "Se pasó de tiempo"], skipped: ["", "No hacía falta"],
    cancelled: ["", "Cancelada"], null: ["", "Sin datos"],
  };

  const nodo = h("section", { class: "ci", "aria-label": "Comprobaciones automáticas" });
  const sub = h("p", { class: "ci-sub" });
  const cab = h("header", { class: "ci-cab" }, h("h2", {}, "Comprobaciones"), sub);
  const tabs = h("div", { class: "ci-tabs" });
  const arriba = h("div", { class: "ci-arriba" });
  const cuerpo = h("div", { class: "ci-cuerpo" });
  nodo.append(cab, tabs, arriba, cuerpo);

  // --- piezas comunes ---------------------------------------------------------------------------------

  const enlace = (url, texto, clase) => url
    ? h("a", { class: clase, href: url, target: "_blank", rel: "noopener" }, texto)
    : h("span", { class: clase }, texto);
  const vacio = (texto) => h("p", { class: "ci-nota ci-vacio" }, texto);
  const linea = (izq, der, clase) => h("li", { class: `ci-linea${clase ? " " + clase : ""}` },
    h("span", { class: "ci-izq" }, izq), der ? h("span", { class: "ci-der" }, der) : null);
  const lista = (...filas) => h("ul", { class: "ci-filas" }, ...filas);

  function bloque(titulo, resumen, ...hijos) {
    return h("div", { class: "ci-grupo" },
      h("div", { class: "ci-tit" }, h("h3", {}, titulo), resumen ? h("span", { class: "ci-nota" }, resumen) : null),
      ...hijos);
  }

  // El último resultado de un job: `{estado, resultado, url, no_arranco}`.
  function resultado(u) {
    if (!u) return h("span", { class: "ci-res" }, "Sin datos");
    if (u.no_arranco) return h("a", { class: "ci-res mal", href: u.url, target: "_blank", rel: "noopener", title: "GitHub no la dejó empezar: facturación de la cuenta" }, "No arrancó");
    if (u.estado !== "completed") return h("a", { class: "ci-res", href: u.url, target: "_blank", rel: "noopener" }, "En marcha");
    const [tono, texto] = RES[u.resultado] || ["", String(u.resultado)];
    return h("a", { class: `ci-res${tono ? " " + tono : ""}`, href: u.url, target: "_blank", rel: "noopener" }, texto);
  }

  // --- los bloques de serie ---------------------------------------------------------------------------

  function runners() {
    const rs = S.datos.runners || [];
    if (!rs.length) return textos.sinRunners ? bloque(textos.runners, "", vacio(textos.sinRunners)) : null;
    const on = rs.filter((r) => r.online).length;
    const ocupados = rs.filter((r) => r.online && r.ocupado).length;
    return bloque(textos.runners, `${on} de ${rs.length} en línea · ${ocupados} ${ocupados === 1 ? "ocupado" : "ocupados"}`,
      h("p", { class: "ci-nota ci-gnota" }, textos.runnersNota),
      lista(...rs.map((r) => linea(
        [h("span", { class: `ci-punto${r.online ? " on" : ""}`, "aria-hidden": "true" }), h("span", { class: "ci-mono" }, r.nombre)],
        r.online ? (r.ocupado ? /*tr*/"trabajando" : /*tr*/"libre") : /*tr*/"apagado"))),
      on ? null : vacio("Ninguno en línea: las pruebas esperan a que vuelva alguno."));
  }

  function ahora() {
    const a = S.datos.ahora;
    const titulo = "En este momento en GitHub";
    if (!a) return S.datos.ahora_error ? bloque(titulo, "", vacio(S.datos.ahora_error)) : null;
    const cifra = (n, texto) => {
      const sin = n === null || n === undefined; // no se pudo leer: nunca un 0
      return h("div", { class: "ci-cifra" }, h("b", {}, sin ? "—" : n),
        h("span", { class: "ci-nota" }, sin ? `${texto} (sin datos)` : a.parcial ? `${texto} (al menos)` : texto));
    };
    const runs = a.detalle || [];
    const que = (r) => {
      if (r.huerfano) return h("span", { class: "ci-res mal" }, "Fantasma");
      if (r.sin_datos) return "sin datos";
      return [r.en_cola ? /*tr*/`${r.en_cola} en cola` : "", r.corriendo ? /*tr*/`${r.corriendo} corriendo` : ""].filter(Boolean).join(" · ") || "sin trabajos pendientes";
    };
    if (!a.runs_activos) return bloque(titulo, "", vacio("Nada esperando ni corriendo ahora."));
    return bloque(titulo, a.runs_activos === 1 ? "1 run activo" : `${a.runs_activos} runs activos`,
      h("p", { class: "ci-nota ci-gnota" }, "Un «run» es la tanda de pruebas que GitHub lanza para un PR o un commit."),
      h("div", { class: "ci-cifras" }, cifra(a.jobs_en_cola, /*tr*/"esperando runner"), cifra(a.jobs_corriendo, /*tr*/"corriendo")),
      lista(...runs.map((r) => linea(
        [enlace(r.url, r.rama || "run", "ci-mono"), r.flujo ? h("span", { class: "ci-nota" }, r.flujo) : null], que(r)))),
      a.runs_huerfanos ? vacio("«Fantasma»: GitHub lo da por «en cola», pero no tiene ningún trabajo dentro.") : null,
      a.parcial ? vacio("Dato parcial: no se han podido leer todos los runs activos.") : null);
  }

  // Un grupo por flujo: su última ejecución terminada (con enlace) y el resultado de cada trabajo.
  function flujos() {
    const fls = S.datos.flujos || [];
    if (!fls.length) return vacio("Este repo no tiene flujos de GitHub Actions.");
    return h("div", {}, ...fls.map((fl) => {
      const r = fl.ultimo_run, jobs = fl.jobs || [];
      return bloque(fl.nombre, fl.en_marcha ? "en marcha" : "",
        r ? h("p", { class: "ci-nota ci-gnota" }, "Última terminada:", enlace(r.url, r.rama || "run", "ci-mono"), h("span", {}, hace(r.at)),
          resultado({ estado: /*id*/"completed", resultado: r.resultado, url: r.url })) : null,
        jobs.length ? lista(...jobs.map((j) => linea(h("span", { class: "ci-mono" }, j.nombre), resultado(j.ultimo))))
          : vacio(r ? "Esta ejecución no tiene trabajos." : "Sin ejecuciones terminadas."),
        fl.jobs_sin_leer ? vacio(`Faltan ${fl.jobs_sin_leer} trabajos por leer: míralos en GitHub.`) : null);
    }));
  }

  bloques.set("runners", { id: "runners", orden: 10, pintar: runners });
  bloques.set(/*id*/"ahora", { id: /*id*/"ahora", orden: 20, pintar: ahora });
  bloques.set("flujos", { id: "flujos", orden: 50, pintar: flujos });

  // --- pintar -----------------------------------------------------------------------------------------

  const ctx = {
    get datos() { return S.datos; },
    enlace, vacio, linea, lista, bloque, resultado,
    avisar: (texto) => { S.aviso = texto; },
    poner: (datos) => { S.turno++; S.cargando = false; S.datos = datos; S.error = ""; }, // lo que devuelve una acción de la extensión
    pintar: () => pintar(),
    recargar: (forzar) => cargar(forzar),
  };

  function pintarTabs() {
    const ps = (S.datos && S.datos.proyectos) || S.proyectos || [];
    S.proyectos = ps;
    tabs.hidden = ps.length < 2;
    if (tabs.hidden) return;
    const conFoco = tabs.contains(document.activeElement);
    poner(tabs, ...ps.map((p) => h("button", {
      class: `ci-tab${p.id === S.id ? " on" : ""}`, type: "button", "aria-pressed": p.id === S.id ? "true" : "false",
      "data-proyecto": p.id, style: `--c:${BandejaExt.colorCss ? BandejaExt.colorCss(p.color) : "var(--faint)"}`,
      onclick: () => elegir(p.id),
    }, h("span", { class: "ci-ptab", "aria-hidden": "true" }), p.name)));
    if (conFoco) { const b = tabs.querySelector(".ci-tab.on"); if (b) b.focus({ preventScroll: true }); }
  }

  function pie() {
    const ult = (S.datos.flujos || []).map((f) => f.ultimo_run).filter(Boolean).map((r) => r.at).sort().pop();
    return h("p", { class: "ci-nota ci-pie" },
      ult ? `Último run: ${hace(ult)}. ` : "",
      S.datos.error ? `${S.datos.error} ` : "",
      h("button", { class: "ci-link", type: "button", onclick: () => cargar(true) }, "Actualizar"));
  }

  function pintar() {
    sub.textContent = textos.sub;
    pintarTabs();
    if (!S.datos) {
      poner(cuerpo, S.error ? h("p", { class: "ci-alerta", role: "alert" }, S.error) : h("div", { class: "loading local", role: "status" }, "Leyendo las comprobaciones de GitHub…"),
        S.error ? h("p", { class: "ci-nota ci-pie" }, h("button", { class: "ci-link", type: "button", onclick: () => cargar(true) }, "Reintentar")) : null);
      return;
    }
    // Sin GitHub no falta nada: se comprueba en este ordenador.
    if (S.datos.proyecto && !S.datos.repo) { poner(cuerpo); return; }
    const partes = S.datos.falta
      ? [h("p", { class: "ci-nota ci-falta", role: "status" }, S.datos.falta)]
      : enOrden().filter((b) => b.pintar).map((b) => {
        try { return b.pintar(ctx); } catch (e) { console.error("bandeja: bloque de comprobaciones", b.id, e); return null; }
      });
    const sinLeer = (S.datos.avisos || []).map((t) => h("p", { class: "ci-nota ci-vacio" }, t));
    poner(cuerpo, ...partes, ...sinLeer, pie(), S.aviso ? h("p", { class: "ci-alerta", role: "status" }, S.aviso) : null);
  }

  // --- datos ------------------------------------------------------------------------------------------

  let extensiones = null; // los scripts de Ajustes que llegan bajo demanda: antes de pintar, que estén sus bloques

  async function cargar(forzar) {
    if (forzar && S.cargando) return; // pulsar «Actualizar» varias veces no lanza más lecturas
    const turno = ++S.turno;
    S.cargando = true;
    try {
      if (!extensiones) extensiones = BandejaExt.cadaSeccion ? BandejaExt.cadaSeccion("ajustes", () => {}) : true;
      if (extensiones !== true) await Promise.resolve(extensiones).catch(() => null);
      const q = [S.id ? /*id*/`proyecto=${encodeURIComponent(S.id)}` : "", forzar ? /*id*/"refrescar=1" : ""].filter(Boolean).join("&");
      const datos = await api(q ? `/api/ci?${q}` : "/api/ci");
      if (turno !== S.turno) return;
      S.datos = datos; S.error = ""; S.leido = Date.now();
      if (datos.proyecto) ponerId(datos.proyecto);
    } catch (e) {
      if (turno !== S.turno) return;
      S.error = (e && e.message) || "No se pudieron leer las comprobaciones.";
    }
    S.cargando = false;
    pintar();
  }

  function ponerId(id) {
    if (id === S.id) return;
    S.id = id;
    for (const b of enOrden()) llamar(b, "elegido", id);
  }

  function elegir(id) {
    if (id === S.id) return;
    ponerId(id); S.datos = null; S.error = ""; S.aviso = "";
    try { localStorage.setItem(CLAVE, id); } catch (_) { /* sin almacenamiento */ }
    pintar();
    cargar(false);
  }

  const llamar = (b, que, dato) => { try { if (b[que]) b[que](dato); } catch (e) { console.error("bandeja: bloque de comprobaciones", b.id, e); } };

  function anadirBloque(def) {
    if (!def || typeof def.id !== "string" || !(typeof def.pintar === "function" || def.nodo)) return;
    const b = { orden: 100, ...def };
    bloques.set(b.id, b);
    if (b.nodo) poner(arriba, ...enOrden().filter((x) => x.nodo).map((x) => x.nodo));
    if (S.montada) llamar(b, "montar");
    if (S.montada || S.datos) pintar(); else sub.textContent = textos.sub;
  }
  // Los proyectos y el elegido, de un bloque que los sabe antes de que conteste GitHub.
  function proyectos(lista, id) {
    S.proyectos = lista;
    if (id && !lista.some((p) => p.id === S.id)) S.id = id; // el elegido ya no está
    pintarTabs();
  }
  window.SBCI = { bloque: anadirBloque, textos, proyectos };

  // --- montaje ----------------------------------------------------------------------------------------

  // La sección se monta antes de entrar (es de serie): sus bloques arrancan con la sesión iniciada, y a GitHub solo se le
  // pide con el panel a la vista (abrir Ajustes no basta si queda más abajo).
  let aLaVista = !window.IntersectionObserver;
  function arrancar() {
    if (!dentro()) return false;
    if (!S.montada) {
      S.montada = true;
      for (const b of enOrden()) llamar(b, "montar");
      pintar();
    }
    return true;
  }
  function pedir() {
    if (!arrancar()) return;
    if (!S.visto) { S.visto = true; for (const b of enOrden()) { if (S.id) llamar(b, "elegido", S.id); llamar(b, "ver"); } }
    if (S.cargando || (S.datos && Date.now() - S.leido < 60000)) return;
    cargar(false);
  }
  try { S.id = localStorage.getItem(CLAVE); } catch (_) { /* sin almacenamiento */ }
  // Lo de arriba de Ajustes llega después y empuja el panel: solo cuenta si sigue a la vista un momento.
  let espera = 0;
  if (window.IntersectionObserver) new IntersectionObserver((v) => {
    aLaVista = v[v.length - 1].isIntersecting;
    clearTimeout(espera);
    if (aLaVista) espera = setTimeout(pedir, 800);
  }).observe(nodo);

  // Si se dibujó antes de que contestara el inicio de sesión (al recargar), arranca ahora.
  window.addEventListener("sb-dentro", () => { if (nodo.isConnected && arrancar() && aLaVista && nodo.offsetWidth > 0) pedir(); });

  BandejaExt.seccion("ajustes", {
    id: "ci",
    montar(donde) {
      if (!donde) return;
      donde.replaceChildren(nodo);
      arrancar();
      if (!window.IntersectionObserver) pedir();
    },
    refrescar() {
      if (document.hidden || nodo.offsetWidth === 0 || !S.montada) return; // nadie lo mira
      for (const b of enOrden()) llamar(b, "refrescar");
      if (aLaVista && ![...bloques.values()].some((b) => b.ocupado && b.ocupado())) cargar(false);
    },
  });
})();
