"use strict";
// Objetivos: la vista con el árbol de mes y semana de cada proyecto, y el selector en la ficha de cada tarea.
(function () {
  const { api, h, poner, punto } = BandejaExt;
  const S = { datos: null, error: "", aviso: "", fallos: new Map(), ocupado: false, huella: "", ultimo: 0, borradores: {}, semana: null, pidiendo: null };
  const nodo = h("div", { class: "obj" });
  const ESTADOS = { done: "Hecha", running: "En marcha", "blocked-question": "Te pregunta", frontier: "Lista", pending: "Pendiente", failed: "Falló" };

  // Devuelve "" si se guardó; si no, lo que hay que decirle a la persona (donde esté mirando).
  async function pedir(metodo, ruta, cuerpo) {
    if (S.ocupado) return "Aún se está guardando lo anterior. Vuelve a intentarlo.";
    S.ocupado = true; S.aviso = "";
    let fallo = "";
    try { S.datos = await api(ruta, { metodo, cuerpo }); S.ultimo = Date.now(); await BandejaExt.recargarTareas(); }
    catch (e) { fallo = e.status === 0 ? "Sin conexión con tu ordenador. No se ha guardado." : e.status === 409 ? "Cambió mientras tanto. Vuelve a intentarlo." : `No se ha guardado. ${(e.body && e.body.detalle) || ""}`.trim(); }
    S.ocupado = false;
    S.aviso = fallo;
    if (fallo) await cargar();
    pintar();
    return fallo;
  }

  function cargar() {
    if (!S.pidiendo) {
      S.ultimo = Date.now();
      S.pidiendo = api("/api/arbol").then((d) => { S.datos = d; S.error = ""; })
        .catch((e) => { S.error = e.status === 0 ? "Sin conexión con tu ordenador." : "No se pudieron cargar los objetivos."; })
        .finally(() => {
          S.pidiendo = null;
          const huella = JSON.stringify([S.datos, S.error]);
          if (nodo.isConnected && huella !== S.huella && !escribiendo()) { S.huella = huella; pintar(); }
        });
    }
    return S.pidiendo;
  }
  const escribiendo = () => nodo.contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName);

  // Si no se guarda, el desplegable vuelve a lo que de verdad hay: no puede enseñar algo que no está.
  function selector(p, t, alAcabar) {
    const activos = p.objetivos.filter((o) => o.status === "activo");
    const actual = p.objetivos.find((o) => o.id === t.goal);
    const opciones = actual && !activos.includes(actual) ? [...activos, actual] : activos;
    return h("select", { class: "obj-sel", "aria-label": `Objetivo de ${t.title}`, onchange: async (ev) => {
      const lista = ev.target;
      const fallo = await pedir("PUT", `/api/arbol-tarea/${encodeURIComponent(t.id)}`, { goal: lista.value || null });
      if (fallo) lista.value = actual ? actual.id : "";
      if (alAcabar) alAcabar(fallo);
    } },
      h("option", { value: "" }, "Sin objetivo"),
      opciones.map((o) => h("option", { value: o.id, selected: o.id === t.goal }, `${o.horizon === "mes" ? "Mes" : "Semana"}: ${o.title}`)));
  }

  function tarea(p, t) {
    return h("div", { class: `obj-tarea${t.status === "done" ? " hecha" : ""}` },
      h("button", { class: "obj-abrir", type: "button", onclick: () => BandejaExt.abrirTarea(t.id) }, h("span", {}, t.title), h("small", {}, ESTADOS[t.status] || t.status)),
      selector(p, t));
  }

  function alta(p, horizonte, padre, texto) {
    const clave = `${p.id}|${horizonte}|${padre || ""}`;
    const campo = h("input", { class: "obj-in", type: "text", maxlength: "120", placeholder: texto, "aria-label": `${texto} en ${p.nombre}`, value: S.borradores[clave] || "", oninput: (ev) => { S.borradores[clave] = ev.target.value; } });
    return h("form", { class: "obj-alta", onsubmit: async (ev) => {
      ev.preventDefault();
      const title = campo.value.trim();
      if (!title) return;
      document.activeElement.blur();
      delete S.borradores[clave];
      if (await pedir("POST", "/api/arbol", { scope: p.id, title, horizon: horizonte, parent: padre })) { S.borradores[clave] = title; pintar(); }
      else { S.semana = null; pintar(); }
    } }, campo, h("button", { class: "btn", type: "submit" }, "Añadir"));
  }

  function objetivo(p, o) {
    const logrado = o.status === "logrado";
    const b = (texto, status) => h("button", { class: "btn sm", type: "button", "aria-label": `${texto}: ${o.title}`, onclick: () => pedir("PATCH", `/api/arbol/${o.id}`, { if_version: o.version, status }) }, texto);
    const semanas = p.objetivos.filter((x) => x.parent === o.id);
    return h("div", { class: `obj-o ${o.horizon}${logrado ? " logrado" : ""}` },
      h("div", { class: "obj-cab" },
        h("span", { class: "tag" }, o.horizon === "mes" ? "Mes" : "Semana"),
        h("b", {}, o.title),
        h("span", { class: "obj-n" }, logrado ? "Logrado" : `${o.hechas}/${o.total}`)),
      o.total ? h("div", { class: "obj-barra" }, h("i", { style: `width:${Math.round((o.hechas / o.total) * 100)}%` })) : null,
      o.tareas.map((t) => tarea(p, t)),
      h("div", { class: "obj-acc" },
        logrado ? b("Reabrir", "activo") : [b("Logrado", "logrado"), b("Quitar", "abandonado")],
        !logrado && o.horizon === "mes" && S.semana !== o.id ? h("button", { class: "btn sm", type: "button", onclick: () => { S.semana = o.id; pintar(); } }, "+ Semana") : null),
      semanas.map((x) => objetivo(p, x)),
      S.semana === o.id ? alta(p, "semana", o.id, "Objetivo de la semana") : null);
  }

  function proyecto(p) {
    const raices = p.objetivos.filter((o) => !o.parent);
    return h("section", { class: "obj-p" },
      h("h2", {}, punto(p.color), p.nombre),
      raices.map((o) => objetivo(p, o)),
      alta(p, "mes", null, "Objetivo del mes"),
      p.sinObjetivo.length ? h("details", { class: "obj-sin", open: S.abierto === p.id, ontoggle: (ev) => { if (ev.target.open) S.abierto = p.id; else if (S.abierto === p.id) S.abierto = null; } },
        h("summary", {}, `Sin objetivo (${p.sinObjetivo.length})`), p.sinObjetivo.map((t) => tarea(p, t))) : null);
  }

  function pintar() {
    if (!S.datos) { poner(nodo, h("div", { class: S.error ? "empty" : "loading" }, S.error || "Cargando…")); return; }
    poner(nodo,
      S.aviso ? h("p", { class: "obj-aviso", role: "alert" }, S.aviso) : null,
      S.datos.proyectos.length ? S.datos.proyectos.map(proyecto) : h("p", { class: "empty" }, "Añade un proyecto y aquí podrás ponerle objetivos."));
  }

  // La ficha ya trae una fila «Objetivo» de solo lectura: con el desplegable delante, sobra.
  function sinRepetir(caja) {
    requestAnimationFrame(() => {
      const ficha = caja.closest(".sheet");
      for (const k of ficha ? ficha.querySelectorAll(".props > .k") : []) {
        if (k.textContent === /*tr*/"Objetivo") { k.hidden = true; k.nextElementSibling.hidden = true; }
      }
    });
  }

  // En la ficha de una tarea: de qué objetivo cuelga. Se rellena al llegar los datos; sin objetivos, no sale.
  BandejaExt.tarea({ panel(t) {
    const caja = h("div", { class: "obj-ficha" });
    const rellenar = () => {
      const p = S.datos && S.datos.proyectos.find((x) => x.id === t.scope);
      if (!p || !p.objetivos.length) return;
      const viva = p.objetivos.flatMap((o) => o.tareas).concat(p.sinObjetivo).find((x) => x.id === t.id);
      const fallo = S.fallos.get(t.id);
      // El fallo se recuerda: la ficha se repinta sola y el aviso no puede irse con ella.
      const alAcabar = (f) => { if (f) S.fallos.set(t.id, f); else S.fallos.delete(t.id); rellenar(); };
      poner(caja, h("label", {}, h("span", {}, "Cuelga del objetivo"), selector(p, { id: t.id, title: t.title, goal: viva ? viva.goal : t.goal }, alAcabar)),
        fallo ? h("p", { class: "obj-aviso", role: "alert" }, fallo) : null);
      sinRepetir(caja);
    };
    if (S.datos && Date.now() - S.ultimo < 10000) rellenar(); else cargar().then(rellenar);
    return caja;
  } });

  setInterval(() => { if (nodo.isConnected && !document.hidden && !S.ocupado && Date.now() - S.ultimo >= 15000) cargar(); }, 1000);

  BandejaExt.vista("objetivos", { montar(donde) { if (donde) donde.replaceWith(nodo); S.huella = ""; pintar(); cargar(); } });
})();
