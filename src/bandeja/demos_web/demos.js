"use strict";
// Vista «Demos»: una fila por proyecto y un botón. Si la demo no está preparada, la prepara Claude; si lo está,
// se enciende y se abre. El comando que se va a ejecutar se ve siempre antes de la primera vez, y al pulsar se
// manda la `firma` de lo que se veía. Lo demás (otro sitio, horas, cambiarla) va plegado en su fila.
(function () {
  const { api, h, poner } = BandejaExt;
  const D = window.SBDEMOS;
  const S = { datos: null, error: "", abierta: null, cambiar: false, ocupadas: new Set(), avisos: new Map(), horas: {}, notas: {}, pendiente: null, antes: undefined, pidiendo: null, ultimo: 0, huella: "" };
  const esteEquipo = ["localhost", "127.0.0.1", "[::1]", "::1"].includes(location.hostname);
  const hora = (iso) => {
    const d = new Date(iso), hm = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
    return d.toDateString() === new Date().toDateString() ? `a las ${hm}` : `el ${d.toLocaleDateString("es-ES", { day: "numeric", month: "short" })} a las ${hm}`;
  };
  const PASAJEROS = ["preparando", "arrancando"];
  const ORDEN = ["encendida", "arrancando", "preparando", "fallo", "apagada", "sin_preparar"];
  const PUNTO = { encendida: "ok", arrancando: "prog", preparando: "prog", fallo: "mal" };

  const nodo = h("div", { class: "dmo" });
  const cab = h("section", { class: "dmo-donde" });
  const lista = h("div", { class: "dmo-lista" });
  nodo.append(cab, lista);
  const elector = D.elector({ alElegir, alMover: () => { S.cambiar = true; if (S.antes === undefined) S.antes = (D.conf() || {}).sitio || null; } });
  elector.nodo.firstChild.setAttribute("aria-describedby", "dmo-pide");

  // --- acciones ---------------------------------------------------------------------------------------

  async function hacer(f, ruta, cuerpo, metodo) {
    if (S.ocupadas.has(f.id)) return;
    S.ocupadas.add(f.id); S.avisos.delete(f.id); pintar();
    try {
      const nueva = await api(`/api/demos/${encodeURIComponent(f.id)}${ruta}`, { metodo: metodo || "POST", cuerpo: cuerpo || {} });
      S.datos.demos = S.datos.demos.map((x) => (x.id === f.id ? nueva : x));
      if (ruta === "/preparar") delete S.notas[f.id];
    } catch (e) {
      S.avisos.set(f.id, { texto: e.status === 0 ? "Sin conexión con tu ordenador." : e.message || "No se pudo.", ocupada: !!(e.body && e.body.error === "ocupada"), parada: !!(e.body && e.body.error === "parada") });
      if (e.body && e.body.error === "sitio") S.cambiar = true;
    }
    S.ocupadas.delete(f.id);
    pintar();
  }
  const encender = (f, forzar) => hacer(f, "/encender", { horas: S.horas[f.id] || f.horas.defecto, ...(f.firma ? { firma: f.firma } : {}), ...(forzar ? { forzar: true } : {}) });
  const preparar = (f, nota) => {
    if (f.sitio) {
      if (S.pendiente && S.pendiente.id === f.id) S.pendiente = null;
      hacer(f, "/preparar", nota ? { nota } : {});
      return;
    }
    // Sin sitio elegido: se dice para qué se pregunta y, al elegir, se prepara sin volver a pulsar.
    S.pendiente = { id: f.id, nombre: f.nombre, nota };
    S.cambiar = true; S.abierta = null;
    pintar();
    cab.scrollIntoView({ block: "nearest" });
    enfocarSitio();
  };
  const enfocarSitio = () => { const n = cab.querySelector('.dmo-sitio[tabindex="0"]'); if (n) n.focus({ preventScroll: true }); };
  async function alElegir() {
    const p = S.pendiente;
    S.pendiente = null; S.antes = undefined; S.cambiar = false;
    await cargar(true);
    const f = p && S.datos && S.datos.demos.find((x) => x.id === p.id);
    // Si en el sitio elegido ya estaba preparada, no se rehace.
    if (f && f.sitio && f.estado === "sin_preparar") preparar(f, p.nota);
    enfocar(f ? `n:${f.id}` : "cambiar");
  }
  const arreglar = (f) => preparar(f, `No funciona: ${f.fallo || ""}${f.log ? ` Últimas líneas: ${f.log.slice(-600)}` : ""}`.trim());

  // --- una fila ---------------------------------------------------------------------------------------

  const soloAqui = (f) => /^http:\/\/localhost[:/]/.test(f.url || "") && !esteEquipo;
  function frase(f) {
    if (S.ocupadas.has(f.id)) return "Un momento…";
    if (f.estado === "preparando") return "Claude la está preparando. Puede tardar unos minutos.";
    if (f.estado === "arrancando") return "Arrancando… suele ser menos de un minuto.";
    if (f.estado === "fallo") return f.fallo || "No funciona.";
    if (f.estado === "sin_preparar") return f.fallo || "Claude la deja lista en unos minutos.";
    if (f.estado === "apagada") return f.nota || "Apagada";
    const donde = f.propia ? "" : D.sitio(f.sitio).corto;
    const hasta = f.until ? /*tr*/`se apaga ${hora(f.until)}` : /*tr*/"siempre encendida";
    return [soloAqui(f) ? "Ábrela en el ordenador de Scroll Builder" : donde, hasta, f.nota].filter(Boolean).join(" · ").replace(/^./, (c) => c.toUpperCase());
  }

  function botones(f) {
    const no = S.ocupadas.has(f.id);
    const b = (texto, fn, clase) => h("button", { class: `btn${clase || ""}`, type: "button", disabled: no, "aria-label": `${texto}: ${f.nombre}`, onclick: fn }, texto);
    const conversacion = () => b("Ver qué hace", () => BandejaExt.abrirSesion(f.sesion));
    const abrir = f.url && !soloAqui(f) ? h("a", { class: "btn", href: f.url, target: "_blank", rel: "noopener noreferrer", "aria-label": `Abrir la demo de ${f.nombre}` }, "Abrir ↗") : null;
    const apagar = f.sitio === "externo" ? null : b("Apagar", () => hacer(f, "/apagar"));
    if (f.estado === "encendida") return [abrir, apagar];
    if (f.estado === "arrancando") return [apagar];
    if (f.estado === "preparando") return [conversacion()];
    if (f.estado === "apagada") return [b("Activar", () => encender(f))];
    if (f.estado === "sin_preparar") return [f.fallo && f.sesion ? conversacion() : null, b("Preparar", () => preparar(f))];
    const activa = !!f.until, reintentar = f.propia || (f.sitio !== "externo" && f.receta);
    return [reintentar ? b("Reintentar", () => encender(f)) : null, activa ? apagar : null, activa || f.propia || !f.sitio ? null : b("Arreglar con Claude", () => arreglar(f))];
  }

  // El mismo comando en otra carpeta es otro programa: se aprueba viendo las dos cosas.
  const lugar = (f) => [f.receta.carpeta ? `en la carpeta ${f.receta.carpeta}` : "en la carpeta del proyecto", /*tr*/`puerto ${f.receta.puerto}`, f.receta.url ? `se abre en ${f.receta.url}` : ""].filter(Boolean).join(" · ");

  function detalle(f) {
    const partes = [];
    const quieta = !f.until && !PASAJEROS.includes(f.estado);
    if (f.log) partes.push(h("pre", { class: "dmo-log", tabindex: "0", "aria-label": "Últimas líneas de su salida" }, f.log));
    if (f.sitio !== "externo" && quieta && f.estado !== "sin_preparar") {
      const horas = [1, 2, 4, 8, 12, 24].filter((n) => n <= f.horas.max);
      const elegida = S.horas[f.id] || f.horas.defecto;
      partes.push(h("label", { class: "dmo-op" }, h("span", {}, "Se apaga sola tras"),
        h("select", { onchange: (ev) => { S.horas[f.id] = Number(ev.target.value); } }, ...horas.map((n) => h("option", { value: String(n), selected: n === elegida }, n === 1 ? "1 hora" : `${n} horas`)))));
    }
    if (!f.propia) {
      const opciones = [[null, "Como todos"], ...D.SITIOS.map((s) => [s.id, s.nombre])];
      const actual = f.sitioPropio ? f.sitio : null;
      if (quieta) partes.push(h("label", { class: "dmo-op" }, h("span", {}, "Corre en"),
        h("select", { "aria-label": `Dónde corre ${f.nombre}`, "data-foco": `c:${f.id}`, onchange: (ev) => hacer(f, "", { sitio: ev.target.value || null }, "PUT") },
          ...opciones.map(([id, nombre]) => h("option", { value: id || "", selected: id === actual }, nombre)))));
      if (f.receta) {
        const r = f.receta;
        // Sin aprobar, el comando ya está a la vista encima: no se repite.
        if (!porAprobar(f)) partes.push(h("div", { class: "dmo-op" }, h("span", {}, r.comando ? "Ejecuta" : "Dirección"), h("code", {}, r.comando || r.url), r.comando ? h("span", {}, lugar(f)) : null));
        if (quieta) {
          const nota = h("input", { class: "dmo-in", type: "text", placeholder: "Qué cambiar", "aria-label": `Qué cambiar en la demo de ${f.nombre}`, value: S.notas[f.id] || "", oninput: (ev) => { S.notas[f.id] = ev.target.value; } });
          partes.push(h("form", { class: "dmo-campo dmo-cambio", onsubmit: (ev) => { ev.preventDefault(); preparar(f, nota.value.trim()); } }, nota, h("button", { class: "btn", type: "submit", disabled: S.ocupadas.has(f.id) }, "Cambiar con Claude")));
        }
      }
      if (f.sesion) partes.push(h("button", { class: "tlink", type: "button", onclick: () => BandejaExt.abrirSesion(f.sesion) }, "Ver la conversación donde se preparó"));
    }
    const caja = h("div", { class: "dmo-detalle", id: `dmo-${f.id}` }, ...partes);
    const panel = f.propia && D.paneles.get(f.propia);
    if (panel) { const sitio = h("div", {}); caja.append(sitio); panel.montar(sitio, f); }
    return caja;
  }

  // Lo que se va a ejecutar, a la vista mientras no lo haya aprobado (también si Claude lo cambió).
  const porAprobar = (f) => !!(f.receta && f.receta.comando && !f.aprobada && ["apagada", "fallo"].includes(f.estado));

  function fila(f) {
    const abierta = S.abierta === f.id, aviso = S.avisos.get(f.id);
    return h("article", { class: `dmo-fila${abierta ? " abierta" : ""}`, "data-demo": f.id, "data-estado": f.estado },
      h("div", { class: "dmo-linea" },
        h("button", { class: "dmo-nombre", type: "button", "aria-expanded": String(abierta), "data-foco": `n:${f.id}`, onclick: () => { if (abierta) { plegar(f.id); return; } const habia = !!S.abierta; S.abierta = f.id; pintar(); if (!habia && estrecho.matches && window.SBT) window.SBT.nav(); } },
          h("span", { class: `dmo-punto ${PUNTO[f.estado] || ""}`, "aria-hidden": "true" }),
          h("span", { class: "dmo-t" }, h("b", {}, f.nombre), h("small", { class: f.estado === "fallo" ? "mal" : "" }, frase(f))),
          h("span", { class: "dmo-mas", "aria-hidden": "true" }, "›")),
        h("div", { class: "dmo-bot" }, ...botones(f))),
      porAprobar(f) ? h("p", { class: "dmo-ejecuta" }, `Al activarla se ejecutará ${f.sitio === "servidor" ? `en ${S.datos.servidor}` : "en este equipo"}: `, h("code", {}, f.receta.comando), ` (${lugar(f)})`) : null,
      aviso ? h("div", { class: "dmo-aviso mal", role: "alert" }, h("span", {}, aviso.texto), aviso.ocupada ? h("button", { class: "btn sm", type: "button", onclick: () => encender(f, true) }, "Encender igualmente") : null,
        aviso.parada ? h("button", { class: "btn sm", type: "button", onclick: () => hacer(f, "/apagar", { olvidar: true }) }, "Darla por apagada") : null,
        aviso.parada ? h("small", {}, "Puede seguir corriendo en el servidor hasta 24 horas.") : null) : null,
      abierta ? detalle(f) : null);
  }

  // --- pintar -----------------------------------------------------------------------------------------

  async function dejarlo() {
    const antes = S.antes;
    S.antes = undefined; S.cambiar = false; S.pendiente = null;
    elector.cerrar(); pintar(); enfocar("cambiar");
    if (antes) { await elector.restaurar(antes); await cargar(true); }
  }

  function pintarDonde() {
    const d = S.datos, s = d && D.sitio(d.sitio);
    if (!d) { poner(cab); return; }
    if (s && !S.cambiar) {
      poner(cab, h("p", { class: "dmo-ahora" }, "Tus demos corren ", h("b", {}, s.id === "servidor" ? `en ${d.servidor}` : s.corto.toLowerCase()), "."),
        h("button", { class: "tlink", type: "button", "data-foco": "cambiar", onclick: () => { S.cambiar = true; pintar(); enfocarSitio(); } }, "Cambiar"));
      return;
    }
    poner(cab, h("div", { class: "dmo-pregunta" }, h("h2", { id: "dmo-pide" }, S.pendiente ? `Elige dónde corre y Claude prepara ${S.pendiente.nombre}` : "¿Dónde corren tus demos?"),
      s && S.antes !== null ? h("button", { class: "tlink", type: "button", "data-foco": "dejar", onclick: dejarlo }, "Dejarlo como está") : null), elector.nodo);
  }

  // Con algo a medias (la nota, el servidor, un desplegable) no se repinta encima; el siguiente sondeo lo hará.
  const enUso = () => { const a = document.activeElement; return !!(a && nodo.contains(a) && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName)); };

  // Repintar rehace los botones: el foco del teclado se devuelve al mismo, o al nombre de su fila si ya no está.
  function enfocar(clave, fila) {
    const todos = [...nodo.querySelectorAll("[data-foco], [aria-label]")];
    const n = todos.find((x) => (x.dataset.foco || x.getAttribute("aria-label")) === clave && !x.disabled) || (fila && todos.find((x) => x.dataset.foco === `n:${fila}`));
    if (n && n !== document.activeElement) n.focus({ preventScroll: true });
  }

  // En el móvil, una demo abierta se ve sola: es un nivel del historial.
  const estrecho = window.matchMedia("(max-width:760px), (max-width:1000px) and (max-height:500px) and (pointer:coarse)");
  const cerrarFila = (id) => () => { S.abierta = null; pintar(); enfocar(`n:${id}`); };
  const plegar = (id) => (window.SBT && estrecho.matches ? window.SBT.subir(cerrarFila(id)) : cerrarFila(id)());

  function pintar() {
    const activo = nodo.contains(document.activeElement) ? document.activeElement : null;
    const foco = activo && (activo.dataset.foco || activo.getAttribute("aria-label"));
    const enFila = activo && activo.closest("[data-demo]") ? activo.closest("[data-demo]").dataset.demo : null;
    cab.classList.toggle("elige", !!S.datos && (S.cambiar || !S.datos.sitio));
    pintarDonde();
    if (!S.datos) {
      poner(lista, S.error ? h("div", { class: "empty" }, S.error, " ", h("button", { class: "btn sm", type: "button", onclick: () => cargar(true) }, "Reintentar")) : h("div", { class: "loading" }, "Cargando tus demos…"));
      return;
    }
    const filas = [...S.datos.demos].sort((a, b) => ORDEN.indexOf(a.estado) - ORDEN.indexOf(b.estado) || a.nombre.localeCompare(b.nombre, "es"));
    const con = filas.filter((f) => f.estado !== "sin_preparar"), sin = filas.filter((f) => f.estado === "sin_preparar");
    // En el móvil, abrir una fila deja sola esa demo: así cabe sin desplazarse, haya las que haya.
    const sola = filas.some((f) => f.id === S.abierta) ? S.abierta : null;
    nodo.classList.toggle("una", !!sola);
    poner(lista,
      sola ? h("button", { class: "tlink dmo-volver", type: "button", "data-foco": "volver", onclick: () => plegar(sola) }, "‹ Todas las demos") : null,
      !filas.length ? h("div", { class: "empty box" }, "Añade un proyecto en Chat y aquí podrás enseñarlo con un botón.") : null,
      con.length ? h("section", { class: "dmo-caja", "aria-label": "Tus demos" }, ...con.map(fila)) : null,
      sin.length ? h("h3", { class: "dmo-grupo" }, "Sin demo todavía") : null,
      sin.length ? h("section", { class: "dmo-caja", "aria-label": "Sin demo todavía" }, ...sin.map(fila)) : null);
    if (foco) enfocar(foco, enFila);
  }

  async function cargar(forzar) {
    if (S.pidiendo) { await S.pidiendo; if (!forzar) return; } // tras un cambio hace falta leer otra vez
    S.ultimo = Date.now();
    let fin;
    S.pidiendo = new Promise((r) => { fin = r; });
    try {
      const d = await api("/api/demos");
      const previa = (x) => (S.ocupadas.has(x.id) && S.datos && S.datos.demos.find((y) => y.id === x.id)) || x;
      S.datos = { ...d, demos: d.demos.map(previa) }; S.error = "";
    }
    catch (e) { S.error = e.status === 0 ? "Sin conexión con tu ordenador." : "No se pudieron cargar las demos."; }
    S.pidiendo = null; fin();
    const huella = JSON.stringify([S.datos, S.error]);
    if (forzar || (huella !== S.huella && !enUso())) { S.huella = huella; pintar(); }
  }

  setInterval(() => {
    if (!nodo.isConnected || document.hidden) return;
    const deprisa = S.datos && S.datos.demos.some((f) => PASAJEROS.includes(f.estado));
    if (Date.now() - S.ultimo >= (deprisa ? 3000 : 15000)) cargar();
  }, 1000);

  BandejaExt.vista("demo", { nivel: () => (estrecho.matches && S.abierta) || null, ponerNivel(p) { if (estrecho.matches && (p || null) !== S.abierta) { S.abierta = p || null; pintar(); } }, montar(donde) { if (donde) donde.replaceWith(nodo); S.pendiente = null; S.antes = undefined; S.cambiar = false; pintar(); cargar(true); } });
})();
