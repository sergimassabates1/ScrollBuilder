"use strict";
// La estación de «En directo», bajo el círculo: el camino de cada cambio (en curso, revisión, pruebas, publicado)
// y debajo un hilo por proyecto, con un nudo por tarea atascada: apretado, nadie la arregla; un lazo que se suelta,
// Claude está en ello; «Tú», te espera. En medio, la fila de cada proyecto: cuentas en el orden en que salen. Lo demás se lee al tocarla. Se toca un paso y la lista es la suya. Datos: /api/vias. La primera mitad es pura (la prueba tests/test_directo_vias_js.py con Node);
// la segunda, DOM. Los títulos los escriben los agentes: textContent siempre y los colores por colorCss (CSP).
(function (root) {
  const FILAS_MAX = 8; // filas de un paso; el resto, tras «Ver N más»
  const NUDOS_MAX = 5; // atascadas con su texto; el resto, solo el nudo, en pequeño
  const COLUMNAS = 8; // cuentas por vuelta de la fila
  const CUENTAS_MAX = 47; // y en total: con la salida, seis vueltas
  const colorCss = (c, d = "#8f98a6") => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c || "")) ? String(c) : d);
  const mismoDia = (at, ahora) => {
    const d = new Date(at);
    return !Number.isNaN(d.getTime()) && d.toDateString() === ahora.toDateString();
  };
  // Minutos entre dos momentos; sin fecha legible, null.
  const minutos = (desde, hasta) => {
    const m = Math.floor((new Date(hasta).getTime() - new Date(desde || NaN).getTime()) / 60000);
    return Number.isNaN(m) ? null : Math.max(0, m);
  };
  const largo = (m) => (m === null ? "" : m < 60 ? `${m} min` : m < 2880 ? `${Math.floor(m / 60)} h` : `${Math.floor(m / 1440)} d`);

  function estacion(v, ahora) {
    const cambios = (v && v.cambios) || [];
    const con = (c, hasta) => ({ ...c, min: minutos(c.desde, hasta || ahora) });
    const de = (...ids) => ids.flatMap((id) => cambios.filter((c) => c.estacion === id)).map((c) => con(c));
    return {
      cola: !!(v && v.cola),
      corre: ((v && v.paralelo) || []).map((c) => con(c)),
      serie: ((v && v.serie) || []).map((c) => con(c)),
      revision: de(/*id*/"revision"),
      pruebas: de(/*id*/"probando", /*id*/"lista"),
      sin_instalar: de(/*id*/"sin_instalar"),
      apartado: de(/*id*/"apartado").map((c) => ({ ...c, lleva: c.arreglo ? minutos(c.arreglo.desde, ahora) : null })),
      vivo: cambios.filter((c) => c.estacion === /*id*/"vivo" && mismoDia(c.at, ahora)).map((c) => con(c, c.at)),
    };
  }

  // De lo que nadie mueve a lo que ya se arregla: es el orden en que importa.
  const NIVELES = [/*id*/"tuyo", /*id*/"parado", /*id*/"turno", /*id*/"arreglando"];
  const nivel = (c) => (c.arreglo ? NIVELES.indexOf(c.arreglo.arreglo) : 0);

  // Por proyecto; primero lo que nadie mueve y, a igualdad, lo más antiguo.
  function porProyecto(items) {
    const grupos = new Map();
    for (const c of [...items].sort((a, b) => nivel(a) - nivel(b) || (a.turno || 0) - (b.turno || 0) || (b.min ?? -1) - (a.min ?? -1))) {
      if (!grupos.has(c.s)) grupos.set(c.s, { proyecto: c.proyecto, color: c.color, items: [] });
      grupos.get(c.s).items.push(c);
    }
    return [...grupos.values()];
  }

  // La fila de cada proyecto, de lo que sale antes a lo que sale después: lo que se prueba ahora, lo que tiene
  // turno y, al final y sin número, lo que aún hay que revisar. Cada proyecto lleva la suya.
  function filas(e) {
    const por = new Map();
    for (const c of [...e.pruebas].sort((a, b) => (a.turno || 0) - (b.turno || 0)).concat(e.revision)) {
      if (!por.has(c.s)) por.set(c.s, { s: c.s, proyecto: c.proyecto, color: c.color, items: [] });
      por.get(c.s).items.push(c);
    }
    return [...por.values()];
  }
  // El hilo va y vuelve: las vueltas pares, de izquierda a derecha; las impares, al revés.
  const sitio = (i) => {
    const vuelta = Math.floor(i / COLUMNAS);
    const k = i % COLUMNAS;
    return { fila: vuelta + 1, columna: vuelta % 2 ? COLUMNAS - k : k + 1, gira: k === COLUMNAS - 1, alReves: vuelta % 2 === 1 };
  };

  // Los nudos, a mano en un cuadro de 52 × 64: el hilo entra por arriba y sale por abajo, siempre en x = 26.
  const NUDOS = {
    lazo: [[26, 0], [27, 8], [37, 17], [44, 30], [38, 43], [24, 46], [11, 40], [8, 28], [15, 20], [23, 28], [26, 46], [26, 64]],
    parado: [
      [[26, 0], [27, 6], [37, 11], [46, 24], [44, 40], [30, 50], [13, 46], [5, 32], [11, 18], [25, 13], [37, 22], [36, 36], [25, 41], [16, 33], [21, 23], [30, 26], [31, 40], [26, 54], [26, 64]],
      [[26, 0], [25, 6], [15, 12], [6, 25], [9, 42], [24, 51], [40, 46], [46, 32], [39, 18], [25, 14], [14, 24], [16, 38], [28, 42], [36, 33], [31, 24], [22, 27], [22, 42], [26, 54], [26, 64]],
    ],
  };
  // El nudo que le toca a una tarea: siempre el mismo, y distinto del de al lado casi siempre.
  const cual = (clave) => [...String(clave)].reduce((n, l) => n + l.codePointAt(0), 0) % NUDOS.parado.length;

  // Curva suave por los puntos (Catmull-Rom), en trazos cortos: cada uno pasa por encima de los anteriores.
  function trazos(puntos) {
    const fina = [];
    for (let i = 0; i < puntos.length - 1; i++) {
      const [b, c] = [puntos[i], puntos[i + 1]];
      const [a, d] = [puntos[i - 1] || b, puntos[i + 2] || c];
      for (let k = 0; k < 10; k++) {
        const t = k / 10;
        fina.push([0, 1].map((e) => 0.5 * (2 * b[e] + (c[e] - a[e]) * t + (2 * a[e] - 5 * b[e] + 4 * c[e] - d[e]) * t * t + (3 * b[e] - a[e] - 3 * c[e] + d[e]) * t * t * t)));
      }
    }
    fina.push(puntos[puntos.length - 1]);
    const d = (p) => `M${p.map((q) => q.map((x) => x.toFixed(1)).join(" ")).join("L")}`;
    const partes = [];
    for (let i = 0; i < fina.length - 1; i += 5) {
      // `hueco` separa del hilo de debajo; `hilo` retrocede un poco para que no se vea la junta.
      partes.push({ hueco: d(fina.slice(i, i + 6)), hilo: d(fina.slice(Math.max(0, i - 2), i + 6)), punta: i < 10 || i >= fina.length - 11 });
    }
    return { partes, entero: d(fina) };
  }

  const API = { estacion, porProyecto, filas, sitio, largo, trazos, NUDOS };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h, abrirConversacion, abrirTarea } = root.BandejaExt;
  const S = { nodo: null, datos: null, huella: "", ultimo: 0, pide: null, error: "", elegido: "", abierta: "", todo: false, cuenta: {} };
  const PASOS = [
    [/*id*/"corre", /*tr*/"En curso"], [/*id*/"revision", /*tr*/"Revisión"], [/*id*/"pruebas", /*tr*/"Pruebas"],
    [/*id*/"sin_instalar", /*tr*/"Por instalar"], [/*id*/"vivo", /*tr*/"Publicados"],
  ];
  // Lo que se lee sobre la lista al tocar cada paso.
  const QUE = {
    corre: /*tr*/"En curso", revision: /*tr*/"Por revisar", pruebas: /*tr*/"Probándose", sin_instalar: /*tr*/"Por instalar",
    vivo: /*tr*/"Publicados hoy", serie: /*tr*/"Esperan a otra tarea",
  };

  async function refrescar(forzar) {
    if (S.pide || (!forzar && Date.now() - S.ultimo < 10000)) return S.pide;
    S.pide = (async () => {
      try { S.datos = await api("/api/vias"); S.error = ""; } catch (_) { S.error = "No llegan los datos."; }
      S.ultimo = Date.now(); S.pide = null;
      pintar();
    })();
    return S.pide;
  }

  const elegir = (clave) => { S.elegido = S.elegido === clave ? "" : clave; S.abierta = ""; S.todo = false; pintar(); };

  function camino(e) {
    // «Por instalar» solo existe en la propia app: sin nada, no ocupa sitio. Sin cola no hay más camino.
    const pasos = PASOS.filter(([id]) => (e.cola || id === /*id*/"corre") && (id !== /*id*/"sin_instalar" || e[id].length));
    return h("div", { class: "vias-camino" }, pasos.map(([id, nombre]) => h("button", {
      class: `vias-paso ${id}${e[id].length ? "" : /*id*/" nada"}`, type: "button", "data-clave": id, "aria-pressed": String(S.elegido === id), onclick: () => elegir(id),
    }, h("span", { class: "vias-n" }, String(e[id].length)), h("span", { class: "vias-nombre" }, nombre))));
  }

  const svg = (nombre, atributos, ...hijos) => {
    const n = document.createElementNS("http://www.w3.org/2000/svg", nombre);
    for (const [k, v] of Object.entries(atributos)) n.setAttribute(k, v);
    n.append(...hijos);
    return n;
  };
  // El trozo de hilo de una tarea. Sin atasco, una cuenta; que te espera, «Tú»; lo demás, un nudo.
  function dibujo(c, clave, tumbado) {
    const a = c.arreglo ? c.arreglo.arreglo : "";
    const recto = () => svg("path", { class: "punta", d: "M26 0V64" });
    let dentro;
    if (!a) dentro = [recto(), svg("circle", { class: `vias-cuenta ${c.estacion || ""}`, cx: 26, cy: 32, r: c.turno ? 12 : 7 }),
      ...(c.turno ? [svg("text", { class: "vias-turno", x: 26, y: 36.5, "text-anchor": "middle" }, String(c.turno))] : [])];
    else if (a === /*id*/"tuyo") dentro = [recto(), svg("circle", { class: "vias-tu", cx: 26, cy: 32, r: 21 }), svg("text", { x: 26, y: 37, "text-anchor": "middle", ...(tumbado ? { transform: "rotate(90 26 32)" } : {}) }, "Tú")];
    else {
      const t = trazos(a === /*id*/"parado" ? NUDOS.parado[cual(clave)] : NUDOS.lazo);
      dentro = t.partes.flatMap((p) => [svg("path", { class: "hueco", d: p.hueco }), svg("path", { class: p.punta ? /*id*/"punta" : /*id*/"nudo", d: p.hilo })]);
      if (a === /*id*/"arreglando") dentro.push(svg("path", { class: "brillo", d: t.entero, pathLength: 100 }));
    }
    const datos = { class: `vias-hilo ${a}`, viewBox: tumbado ? "0 0 64 52" : "0 0 52 64", "aria-hidden": "true" };
    return svg("svg", datos, ...(tumbado ? [svg("g", { transform: "translate(0 52) rotate(-90)" }, ...dentro)] : dentro));
  }

  const ESTADO = { tuyo: /*tr*/"Te espera", parado: /*tr*/"Parado", turno: /*tr*/"En espera", arreglando: /*tr*/"Arreglándose" };

  // Una tarea: su nudo, qué es y dos o tres palabras. Al tocarla, desde cuándo, el porqué entero y a dónde ir.
  function fila(c, clave) {
    const abierta = S.abierta === clave;
    const a = c.arreglo;
    const veces = c.rehecho === 1 ? "rehecha 1 vez" : c.rehecho ? `rehecha ${c.rehecho} veces` : "";
    const lleva = a && a.arreglo === /*id*/"arreglando" ? largo(c.lleva) : "";
    const sub = a ? [h("b", { class: a.arreglo }, ESTADO[a.arreglo]), " ", lleva || c.corto]
      : [[c.estacion === /*id*/"lista" ? "En fila" : c.estacion === /*id*/"probando" ? "Probando" : "", veces].filter(Boolean).join(" · ")];
    const notas = a ? [c.estado === /*id*/"devuelto" && c.motivo ? c.motivo : c.llano, a.detalle] : [c.estacion !== /*id*/"vivo" && c.fallo ? `Antes falló: ${c.fallo}` : ""];
    const dentro = [dibujo(c, clave),
      h("span", { class: "vias-texto" }, h("span", { class: "vias-titulo" }, c.titulo), sub.some(Boolean) ? h("span", { class: "vias-sub" }, sub) : null),
      !a || abierta ? h("span", { class: "vias-cuanto" }, largo(c.min)) : null];
    const tarea = a ? a.de : "";
    if (!notas.some(Boolean) && !c.sesion && !tarea) return h("li", {}, h("div", { class: "vias-fila" }, dentro));
    return h("li", {},
      h("button", { class: "vias-fila", type: "button", "data-clave": clave, "aria-expanded": String(abierta), onclick: () => { S.abierta = abierta ? "" : clave; pintar(); } }, dentro),
      abierta ? h("div", { class: "vias-nota" }, notas.filter(Boolean).map((n) => h("p", {}, n)),
        h("div", { class: "vias-botones" },
          tarea ? h("button", { class: "btn sm", type: "button", onclick: () => abrirTarea(tarea) }, "Ver la tarea") : null,
          c.sesion ? h("button", { class: "btn sm", type: "button", onclick: () => abrirConversacion(c.sesion) }, "Ir a la conversación") : null)) : null);
  }

  const claveDe = (c) => `t:${c.s}:${c.id || c.titulo}`;

  function lista(items, atascadas) {
    const tope = S.todo ? Infinity : atascadas ? NUDOS_MAX : FILAS_MAX;
    let caben = tope;
    const grupos = porProyecto(items).map((g) => {
      const ver = g.items.slice(0, Math.max(0, caben));
      const resto = atascadas ? g.items.slice(ver.length) : [];
      caben -= ver.length;
      if (!ver.length && !resto.length) return null;
      const grupo = h("section", { class: `vias-grupo${resto.length ? /*id*/" sigue" : ""}`, "aria-label": g.proyecto },
        h("div", { class: "vias-proyecto" }, g.proyecto),
        ver.length ? h("ul", {}, ver.map((c) => fila(c, claveDe(c)))) : null,
        // Las demás, solo su nudo: se ve cuántas son y cómo están. Al tocar una, salen todas y esa abierta.
        resto.length ? h("div", { class: "vias-mini" }, resto.map((c) => {
          const nombre = `${c.titulo}: ${ESTADO[c.arreglo.arreglo]}`;
          return h("button", { type: "button", title: nombre, "aria-label": nombre, "data-clave": claveDe(c), onclick: () => { S.todo = true; S.abierta = claveDe(c); pintar(); } }, dibujo(c, claveDe(c), true));
        })) : null);
      grupo.style.setProperty("--hilo", colorCss(g.color));
      return grupo;
    });
    const mas = atascadas ? 0 : items.length - tope;
    return [...grupos, mas > 0 ? h("button", { class: "tlink vias-mas", type: "button", "data-clave": "mas", onclick: () => { S.todo = true; pintar(); } }, `Ver ${mas} más`) : null];
  }

  // Cuándo sale una de la fila, dicho con palabras.
  const cuando = (c) => (c.estacion === /*id*/"probando" ? "Probándose ahora" : c.turno === 1 ? "Es la siguiente" : c.turno ? `Sale la ${c.turno}.ª` : "Sin turno: falta revisarla");

  // La fila: el hilo sale de lo publicado (✓) y las cuentas van en orden, la más cercana primero.
  function cola(g) {
    const ver = g.items.slice(0, CUENTAS_MAX);
    const marcada = ver.find((c) => claveDe(c) === S.cuenta[g.s]) || ver[0];
    const poner = (nodo, i) => {
      const p = sitio(i);
      nodo.style.gridArea = `${p.fila} / ${p.columna}`;
      if (i < ver.length) nodo.classList.add(p.gira ? "gira" : "pasa");
      if (p.alReves) nodo.classList.add("vuelve");
      if (i === 0) nodo.classList.add("sale");
      return nodo;
    };
    const cuentas = ver.map((c, i) => poner(h("button", {
      class: `vias-c ${c.estacion}`, type: "button", "data-clave": `c:${claveDe(c)}`, "aria-pressed": String(c === marcada), "aria-label": `${c.titulo}: ${cuando(c)}`,
      onclick: () => { S.cuenta[g.s] = claveDe(c); pintar(); },
    }, h("span", {}, c.turno ? String(c.turno) : "")), i + 1));
    const resto = g.items.length - ver.length;
    const texto = h("span", { class: "vias-texto" }, h("span", { class: "vias-titulo" }, marcada.titulo), h("span", { class: "vias-sub" }, cuando(marcada)));
    const nodo = h("section", { class: "vias-cola", "aria-label": g.proyecto },
      h("div", { class: "vias-proyecto" }, g.proyecto),
      h("div", { class: "vias-cuentas" }, poner(h("span", { class: "vias-c salida", "aria-hidden": "true" }, h("span", {}, "✓")), 0), cuentas),
      resto > 0 ? h("p", { class: "vias-sub" }, `y ${resto} más`) : null,
      marcada.sesion ? h("button", { class: "vias-marcada", type: "button", "data-clave": `m:${g.s}`, onclick: () => abrirConversacion(marcada.sesion) },
        texto, h("span", { class: "vias-cuanto", "aria-hidden": "true" }, "›")) : h("div", { class: "vias-marcada" }, texto));
    nodo.style.setProperty("--hilo", colorCss(g.color));
    return nodo;
  }

  function cuerpo(e) {
    const n = e.apartado.length;
    const atascos = n === 1 ? "1 atascado" : `${n} atascados`;
    const elegido = S.elegido && e[S.elegido] ? S.elegido : e.cola ? "" : /*id*/"corre";
    const cabeza = elegido
      ? h("div", { class: "vias-que" }, h("span", {}, QUE[elegido]),
        n ? h("button", { class: "tlink mal", type: "button", "data-clave": "apartado", onclick: () => elegir("") }, atascos) : null)
      : h("div", { class: "vias-que" }, h("span", { class: n ? null : "bien" }, n ? atascos : "Nada atascado"));
    const serie = e.serie.length && elegido === /*id*/"corre" ? h("button", { class: "tlink vias-mas", type: "button", "data-clave": "serie", onclick: () => elegir(/*id*/"serie") },
      e.serie.length === 1 ? "1 espera a otra tarea ›" : `${e.serie.length} esperan a otra tarea ›`) : null;
    const enFila = elegido ? [] : filas(e);
    return [camino(e), ...(enFila.length ? [h("div", { class: "vias-que" }, "Próximos en salir"), ...enFila.map(cola)] : []),
      cabeza, ...lista(elegido ? e[elegido] : e.apartado, !elegido), serie].filter(Boolean);
  }

  function pintar() {
    if (!S.nodo) return;
    const v = S.datos;
    if (!v) {
      S.nodo.replaceChildren(h("p", { class: S.error ? "vias-libre" : "loading local" }, S.error || "Cargando…"),
        ...(S.error ? [h("button", { class: "btn sm", type: "button", onclick: () => refrescar(true) }, "Reintentar")] : []));
      return;
    }
    const e = estacion(v, new Date());
    const huella = JSON.stringify([e, S.elegido, S.abierta, S.todo, S.cuenta]);
    if (huella === S.huella) return;
    S.huella = huella;
    if (!e.cola && !e.corre.length && !e.serie.length) { S.nodo.replaceChildren(h("p", { class: "vias-libre" }, "Las vías están libres.")); return; }
    const foco = S.nodo.contains(document.activeElement) ? document.activeElement.dataset.clave : "";
    S.nodo.replaceChildren(...cuerpo(e));
    if (foco) S.nodo.querySelector(`[data-clave="${CSS.escape(foco)}"]`)?.focus({ preventScroll: true });
  }

  root.BandejaExt.seccion("directo", {
    id: "vias",
    orden: 25, // bajo el círculo (20) y sobre «Límites por proyecto» (30); sin `titulo`: se ve al entrar
    montar(donde) {
      if (!S.nodo) S.nodo = h("div", { class: "vias", role: "group", "aria-label": "Del trabajo a en vivo" });
      donde.replaceChildren(S.nodo);
      pintar();
      refrescar(false);
      // La cola se mueve sin tocar el tablero: se mira sola mientras esté a la vista.
      if (!S.reloj) S.reloj = setInterval(() => { if (S.nodo.isConnected && S.nodo.offsetParent && !document.hidden) refrescar(false); }, 15000);
    },
    refrescar() { if (S.nodo && S.nodo.isConnected) refrescar(true); },
    cambios(lista) { if (S.nodo && S.nodo.isConnected && (lista || []).some(([c]) => c === "tasks" || c === "runs")) refrescar(false); },
  });
})(typeof window !== "undefined" ? window : globalThis);
