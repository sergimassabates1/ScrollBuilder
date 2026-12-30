"use strict";
// «Automode» (En directo, arriba del todo): encendido (la IA crea y empieza tareas sola), apagado suave (no
// empieza ninguna más; lo que corre termina) y apagado total (para cualquier tarea, también las revisiones).
// Pausar un proyecto se hace desde «El hilo» (directo-hilo.js) con `SBN_BLOQUEOS`. Datos de `GET /api/directo/mandos` (`apagado`, `bloqueos`); escribe con
// `POST /api/directo/apagado` `{modo}` y `PUT /api/directo/bloqueos` `{scopes}`. Los nombres se pintan con textContent.
(function () {
  const { api, h, avisoBreve } = BandejaExt;
  const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro();
  const S = { crea: false, modo: "encendido", scopes: new Set(), proyectos: [], nodo: null, pide: null, guardando: false, abierto: false, boton: null, frenos: 0, ultimo: null };
  const LIMITE_MS = 20000; // sin respuesta no se queda esperando sin decir nada

  const MODOS = [
    { id: "encendido", texto: "Encendido", ayuda: "Las tareas listas empiezan solas.", ayudaCrea: "Se crean y empiezan tareas solas." },
    { id: "suave", texto: "Apagado suave", ayuda: "No se empiezan más tareas solas." },
    { id: "total", texto: "Apagado total", ayuda: "Todas las tareas automáticas, paradas." },
  ];
  const nombre = (id) => { const p = S.proyectos.find((x) => x.id === id); return p ? p.nombre : id; };
  const recargarFranja = () => { if (window.SBN_CONC && window.SBN_CONC.recargar) window.SBN_CONC.recargar(); };
  // La lista, el círculo y el «por qué no arranca», sin esperar al refresco de cada 30 s.
  const recargarVista = () => {
    if (window.SBN && window.SBN.refrescarSecciones) window.SBN.refrescarSecciones("directo");
    if (window.SBN && window.SBN.recargarBandeja) window.SBN.recargarBandeja();
  };
  const recargarTablero = () => { try { return BandejaExt.recargarTareas(); } catch (_) { return BandejaExt.repintar && BandejaExt.repintar(); } };

  function aplicar(d) {
    if (!d) return;
    if (typeof d.crea === "boolean") S.crea = d.crea;
    if (MODOS.some((m) => m.id === d.apagado)) S.modo = d.apagado;
    const b = d.bloqueos;
    if (b) {
      S.scopes = new Set(Array.isArray(b.scopes) ? b.scopes : []);
      S.proyectos = Array.isArray(b.proyectos) ? b.proyectos : [];
    }
  }
  async function cargar() {
    if (S.pide) return S.pide;
    return (S.pide = (async () => {
      try { aplicar(await api("/api/directo/mandos")); pintar(); } catch (_) { /* se queda lo que había */ } finally { S.pide = null; }
    })());
  }
  async function ponerModo(id) {
    // «total» es el freno: no espera a lo que esté viajando, y se puede repetir para lo que se resistió
    if (id !== "total" && (S.guardando || id === S.modo)) return;
    if (id === "total" && !window.confirm("¿Apagado total? Se para cualquier tarea automática, esté como esté. Al encender se retoman.")) return;
    if (id === "total") S.frenos += 1;
    const frenos = S.frenos;
    S.ultimo = id;
    S.guardando = true; pintar();
    try {
      const mandar = () => api("/api/directo/apagado", { metodo: "POST", limiteMs: LIMITE_MS, cuerpo: { modo: id } });
      // Se pulsó el freno mientras esto viajaba y sigue siendo lo último pedido (la red puede entregarlos al revés): se
      // vuelve a frenar, haya contestado bien o mal. Si después se volvió a encender, no.
      const pisado = () => id !== "total" && S.frenos !== frenos && S.ultimo === "total";
      let d;
      try { d = await mandar(); } catch (e) { if (!pisado()) throw e; }
      if (pisado()) { id = "total"; d = await mandar(); }
      aplicar(d);
      const hecho = (d && d.hecho) || {};
      if (hecho.fallidas && hecho.fallidas.length) avisoBreve(`No se pudo reanudar: ${hecho.fallidas.join(", ")}. Sigue apagado; vuelve a probar`);
      else if (hecho.sinParar && hecho.sinParar.length) avisoBreve(`No se pudo parar: ${hecho.sinParar.join(", ")}. Pulsa «Apagado total» otra vez`);
      else avisoBreve(id === "encendido" ? `Encendido${hecho.reanudadas && hecho.reanudadas.length ? /*tr*/`: ${hecho.reanudadas.length} reanudadas` : ""}`
        : id === "suave" ? "Apagado suave: no se lanzará nada nuevo"
        : `Apagado total: ${(hecho.pausadas || []).length + (hecho.cortadas || []).length} paradas`);
    } catch (e) { avisoBreve(`No se pudo cambiar: ${e && e.message ? e.message : "error"}`); }
    S.guardando = false;
    pintar(); recargarFranja(); recargarVista();
    if (id !== "suave") recargarTablero();
  }
  async function alternarProyecto(id) {
    if (S.guardando) return;
    S.guardando = true;
    const nuevo = new Set(S.scopes);
    const quita = nuevo.has(id);
    if (quita) nuevo.delete(id); else nuevo.add(id);
    const vivos = new Set(S.proyectos.map((x) => x.id)); // un proyecto que ya no existe no se reenvía
    try {
      aplicar(await api("/api/directo/bloqueos", { metodo: "PUT", cuerpo: { scopes: [...nuevo].filter((x) => vivos.has(x)) } }));
      const aviso = (S.proyectos.find((x) => x.id === id) || {}).aviso;
      avisoBreve(quita && aviso ? aviso : `${nombre(id)} ${quita ? /*tr*/"activo otra vez" : /*tr*/"bloqueado"}`);
    } catch (e) { avisoBreve(`No se pudo guardar el bloqueo: ${e && e.message ? e.message : "error"}`); }
    S.guardando = false;
    pintar(); recargarFranja(); recargarVista();
  }

  function pintar() {
    if (!S.nodo) return;
    if (!S.proyectos.length) { S.nodo.replaceChildren(); S.nodo.hidden = true; return; }
    plegar();
    S.nodo.hidden = false;
    const actual = MODOS.find((m) => m.id === S.modo) || MODOS[0];
    const seg = h("div", { class: `dx-ap-seg m-${S.modo}`, role: "radiogroup", "aria-label": "Automode" },
      ...MODOS.map((m) => {
        const b = h("button", { class: `dx-ap-b${m.id === S.modo ? " on" : ""}`, type: "button", role: "radio", "aria-checked": String(m.id === S.modo),
          "data-modo": m.id, title: (S.crea && m.ayudaCrea) || m.ayuda, disabled: (S.guardando && m.id !== "total") || null }, h("i", { "aria-hidden": "true" }), m.texto);
        b.addEventListener("click", () => ponerModo(m.id));
        return b;
      }));
    S.nodo.replaceChildren(h("div", { class: `dx-ap m-${S.modo}`, "aria-label": "Automode: tareas automáticas" },
      h("span", { class: "dx-ap-t" }, "Automode"), h("p", { class: "dx-ap-n", role: "status" }, (S.crea && actual.ayudaCrea) || actual.ayuda), seg));
    if (window.SBN_HILO) window.SBN_HILO.pintar();
  }
  // Con «El hilo» a la vista (directo-hilo.js), el mando va plegado en su esquina: un punto de estado que lo abre.
  // Apagado se queda abierto: nadie tiene que buscar por qué no arranca nada.
  function plegar() {
    if (!window.SBN_HILO) return;
    if (!S.boton) {
      S.boton = h("button", { type: "button" }, h("i", { "aria-hidden": "true" }), "Automode");
      S.boton.addEventListener("click", () => {
        S.abierto = !S.abierto; plegar();
        if (S.modo !== "encendido") { const b = S.nodo.querySelector(".dx-ap-b.on"); if (b) b.focus(); } // ya está a la vista: lleva a él
      });
      window.SBN_HILO.ponerModo(S.boton);
    }
    const actual = MODOS.find((m) => m.id === S.modo) || MODOS[0], ver = S.abierto || S.modo !== "encendido";
    S.boton.className = `hilo-modo m-${S.modo}`;
    S.boton.title = `Automode: ${actual.texto}`;
    S.boton.setAttribute("aria-label", S.boton.title);
    S.boton.setAttribute("aria-expanded", String(ver));
    S.nodo.classList.toggle("plegado", !ver);
  }
  // `bloqueado(id)`: null si ese proyecto no se puede parar desde aquí (o lo para el Automode).
  const bloqueado = (id) => (S.modo !== "encendido" || !S.proyectos.some((p) => p.id === id) ? null : S.scopes.has(id));
  window.SBN_BLOQUEOS = { bloqueado, alternar: alternarProyecto };

  BandejaExt.seccion("directo", {
    id: "bloqueos",
    orden: 8, // arriba del todo, encima de «tareas a la vez»: manda sobre lo demás
    montar(donde) {
      if (!donde) return;
      if (!S.nodo) S.nodo = h("div", { class: "dx-bloqueos" });
      donde.replaceChildren(S.nodo);
      pintar();
      if (dentro()) cargar();
    },
    refrescar: () => cargar(),
  });
})();
