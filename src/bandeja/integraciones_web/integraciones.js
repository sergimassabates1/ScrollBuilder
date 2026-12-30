"use strict";
// Vista «Integraciones» de la bandeja (rehecha): un cajón de tarjetas pequeñas,
// agrupadas por categoría (la dice el catálogo del servidor). Cada tarjeta lleva su logo, qué
// aporta, su estado y, en el suelo, la barra fina del gasto del mes frente al tope (en Claude, el uso
// semanal). Al tocarla se abre su detalle (hoja inferior en el móvil, panel a la derecha en el PC)
// con el alta guiada en 3 pasos, el formulario y el resultado de la prueba.
// Estilo del DESIGN.md: bordes duros, sin sombras ni degradados; emergen como mucho 3 tarjetas; el pulso
// sale solo en «Guardar», la acción principal. La clave se pega en un campo de contraseña y no
// vuelve nunca: la API solo da «…» y los 4 últimos caracteres. Todo texto con textContent (CSP).
// El nodo es persistente (lo monta app.js en el hueco de la vista), como el de Autonomía.
(function () {
  const { api, h, poner, hace } = BandejaExt;
  const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro(); // tras el login (la web del paquete)
  const S = { pendientes: [], datos: null, error: "", cargando: null, pendiente: false, pendienteTras: false, cuando: 0, entra: false, abierta: null, avisos: {}, borradores: {}, comparar: {} };

  const ESTADO = {
    uso: { txt: "En uso", clase: "uso" },
    conectado: { txt: "Conectado", clase: "ok" },
    "sin-clave": { txt: "Sin conectar", clase: "nd" },
    error: { txt: "Error", clase: "mal" },
    "sin-datos": { txt: "Sin datos aún", clase: "nd" },
    apagado: { txt: "No está abierto", clase: "nd" },
  };
  const nf = (v, dec = 2) => Number(v || 0).toLocaleString("es-ES", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  const eur = (v) => `${nf(v)} €`;
  const eurCorto = (v) => `${nf(v, Number.isInteger(Number(v)) ? 0 : 2)} €`; // «30 €», «12,50 €»
  const usd = (v) => `${nf(v, Number.isInteger(Number(v)) ? 0 : 2)} $`;
  const pct = (v) => `${nf((Number(v) || 0) * 100, 0)} %`;
  const quieto = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const imagenes = () => (S.datos ? S.datos.proveedores.filter((f) => f.tipo === "imagen") : []);
  const esIA = (f) => f.tipo === "modelos"; // OpenCode: solo clave; el orden de modelos va en Ajustes
  const esCuenta = (f) => f.tipo === "cuenta"; // Gmail: se conecta con Google (OAuth), no con una clave
  const esRed = (f) => f.tipo === "red"; // X y LinkedIn: su hoja es la de redes.js, la misma que abre un plugin
  const esServidor = (f) => f.tipo === "servidor"; // modelos en este equipo (Atomic Chat, Ollama)
  const cuantos = (n) => `${n} ${n === 1 ? "modelo" : "modelos"}`;
  const esLocal = (f) => !!f.urlBase; // un servidor propio de imágenes: dirección en vez de clave, gratis
  const esVoz = (f) => !!f.gastoUrl; // Gemini Live: tope en euros y gasto estimado por tokens
  const fila = (id) => (S.datos ? S.datos.proveedores.find((f) => f.id === id) : null);
  const apagada = (f) => !f.soloLectura && f.estado === "sin-clave";
  const estadoDe = (f) => (f.estado === "conectado" && f.activo ? "uso" : f.estado);

  const nodo = h("div", { class: "in" });
  const resumen = h("p", { class: "in-resumen" });
  const cabeza = h("header", { class: "in-cab" }, resumen);
  const cuerpo = h("div", { class: "in-cuerpo" });
  const pie = h("p", { class: "in-pie", role: "status" });
  nodo.append(cabeza, cuerpo, pie);

  // --- piezas ---------------------------------------------------------------------------------------

  // El logo es un SVG de una tinta usado como máscara: toma el color de la marca (o el del texto) y,
  // sin conectar, el gris. Solo se aceptan ficheros .svg de una carpeta `logos` de una extensión.
  function logo(f, tam) {
    const el = h("span", { class: "in-logo", role: "img", "aria-label": `Logo de ${f.nombre}` });
    el.style.setProperty("--tam", `${tam}px`);
    if (/^[a-z0-9-]+\.svg$/.test(f.logo || "") && /^\/ext\/[a-z0-9_-]+\/logos\/[a-z0-9-]+\.svg$/.test(f.logoUrl || "")) el.style.setProperty("--logo", `url("${f.logoUrl}")`);
    else { el.classList.add("letra"); el.textContent = String(f.nombre || "?").slice(0, 1); }
    if (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(f.color || "")) el.style.setProperty("--marca", f.color);
    return el;
  }

  function pill(f) {
    const e = ESTADO[estadoDe(f)] || ESTADO["sin-clave"];
    return h("span", { class: `in-estado ${e.clase}` }, h("span", { class: "in-punto", "aria-hidden": "true" }), e.txt);
  }

  // Barra fina: gasto del mes frente al tope (o el uso semanal de Claude), en el suelo.
  function barra(frac, etiqueta) {
    const p = Math.max(0, Math.min(1, Number(frac) || 0)) * 100;
    const clase = p >= 90 ? " lleno" : p >= 70 ? " alto" : "";
    return h("span", { class: `in-barra${clase}`, role: "img", "aria-label": etiqueta },
      h("span", { style: `width:${p.toFixed(1)}%` }));
  }

  const fracGasto = (f) => (Number(f.topeEur) ? (f.gastoMesEur || 0) / Number(f.topeEur) : 0);
  const usoClaude = (f) => (f.uso && typeof f.uso.semanal === "number" ? f.uso.semanal : null);

  // El pulso de la firma: una onda fina que corre por el suelo desde el botón y se apaga.
  function pulso(boton, suelo) {
    if (quieto()) {
      suelo.classList.add("marcado");
      setTimeout(() => suelo.classList.remove("marcado"), 300);
      return;
    }
    const r = boton.getBoundingClientRect(), base = suelo.getBoundingClientRect();
    const onda = h("span", { class: "in-onda", style: `left:${r.left - base.left + r.width / 2}px;top:${r.bottom - base.top}px` });
    const capa = h("span", { class: "in-ondas", "aria-hidden": "true" }, onda);
    suelo.append(capa);
    onda.addEventListener("animationend", () => capa.remove());
  }

  function aviso(id, texto, tono) {
    S.avisos[id] = texto ? { texto, tono: tono || "" } : null;
  }

  // --- la cuadrícula ---------------------------------------------------------------------------------

  function tarjeta(f, i) {
    const off = apagada(f);
    const entra = S.entra && !quieto() && i < 3; // como mucho 3 escalonadas: el resto ya está ahí
    let pieT;
    if (esServidor(f)) {
      pieT = [h("span", { class: "in-cifra" }, f.servidos.length ? /*tr*/`${cuantos(f.servidos.length)} · gratis` : "Cómo activarlo"),
        barra(0, "Sin gasto: corre en tu equipo")];
    } else if (f.soloLectura) {
      const u = usoClaude(f);
      pieT = [h("span", { class: "in-cifra" }, u === null ? "Sin medida aún" : `${pct(u)} de la semana`),
        barra(u || 0, u === null ? "Uso semanal sin medir" : `Uso semanal: ${pct(u)}`)];
    } else if (off) {
      pieT = [h("span", { class: "in-conectar" }, "Conectar"), barra(0, esIA(f) ? "No está conectada" : "Sin gasto: no está conectada")];
    } else if (esRed(f)) {
      pieT = [h("span", { class: "in-cifra" }, f.cuentas.map((c) => c.usuario).join(", ")), barra(0, "Cada publicación la confirmas tú")];
    } else if (esCuenta(f)) {
      const n = (S.pendientes || []).length;
      pieT = [h("span", { class: "in-cifra" }, f.cuenta || "Cuenta conectada", n ? h("b", {}, ` · ${n} por confirmar`) : null), barra(0, "Sin gasto en euros")];
    } else if (esVoz(f)) {
      pieT = [h("span", { class: "in-cifra" }, h("b", {}, nf(f.gastoMesEur)), ` / ${eurCorto(f.topeEur)}`),
        barra(fracGasto(f), `Gasto estimado del mes: ${eur(f.gastoMesEur)} de ${eurCorto(f.topeEur)}`)];
    } else if (esLocal(f)) {
      pieT = [h("span", { class: "in-cifra" }, "Gratis, en tu equipo"), barra(0, "Sin gasto: genera tu servidor")];
    } else if (esIA(f)) {
      pieT = [h("span", { class: "in-cifra" }, f.detalle || "Clave guardada"), barra(0, "Sin gasto en euros: va por la suscripción o los créditos de OpenCode")];
    } else {
      pieT = [h("span", { class: "in-cifra" }, h("b", {}, nf(f.gastoMesEur)), ` / ${eurCorto(f.topeEur)}`),
        barra(fracGasto(f), `Gasto del mes: ${eur(f.gastoMesEur)} de ${eurCorto(f.topeEur)}`)];
    }
    return h("button", {
      class: `in-card${off ? " off" : ""}${entra ? " entra" : ""}`, type: "button", "data-id": f.id, "aria-haspopup": "dialog",
      style: entra ? `animation-delay:${i * 50}ms` : null, onclick: () => abrir(f.id),
    },
      h("span", { class: "in-card-top" }, logo(f, 36), pill(f)),
      h("b", { class: "in-card-n" }, f.nombre),
      h("span", { class: "in-card-d" }, f.descripcion || ""),
      h("span", { class: "in-card-pie" }, ...pieT));
  }

  function pintarResumen() {
    const conectadas = S.datos.proveedores.filter((f) => f.estado === "conectado").length;
    const gasto = imagenes().reduce((s, f) => s + (Number(f.gastoMesEur) || 0), 0);
    const tope = imagenes().filter((f) => f.clave).reduce((s, f) => s + (Number(f.topeEur) || 0), 0);
    poner(resumen,
      h("b", {}, `${conectadas} ${conectadas === 1 ? "conectada" : "conectadas"}`),
      h("span", { class: "in-sep", "aria-hidden": "true" }, " · "),
      h("b", {}, eur(gasto)), tope ? ` de ${eurCorto(tope)} este mes` : " este mes");
  }

  // Calidad frente a precio (web/pareto.js), a la vista bajo las tarjetas: una pestaña por tipo de
  // modelo. El nodo se conserva entre repintados para no volver a pedir ni redibujar el gráfico.
  const PESTANAS = [["imagen", "Imágenes"], ["codigo", "Código"]];
  let comparativa = null;
  let deImagen = null, marcado = ""; // el gráfico de imágenes de la página y lo que marca como elegido

  const enUso = () => {
    const f = imagenes().find((x) => x.activo);
    return f && !esLocal(f) ? { proveedor: f.id, modelo: f.modelo } : null;
  };

  // Tras guardar o desconectar, el «Elegido» de la página sigue a lo que se usa de verdad.
  function marcarEnUso() {
    const o = enUso(), clave = JSON.stringify(o);
    if (!deImagen || clave === marcado) return;
    marcado = clave;
    deImagen.elegir(o);
  }

  function graficoDe(tipo, caja) {
    if (tipo === "codigo") { window.SBPareto.montar(caja, { grafico: "codigo" }); return; }
    marcado = JSON.stringify(enUso());
    deImagen = window.SBPareto.montar(caja, {
      grafico: "imagen",
      elegido: enUso(),
      // Tocar un modelo elegible abre la ficha de su proveedor con ese modelo puesto: nada se guarda solo.
      alElegir(_id, o) {
        if (!fila(o.proveedor)) return;
        abrir(o.proveedor);
        const b = S.borradores[o.proveedor];
        if (!b || !o.modelo) return;
        b.modelo = o.modelo;
        if (S.comparar[o.proveedor]) S.comparar[o.proveedor].elegir(o); // el gráfico de la ficha marca el mismo
        pintarHoja();
      },
    });
  }

  function seccionComparar() {
    if (!window.SBPareto) return null;
    if (comparativa) return comparativa;
    const cajas = new Map();
    const botones = PESTANAS.map(([tipo, nombre]) => h("button", { type: "button", class: "btn sm", "data-tipo": tipo, "aria-pressed": "false" }, nombre));
    const hueco = h("div", { class: "in-comparar-hueco" });
    const ver = (tipo) => {
      for (const b of botones) {
        const si = b.dataset.tipo === tipo;
        b.setAttribute("aria-pressed", String(si));
        b.classList.toggle("pri", si);
      }
      for (const [t, c] of cajas) c.hidden = t !== tipo;
      if (cajas.has(tipo)) return;
      const caja = h("div", {});
      cajas.set(tipo, caja);
      hueco.append(caja);
      graficoDe(tipo, caja);
    };
    for (const b of botones) b.addEventListener("click", () => ver(b.dataset.tipo));
    comparativa = h("section", { class: "in-grupo in-comparar", "aria-label": "Comparar modelos" },
      h("h2", { class: "in-grupo-t" }, "Comparar modelos"),
      h("div", { class: "in-comparar-tabs", role: "group", "aria-label": "Tipo de modelo" }, ...botones),
      hueco);
    ver("imagen");
    return comparativa;
  }

  function pintar() {
    if (!S.datos) { poner(resumen); poner(cuerpo, h("div", { class: S.error ? "empty" : "loading" }, S.error || "Cargando las integraciones…")); poner(pie); return; }
    pintarResumen();
    const grupos = new Map(); // en el orden del catálogo
    for (const f of S.datos.proveedores) {
      const g = f.categoria || "Otras";
      if (!grupos.has(g)) grupos.set(g, []);
      grupos.get(g).push(f);
    }
    let i = 0;
    poner(cuerpo, ...[...grupos].map(([nombre, filas]) => h("section", { class: "in-grupo", "aria-label": nombre },
      h("h2", { class: "in-grupo-t" }, nombre, h("small", {}, String(filas.length))),
      h("div", { class: "in-rejilla" }, ...filas.map((f) => tarjeta(f, i++))))));
    const comparar = seccionComparar();
    if (comparar && !comparar.isConnected) cuerpo.append(comparar);
    marcarEnUso();
    S.entra = false; // solo emerge la primera vez: los repintados no se mueven
    poner(pie, `Gasto del mes ${S.datos.mes || ""} según el registro de cada llamada (estimado si el proveedor no da el coste). Al llegar al tope, la generación falla sin gastar. Las claves se guardan solo en este PC y no se vuelven a enseñar.`);
  }

  // --- el detalle: hoja inferior en el móvil, panel en el PC ----------------------------------------

  const fondo = h("div", { class: "in-ov", hidden: true });
  const hoja = h("div", { class: "in-hoja", role: "dialog", "aria-modal": "true", "aria-labelledby": "in-hoja-t", tabindex: "-1" });
  fondo.append(hoja);
  fondo.addEventListener("click", (ev) => { if (ev.target === fondo) cerrar(false); });
  let empujada = false, origen = null, inertes = [];

  // Mientras la hoja está abierta, el resto de la página es inerte: el foco (Tab) no sale de ella.
  function aislar(si) {
    if (si) {
      inertes = [...document.body.children].filter((c) => c !== fondo && !c.inert);
      for (const c of inertes) c.inert = true;
    } else {
      for (const c of inertes) c.inert = false;
      inertes = [];
    }
  }

  function tecla(ev) { if (ev.key === "Escape" && S.abierta) { ev.preventDefault(); cerrar(false); } }

  function abrir(id) {
    if (!fila(id)) return;
    if (esRed(fila(id))) { if (window.SBRedes) window.SBRedes.conectar(id).then(() => cargar(true)); return; }
    origen = document.activeElement;
    S.abierta = id;
    if (!fondo.isConnected) document.body.append(fondo);
    fondo.hidden = false;
    aislar(true);
    hoja.classList.toggle("entra", !quieto());
    pintarHoja();
    document.addEventListener("keydown", tecla);
    // Atrás (el gesto del móvil) cierra la hoja: deja su entrada en el historial, como visuales.js.
    try { history.pushState({ ...(history.state || {}), sbIntegracion: id }, ""); empujada = true; } catch (_) { empujada = false; }
    hoja.focus({ preventScroll: true });
  }

  function cerrar(desdeAtras) {
    if (!S.abierta) return;
    const id = S.abierta;
    S.abierta = null;
    delete S.borradores[id]; // lo pegado y no guardado no se queda en la página
    delete S.comparar[id];
    delete S.avisos[id];
    fondo.hidden = true;
    poner(hoja);
    aislar(false);
    document.removeEventListener("keydown", tecla);
    if (empujada && !desdeAtras) { empujada = false; history.back(); }
    empujada = false;
    if (origen && origen.isConnected && origen.focus) origen.focus({ preventScroll: true });
    else { const c = nodo.querySelector(`.in-card[data-id="${CSS.escape(id)}"]`); if (c) c.focus({ preventScroll: true }); }
  }
  window.addEventListener("popstate", () => { if (S.abierta) { empujada = false; cerrar(true); } });

  function cabHoja(f) {
    const x = h("button", { class: "in-x sb-volver", type: "button", "aria-label": "Cerrar", onclick: () => cerrar(false) }, "‹");
    return h("header", { class: `in-hoja-cab${apagada(f) ? " off" : ""}` }, x,
      logo(f, 48),
      h("div", { class: "in-hoja-tit" }, h("h2", { id: "in-hoja-t" }, f.nombre), h("p", {}, f.descripcion || "")),
      pill(f));
  }

  function hojaClaude(f) {
    const u = usoClaude(f), w = f.uso || {};
    const renueva = w.resetsAt ? ` · se renueva el ${new Date(w.resetsAt).toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "short" })}` : "";
    return [cabHoja(f),
      h("div", { class: "in-hoja-cuerpo" },
        h("section", { class: "in-gasto" },
          h("span", { class: "in-lab" }, "Uso semanal de la suscripción"),
          h("span", { class: "in-grande" }, h("b", {}, u === null ? "—" : pct(u)), h("small", {}, renueva)),
          barra(u || 0, u === null ? "Uso semanal sin medir" : `Uso semanal: ${pct(u)}`)),
        h("p", { class: "in-texto" }, "Claude va por tu suscripción: usa el login de Claude Code de este PC, así que no lleva clave ni tope en euros. Lo que se mide es el uso de la semana."),
        w.at ? h("p", { class: "in-sutil" }, `Medido ${hace(w.at)}.`) : h("p", { class: "in-sutil" }, "Aún no hay medida del uso semanal."))];
  }

  // Un programa de modelos en este equipo: dónde escucha, qué sirve y cómo ponerlo en marcha.
  function hojaServidor(f) {
    const otra = h("button", { class: "btn", type: "button", onclick: async (ev) => { ev.currentTarget.disabled = true; await cargar(true); } }, "Comprobar de nuevo");
    return [cabHoja(f),
      h("div", { class: "in-hoja-cuerpo" },
        h("section", { class: "in-gasto" },
          h("span", { class: "in-lab" }, f.servidos.length ? "Modelos listos para elegir" : f.estado === "apagado" ? "No responde" : "Abierto, sin modelos de chat"),
          ...(f.servidos.length ? f.servidos.map((m) => h("p", { class: "in-sutil" }, m)) : []),
          h("p", { class: "in-sutil" }, `Dirección: ${f.direccion}`)),
        h("p", { class: "in-texto" }, "Gratis y en tu equipo. Si eliges uno y está apagado, la conversación avisa: nunca pasa sola a un modelo de la nube."),
        f.alta && f.alta.length ? h("section", { class: "in-alta" }, h("h3", { class: "in-lab" }, "Cómo se pone en marcha"),
          h("ol", { class: "in-pasos" }, ...f.alta.map((p, n) => h("li", {}, h("span", { class: "in-num", "aria-hidden": "true" }, String(n + 1)),
            h("span", { class: "in-paso-t" }, p.texto, p.enlace && /^https:\/\//.test(p.enlace)
              ? h("a", { href: p.enlace, target: "_blank", rel: "noopener noreferrer" }, `${p.enlace.replace(/^https:\/\//, "")} ↗`) : null))))) : null,
        h("div", { class: "in-acts" }, otra))];
  }

  function pasosAlta(f) {
    const pasos = Array.isArray(f.alta) ? f.alta : [];
    if (!pasos.length) return null;
    const lista = h("ol", { class: "in-pasos" }, ...pasos.map((p, n) => h("li", {},
      h("span", { class: "in-num", "aria-hidden": "true" }, String(n + 1)),
      h("span", { class: "in-paso-t" }, p.texto,
        p.enlace && /^https:\/\//.test(p.enlace)
          ? h("a", { href: p.enlace, target: "_blank", rel: "noopener noreferrer" }, `${p.enlace.replace(/^https:\/\//, "")} ↗`)
          : null))));
    if (apagada(f)) return h("section", { class: "in-alta" }, h("h3", { class: "in-lab" }, `Alta en ${pasos.length} pasos`), lista);
    // Ya conectada: los pasos quedan plegados (sirven para cambiar la clave).
    return h("details", { class: "in-alta" }, h("summary", { class: "in-lab" }, esLocal(f) ? "Cómo montar el servidor" : "Cómo sacar otra clave"), lista);
  }

  // Gmail: correo + contraseña de aplicación de Google. Leer es libre; enviar solo con el botón de aquí.
  function hojaGmail(f) {
    const conectada = f.estado !== "sin-clave";
    const b = S.borradores[f.id] || (S.borradores[f.id] = { email: f.cuenta || "", clave: "" });
    const emailIn = h("input", { class: "in-clave", type: "email", autocomplete: "off", spellcheck: "false", autocapitalize: "none",
      placeholder: /*tr*/"tucorreo@ejemplo.com", "aria-label": "Correo de Gmail" });
    emailIn.value = b.email;
    emailIn.addEventListener("input", () => { b.email = emailIn.value; });
    const claveIn = h("input", { class: "in-clave", type: "password", autocomplete: "off", spellcheck: "false", autocapitalize: "none",
      placeholder: f.clave ? `Guardada ${f.clave} · pega otra para cambiarla` : "Contraseña de aplicación (16 letras)", "aria-label": "Contraseña de aplicación de Google" });
    claveIn.value = b.clave;
    claveIn.addEventListener("input", () => { b.clave = claveIn.value; });
    const guardar = h("button", { class: "btn pri in-guardar", type: "button" }, conectada ? "Guardar" : "Guardar y conectar");
    const probar = h("button", { class: "btn", type: "button", disabled: !conectada }, "Probar");
    const quitar = h("button", { class: "in-quitar", type: "button", disabled: !conectada }, "Desconectar");
    const a = S.avisos[f.id] || (f.error ? { texto: `No conecta: ${f.error}`, tono: "mal" } : null);
    const res = h("p", { class: `in-res${a && a.tono ? ` ${a.tono}` : ""}`, role: "status", "aria-live": "polite", tabindex: "-1" }, a ? a.texto : "");
    const botones = [guardar, probar, quitar];
    async function enviar(texto, fn) {
      for (const x of botones) x.disabled = true;
      res.className = "in-res"; res.textContent = texto;
      try { await fn(); } catch (e) { aviso(f.id, (e && e.message) || "No se pudo.", "mal"); }
      await cargar(true);
    }
    async function probarAhora() {
      const r = await api(`/api/integraciones/${encodeURIComponent(f.id)}/probar`, { metodo: "POST" });
      aviso(f.id, r.ok ? `${r.detalle} ✓` : `No conecta: ${r.detalle}`, r.ok ? "ok" : "mal");
    }
    guardar.addEventListener("click", () => {
      const datos = {};
      if (b.email.trim() && b.email.trim().toLowerCase() !== f.cuenta) datos.email = b.email.trim();
      if (b.clave.trim()) datos.clave = b.clave.trim();
      if (!conectada && !(b.email.trim() && datos.clave)) { aviso(f.id, "Pega el correo y la contraseña de aplicación.", "mal"); pintarHoja(); return; }
      if (!Object.keys(datos).length) { aviso(f.id, "No hay nada que guardar."); pintarHoja(); return; }
      pulso(guardar, hoja);
      enviar("Guardando y probando…", async () => {
        await api(`/api/integraciones/${encodeURIComponent(f.id)}`, { metodo: "POST", cuerpo: datos });
        delete S.borradores[f.id];
        aviso(f.id, "Guardado.", "ok");
        await probarAhora();
      });
    });
    probar.addEventListener("click", () => enviar("Probando…", probarAhora));
    let armado = 0;
    quitar.addEventListener("click", () => {
      if (!armado) {
        quitar.textContent = "¿Seguro? Toca otra vez para desconectar";
        quitar.classList.add("armado");
        armado = setTimeout(() => { armado = 0; quitar.textContent = "Desconectar"; quitar.classList.remove("armado"); }, 4000);
        return;
      }
      clearTimeout(armado); armado = 0;
      enviar("Desconectando…", async () => {
        await api(`/api/integraciones/${encodeURIComponent(f.id)}`, { metodo: "DELETE" });
        delete S.borradores[f.id];
        aviso(f.id, "Desconectado: se borró la contraseña de este PC. Para que deje de valer también en Google, bórrala en myaccount.google.com/apppasswords.");
      });
    });
    const estado = conectada
      ? h("section", { class: "in-gasto" },
        h("span", { class: "in-lab" }, "Cuenta conectada"),
        h("span", { class: "in-grande" }, h("b", {}, f.cuenta || "—")),
        h("p", { class: "in-sutil" }, "El equipo puede buscar y leer tu correo (sin marcarlo como leído). Para enviar uno, lo prepara y te aparece aquí abajo: sale solo cuando tú pulsas «Enviar»."),
        f.detalle ? h("p", { class: "in-sutil" }, `Última prueba: ${f.detalle}`) : null)
      : h("p", { class: "in-texto" }, "Conecta tu Gmail con una contraseña de aplicación de Google (sin pasar por Google Cloud). Se guarda solo en este PC. Ojo: da acceso a todo el buzón; por eso enviar siempre pide tu confirmación.");
    const form = h("section", { class: "in-form" },
      h("div", { class: "in-campos" },
        h("label", { class: "in-campo in-campo-clave" }, h("span", {}, "Correo"), emailIn),
        h("label", { class: "in-campo in-campo-clave" }, h("span", {}, "Contraseña de aplicación"), claveIn)),
      h("div", { class: "in-acts" }, guardar, probar, h("span", { class: "spacer" }), quitar),
      res);
    return [cabHoja(f), h("div", { class: "in-hoja-cuerpo" }, estado, conectada ? bandejaPendientes(f) : null, pasosAlta(f), form)];
  }

  // Los correos que una sesión preparó: salen solo con tu «Enviar», viéndolos enteros.
  function bandejaPendientes(f) {
    const lista = S.pendientes || [];
    if (!lista.length) return h("p", { class: "in-sutil" }, "No hay correos esperando tu confirmación.");
    const res = h("p", { class: "in-res", role: "status", "aria-live": "polite", tabindex: "-1" }, "");
    const filas = lista.map((c) => {
      const enviar = h("button", { class: "btn pri", type: "button" }, "Enviar");
      const descartar = h("button", { class: "in-quitar", type: "button" }, "Descartar");
      const accion = async (ruta, texto, ok) => {
        enviar.disabled = descartar.disabled = true;
        res.className = "in-res"; res.textContent = texto;
        try { await api(`/api/correo/pendientes/${encodeURIComponent(c.id)}/${ruta}`, { metodo: "POST", cuerpo: { huella: c.huella } }); aviso(f.id, ok, "ok"); }
        catch (e) { aviso(f.id, `No se ${ruta === "enviar" ? /*tr*/"envió" : /*tr*/"descartó"}: ${(e && e.message) || "error"}`, "mal"); }
        await cargar(true);
      };
      enviar.addEventListener("click", () => accion("enviar", "Enviando…", `Enviado a ${c.para.join(", ")} ✓`));
      descartar.addEventListener("click", () => accion("descartar", "Descartando…", "Descartado: no se envió."));
      return h("article", { class: "in-correo" },
        h("p", { class: "in-lab" }, "Para: ", c.para.join(", "), c.cc && c.cc.length ? ` · Cc: ${c.cc.join(", ")}` : ""),
        h("p", {}, h("b", {}, c.asunto)),
        h("pre", { class: "in-correo-texto" }, c.texto),
        h("div", { class: "in-acts" }, enviar, descartar));
    });
    return h("section", { class: "in-pendientes" },
      h("h3", { class: "in-lab" }, `Esperan tu confirmación (${lista.length})`), ...filas, res);
  }

  function hojaImagen(f) {
    const off = apagada(f);
    const otraActiva = imagenes().some((x) => x.id !== f.id && x.activo);
    const local = esLocal(f);
    const conTope = (!esIA(f) && !local) || esVoz(f);
    // El sí explícito a enviar la voz y el contexto a la nube de este proveedor (regla 3): una casilla
    // propia que se guarda con la clave. Si quien instala ya lo había dado (`previo`), sale marcada: se puede quitar.
    const cons = f.consentimiento || null;
    const b = S.borradores[f.id] || (S.borradores[f.id] = {
      clave: "", url: f.urlBase || "", modelo: f.modelo, tope: conTope ? String(f.topeEur) : "",
      activo: f.estado !== "sin-clave" ? f.activo : !otraActiva, // la primera clave, sin otra en uso, ya se usa
      consentir: null, // null: la persona no ha tocado la casilla y manda lo guardado
    });
    const clave = h("input", {
      class: "in-clave", type: "password", autocomplete: "off", spellcheck: "false", autocapitalize: "none",
      placeholder: f.clave ? `Guardada ${f.clave} · pega otra para cambiarla` : local ? "Solo si tu servidor la pide" : "Pega aquí la clave de la API",
      "aria-label": `Clave de ${f.nombre}`,
    });
    clave.value = b.clave;
    clave.addEventListener("input", () => { b.clave = clave.value; });
    const modelo = h("select", { class: "in-modelo", "aria-label": `Modelo de ${f.nombre}` },
      ...(f.modelos || []).map((m) => h("option", { value: m.id, selected: m.id === b.modelo }, m.nombre)));
    modelo.addEventListener("change", () => { b.modelo = modelo.value; comparar.elegir({ proveedor: f.id, modelo: modelo.value }); });
    const urlIn = h("input", { class: "in-clave", type: "url", autocomplete: "off", spellcheck: "false", autocapitalize: "none", "aria-label": "Dirección del servidor de imágenes" });
    urlIn.value = b.url || "";
    urlIn.addEventListener("input", () => { b.url = urlIn.value; });
    const modeloLibre = h("input", { class: "in-clave", type: "text", autocomplete: "off", spellcheck: "false", placeholder: "Vacío: el que tenga cargado", "aria-label": "Modelo de tu servidor" });
    modeloLibre.value = b.modelo || "";
    modeloLibre.addEventListener("input", () => { b.modelo = modeloLibre.value; });
    // Calidad y precio de los modelos (pareto.js). El nodo se conserva: repintar la hoja no lo pliega.
    const comparar = !window.SBPareto || (esIA(f)) ? { elegir() {} } : (S.comparar[f.id] || (S.comparar[f.id] = window.SBPareto.plegado({
      grafico: "imagen", proveedor: f.id, elegido: local ? null : { proveedor: f.id, modelo: b.modelo },
      alElegir: local ? null : (_id, o) => { S.borradores[f.id].modelo = o.modelo; const sel = hoja.querySelector("select.in-modelo"); if (sel) sel.value = o.modelo; S.comparar[f.id].elegir(o); },
    })));
    const topeIn = h("input", { class: "in-tope", type: "number", min: "1", max: "1000", step: "1", inputmode: "decimal", "aria-label": `Tope mensual de ${f.nombre} en euros` });
    topeIn.value = b.tope;
    topeIn.addEventListener("input", () => { b.tope = topeIn.value; });
    const usar = h("input", { type: "checkbox", checked: b.activo });
    usar.addEventListener("change", () => { b.activo = usar.checked; });
    const si = () => (b.consentir === null ? !!(cons && cons.dado) : b.consentir);
    const doy = h("input", { type: "checkbox", checked: si(), "aria-label": `Doy mi sí a enviar mi voz y el contexto a ${f.nombre}` });
    doy.addEventListener("change", () => { b.consentir = doy.checked === !!(cons && cons.dado) ? null : doy.checked; });
    const listo = local ? !off : !!f.clave; // ya dado de alta: se puede probar y desconectar
    const guardar = h("button", { class: "btn pri in-guardar", type: "button" }, off ? "Guardar y conectar" : "Guardar");
    const probar = h("button", { class: "btn", type: "button", disabled: !listo }, "Probar");
    const quitar = h("button", { class: "in-quitar", type: "button", disabled: !listo }, "Desconectar");
    const a = S.avisos[f.id] || (f.error ? { texto: `No conecta: ${f.error}`, tono: "mal" } : null);
    const res = h("p", { class: `in-res${a && a.tono ? ` ${a.tono}` : ""}`, role: "status", "aria-live": "polite", tabindex: "-1" }, a ? a.texto : "");
    const form = h("section", { class: "in-form" },
      h("div", { class: "in-campos" },
        ...(local ? [h("label", { class: "in-campo in-campo-clave" }, h("span", {}, "Dirección del servidor"), urlIn)] : []),
        h("label", { class: "in-campo in-campo-clave" }, h("span", {}, local ? "Clave (opcional)" : "Clave"), clave),
        ...(local ? [h("label", { class: "in-campo in-campo-clave" }, h("span", {}, "Modelo (opcional)"), modeloLibre)] : []),
        ...((esIA(f) && !(f.modelos || []).length) || local ? [] : [h("label", { class: "in-campo" }, h("span", {}, "Modelo"), modelo)]),
        ...(conTope ? [h("label", { class: "in-campo in-campo-tope" }, h("span", {}, "Tope al mes (€)"), topeIn)] : []),
        ...(esIA(f) ? [] : [h("label", { class: "in-usar" }, usar, h("span", {}, "Usar para imágenes"))])),
      ...(cons ? [h("label", { class: "in-consiente" }, doy,
        h("span", {}, h("b", {}, `Sí, envío mi voz y el contexto de la llamada a ${f.nombre}. `), cons.texto,
          h("em", {}, ` Dónde se procesa: ${cons.region}`)))] : []),
      h("div", { class: "in-acts" }, guardar, probar, h("span", { class: "spacer" }), quitar),
      res);

    const botones = [guardar, probar, quitar];
    async function enviar(texto, fn) {
      for (const x of botones) x.disabled = true;
      res.className = "in-res"; res.textContent = texto;
      try { await fn(); } catch (e) { aviso(f.id, (e && e.message) || "No se pudo.", "mal"); }
      await cargar(true);
    }

    async function probarAhora() {
      const r = await api(`/api/integraciones/${encodeURIComponent(f.id)}/probar`, { metodo: "POST" });
      if (!r.ok) { aviso(f.id, `No conecta: ${r.detalle}`, "mal"); return; }
      if (local) { aviso(f.id, `${r.detalle} ✓ Una imagen puede tardar varios minutos.`, "ok"); return; }
      if (esIA(f)) { aviso(f.id, `Conectado ✓ · ${String(r.detalle).replace(/^(?:Conectado|Connected)\s*·?\s*/, "") || "la clave funciona"}`, "ok"); return; }
      const c = r.credito;
      if (c && c.limiteUsd === null) aviso(f.id, "Conectado ✓ · la clave no tiene límite de crédito: pónselo de 30 $ (paso 2), que es el tope real si se filtra.", "alto");
      else if (c && typeof c.restanteUsd === "number") aviso(f.id, `Conectado ✓ · le quedan ${usd(c.restanteUsd)}${typeof c.limiteUsd === "number" ? ` de ${usd(c.limiteUsd)}` : ""} de crédito en la clave`, "ok");
      else aviso(f.id, "Conectado ✓ · la clave funciona", "ok");
    }

    guardar.addEventListener("click", () => {
      const datos = {};
      if (b.clave.trim()) datos.clave = b.clave.trim();
      if (local ? b.modelo !== f.modelo : b.modelo && b.modelo !== f.modelo) datos.modelo = b.modelo;
      if (local && (off || b.url.trim() !== f.urlBase)) datos.urlBase = b.url.trim();
      const t = Number(String(b.tope).replace(",", "."));
      if (b.tope !== "" && t !== Number(f.topeEur)) {
        if (!(t > 0 && t <= 1000)) { aviso(f.id, "El tope debe estar entre 1 y 1000 €.", "mal"); pintarHoja(); return; }
        datos.topeEur = t;
      }
      // Con la primera clave se manda siempre si se usa: si no, el servidor la activaría sola.
      if (!esIA(f) && (b.activo !== f.activo || (datos.clave && !f.clave) || (local && off))) datos.activo = b.activo;
      // Solo si tocó la casilla: una hoja abierta antes en otra pestaña no puede devolver un sí ya retirado.
      if (cons && b.consentir !== null) datos.consentimiento = b.consentir;
      if (cons && !si() && (datos.clave || !f.clave)) {
        aviso(f.id, "Marca tu sí a enviar tu voz y el contexto: sin él no hay llamadas.", "mal"); pintarHoja(); return;
      }
      if (!local && !f.clave && !datos.clave) { aviso(f.id, "Pega la clave para conectar.", "mal"); pintarHoja(); return; }
      if (!Object.keys(datos).length) { aviso(f.id, "No hay nada que guardar."); pintarHoja(); return; }
      pulso(guardar, hoja); // en la hoja, que no se repinta: la onda sobrevive a la respuesta
      enviar(datos.clave ? "Guardando y probando…" : "Guardando…", async () => {
        await api(`/api/integraciones/${encodeURIComponent(f.id)}`, { metodo: "POST", cuerpo: datos });
        delete S.borradores[f.id]; // lo guardado manda: el campo de la clave se vacía
        aviso(f.id, "Guardado.", "ok");
        if (datos.clave || datos.urlBase) await probarAhora(); // tras una clave o dirección nueva, se prueba sola
      });
    });
    probar.addEventListener("click", () => enviar("Probando…", probarAhora));
    // Desconectar pide un segundo toque (4 s) en vez de un diálogo del sistema.
    let armado = 0;
    quitar.addEventListener("click", () => {
      if (!armado) {
        quitar.textContent = "¿Seguro? Toca otra vez para borrar la clave";
        quitar.classList.add("armado");
        armado = setTimeout(() => { armado = 0; quitar.textContent = "Desconectar"; quitar.classList.remove("armado"); }, 4000);
        return;
      }
      clearTimeout(armado); armado = 0;
      enviar("Desconectando…", async () => {
        await api(`/api/integraciones/${encodeURIComponent(f.id)}`, { metodo: "DELETE" });
        delete S.borradores[f.id];
        aviso(f.id, local ? "Desconectado." : "Desconectado: la clave se borró de este PC.");
      });
    });

    const textoIA = !esIA(f) ? null : h("p", { class: "in-texto" },
      f.id === "gemini"
        ? "La voz de la llamada: Gemini Live responde y decide en directo. El gasto se estima con los tokens de cada llamada; el tope se pone aquí y el gasto real se ve en Google AI Studio."
        : f.id === "qwen"
          ? "La voz de la llamada con Qwen Omni (Alibaba Cloud): responde y decide en directo, como Gemini. El gasto se estima con los tokens de cada llamada; el tope se pone aquí y el gasto real se ve en Alibaba Cloud Model Studio."
        : f.id === "opencode-go"
          ? "Go es una suscripción: cada modelo tiene su propio límite en dólares dentro de una bolsa común (5 horas, semana y mes). Qué modelos usar y en qué orden se elige en Ajustes › Desarrollo con OpenCode."
          : "Zen cobra por uso con créditos (y tiene modelos gratis que no piden clave). Qué modelos usar y en qué orden se elige en Ajustes › Desarrollo con OpenCode.",
      f.detalle ? h("b", {}, ` Última prueba: ${f.detalle}`) : null);
    // Gemini Live: gasto estimado del mes con una barra y el enlace a la facturación real.
    const gastoVoz = esVoz(f) ? h("section", { class: "in-gasto" },
      h("span", { class: "in-lab" }, `Gastado este mes${f.llamadasMes ? ` · ${f.llamadasMes} ${f.llamadasMes === 1 ? "llamada" : "llamadas"}` : ""}`),
      h("span", { class: "in-grande" }, h("b", {}, eur(f.gastoMesEur)), h("small", {}, ` de ${eurCorto(f.topeEur)}`)),
      barra(fracGasto(f), `Gasto estimado: ${eur(f.gastoMesEur)} de ${eurCorto(f.topeEur)}`),
      h("p", { class: "in-sutil" }, f.id === "openrouter-voz" ? "El coste que informa OpenRouter en cada llamada; la factura está en tu cuenta." : `Estimado con los tokens de cada llamada; el gasto real está en ${f.id === "qwen" ? "Alibaba Cloud Model Studio" : "Google AI Studio"}.`),
      f.gastoUrl && /^https:\/\//.test(f.gastoUrl)
        ? h("p", { class: "in-sutil" }, h("a", { href: f.gastoUrl, target: "_blank", rel: "noopener noreferrer" }, `Ver la facturación en ${f.id === "openrouter-voz" ? "OpenRouter" : f.id === "qwen" ? "Alibaba Cloud Model Studio" : "Google AI Studio"} ↗`))
        : null) : null;
    const textoLocal = local ? h("p", { class: "in-texto" }, "Las imágenes las genera un servidor tuyo (recomendado: sd-server, de stable-diffusion.cpp), en este equipo o en otro de tu red. No cuesta dinero y puede tardar varios minutos por imagen.") : null;
    const gasto = gastoVoz || (local ? textoLocal : off || esIA(f) ? textoIA : h("section", { class: "in-gasto" },
      h("span", { class: "in-lab" }, `Este mes${f.llamadasMes ? ` · ${f.llamadasMes} ${f.llamadasMes === 1 ? "llamada" : "llamadas"}` : ""}`),
      h("span", { class: "in-grande" }, h("b", {}, eur(f.gastoMesEur)), h("small", {}, ` de ${eurCorto(f.topeEur)}`)),
      barra(fracGasto(f), `Gasto del mes: ${eur(f.gastoMesEur)} de ${eurCorto(f.topeEur)}`)));
    return [cabHoja(f), h("div", { class: "in-hoja-cuerpo" }, gasto, pasosAlta(f), form, comparar.nodeType ? comparar : null)];
  }

  function pintarHoja() {
    const f = S.abierta && fila(S.abierta);
    if (!f) { if (S.abierta) cerrar(false); return; }
    const scroll = hoja.querySelector(".in-hoja-cuerpo");
    const y = scroll ? scroll.scrollTop : 0;
    const ondas = [...hoja.children].filter((c) => c.classList.contains("in-ondas")); // un pulso en curso sigue
    // Un botón desactivado suelta el foco al body: con el resto inerte, también cuenta como «dentro».
    const ae0 = document.activeElement;
    const conFoco = !ae0 || ae0 === document.body || hoja.contains(ae0);
    poner(hoja, ...(esServidor(f) ? hojaServidor(f) : f.soloLectura ? hojaClaude(f) : esCuenta(f) ? hojaGmail(f) : hojaImagen(f)), ...ondas);
    const nuevo = hoja.querySelector(".in-hoja-cuerpo");
    if (nuevo) nuevo.scrollTop = y;
    // El botón que tenía el foco ya no existe: el foco vuelve al resultado (si hay) o a la hoja.
    if (conFoco && !hoja.contains(document.activeElement)) {
      const res = hoja.querySelector(".in-res");
      (res && res.textContent ? res : hoja).focus({ preventScroll: true });
    }
  }

  // --- datos ----------------------------------------------------------------------------------------

  // Una carga pedida mientras otra está en curso no se pierde: se repite al acabar (así, tras
  // guardar, la hoja nunca se queda en «Guardando…» con los botones apagados por datos viejos).
  async function cargar(tras) {
    S.pendienteTras = S.pendienteTras || !!tras;
    if (S.cargando) { S.pendiente = true; return S.cargando; }
    S.cargando = (async () => {
      do {
        S.pendiente = false;
        const t = S.pendienteTras;
        S.pendienteTras = false;
        await cargarUna(t);
      } while (S.pendiente);
    })();
    try { await S.cargando; } finally { S.cargando = null; }
  }

  async function cargarUna(tras) {
    try {
      S.datos = await api("/api/integraciones");
      const gm = S.datos.proveedores.find((x) => x.id === "gmail");
      try { S.pendientes = gm && gm.estado !== "sin-clave" ? (await api("/api/correo/pendientes")).pendientes || [] : []; } catch (_) { /* sin lista: se queda la anterior */ }
      S.error = "";
      S.cuando = Date.now();
    } catch (e) {
      if (e.status !== 0 && !S.datos) S.error = "No se pudieron cargar las integraciones.";
    }
    pintar();
    abrirApuntada();
    if (!S.abierta) return;
    // Con un campo de la hoja a medio escribir no se repinta (perdería el foco), salvo tras una acción.
    const ae = document.activeElement;
    if (!tras && hoja.contains(ae) && ae.tagName !== "BUTTON" && ae !== hoja && !ae.classList.contains("in-res")) return;
    pintarHoja();
  }

  // «Empieza por aquí» abre una ficha desde fuera (`primer-herramientas.js`): con los datos ya cargados.
  // «Empieza por aquí» deja apuntado adónde ir (`primer.js`): una ficha, o «comparar» (calidad y precio).
  function abrirApuntada() {
    const id = window.SB_ABRIR_INTEGRACION;
    if (!id || !S.datos) return;
    window.SB_ABRIR_INTEGRACION = null;
    if (id !== "comparar") { abrir(id); return; }
    setTimeout(() => { const c = nodo.querySelector(".in-comparar"); if (c) c.scrollIntoView({ block: "start" }); }, 100);
  }

  document.head.append(h("script", { src: "/ext/integraciones/redes.js" }));

  BandejaExt.vista("integraciones", {
    montar(donde) {
      if (!donde) return;
      donde.replaceWith(nodo);
      if (!S.datos) S.entra = true;
      pintar();
      abrirApuntada();
      if (dentro() && Date.now() - S.cuando > 30000) cargar();
    },
  });
})();
