"use strict";
// Ajustes › «Por proyecto»: identidad visual y permisos de git de cada proyecto. Lo heredado es un trazo de puntos, lo
// propio un trazo clavado. Va como bloque de «Ajustes», debajo del de modelos. Todo texto con textContent (CSP).
// «Identidad visual»: el texto que describe el estilo del proyecto y sus imágenes de referencia (adjuntos).
// Una extensión añade sus bloques con `SBPP.bloque({id, orden, guarda?, pintar(ctx)})` (`orden`: la identidad va en 20 y
// GitHub en 40) y cambia los textos de `SBPP.textos`.
(function () {
  const { api, h, poner } = BandejaExt;
  const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro(); // tras el login (la web del paquete)
  const SIN = null; // «igual que el global»
  const LIMITE_GUARDAR_MS = 15000; // sin respuesta en este tiempo, se dice y se ofrece reintentar
  const S = {
    lista: null, id: null, det: null, error: "", cargando: false, entra: false,
    bor: {}, // borradores por bloque: {ide:{}, git:{}, y los de las extensiones}
    subiendo: 0, nombres: {}, // imágenes de identidad que suben ahora y nombre de las recién subidas
    guardando: null, avisos: {}, clava: null,
    quitando: false, quitados: [], hecho: null, avisoQuitados: "", // la confirmación, los quitados y el último
    pet: 0, petLista: 0, // número de la última petición: una respuesta que llega tarde se descarta
  };
  const quieto = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const CLAVE = "sb-aj-proyecto";
  const bloques = new Map(); // id -> {id, orden, guarda, pintar}
  const enOrden = () => [...bloques.values()].sort((a, b) => a.orden - b.orden);
  const conGuardar = () => enOrden().filter((b) => b.guarda !== false).map((b) => b.id);
  // Lo que una instalación puede decir a su manera (ella sabe quién lee la identidad y qué protege su repo).
  const textos = {
    identidadNota: "El estilo de este proyecto. Claude no la lee por su cuenta: pídele que la mire antes de diseñar.",
    identidadHueco: "Cómo se ve y se siente este proyecto: colores, tipografías, formas, tono, referencias y qué no se hace.",
    identidadGuardada: "Guardado.",
    fusion: "Fusionar pull requests",
    limites: "Ni push forzado ni borrar ramas remotas: eso no se configura. Con «Abrir PRs», Claude no sube código directo a la rama principal; sin él, sí.",
    motores: "Con Codex no se sube ni se fusiona nada: corre sin red. Con OpenCode solo se compara el texto de la orden: un script, un alias o la configuración de OpenCode del propio proyecto pueden saltarse estos permisos. Con OpenCode V2 no está comprobado que se apliquen.",
  };

  const nodo = h("section", { class: "pp", "aria-label": "Ajustes por proyecto", "data-sin-repintar": "" });
  const cab = h("header", { class: "pp-cab" }, h("h2", {}, "Por proyecto"),
    h("p", { class: "pp-sub" }, "Lo que no cambies aquí sigue igual que el global."));
  const tabs = h("div", { class: "pp-tabs", role: "tablist", "aria-label": "Proyecto" });
  const cuerpo = h("div", { class: "pp-cuerpo" });
  nodo.append(cab, tabs, cuerpo);

  const bor = (b) => (S.bor[b] = S.bor[b] || {});
  const sucio = (b) => Object.keys(S.bor[b] || {}).length > 0;
  const algunoSucio = () => conGuardar().some(sucio) || S.subiendo > 0; // subir una imagen también es trabajo sin guardar

  // --- piezas comunes --------------------------------------------------------------------------------

  function escala(etiqueta, opciones, actual, alElegir, deshabilitado) {
    const grupo = h("div", { class: "aj-escala pp-escala", role: "radiogroup", "aria-label": etiqueta },
      ...opciones.map((o) => h("button", {
        class: `aj-op${o.id === actual ? " on" : ""}${o.heredar ? " pp-igual" : ""}`, type: "button", role: "radio",
        "aria-checked": o.id === actual ? "true" : "false", tabindex: o.id === actual ? "0" : "-1",
        "data-op": String(o.id), disabled: deshabilitado ? "" : null, title: o.title || null,
        onclick: () => alElegir(o.id),
      }, o.texto)));
    grupo.addEventListener("keydown", (ev) => {
      const k = ev.key;
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(k) || deshabilitado) return;
      const ids = opciones.map((o) => o.id), i = ids.indexOf(actual);
      ev.preventDefault();
      alElegir(ids[(i + (k === "ArrowLeft" || k === "ArrowUp" ? ids.length - 1 : 1)) % ids.length], true);
    });
    return grupo;
  }

  function bloque(id, titulo, nota, contenido, { guardar, nombreBoton = "Guardar", sinGuardar = false } = {}) {
    const aviso = S.avisos[id];
    if (aviso && aviso.reintentar) nombreBoton = "Reintentar";
    const n = sucio(id);
    const ocupado = S.guardando === id;
    const btn = sinGuardar ? null : h("button", {
      class: "btn pri aj-guardar pp-guardar", type: "button", disabled: !n || S.guardando || (id === "ide" && S.subiendo > 0) ? "" : null,
      onclick: guardar,
    }, ocupado ? "Guardando…" : nombreBoton);
    const acts = h("div", { class: `pp-acts${n ? " sucio" : ""}`, "data-acts": id },
      h("p", { class: `aj-aviso${aviso ? ` ${aviso.tono}` : ""}`, role: "status", "aria-live": "polite" },
        aviso ? aviso.texto : (sinGuardar ? "" : n ? "Sin guardar." : "Todo guardado.")),
      btn);
    const ix = conGuardar().indexOf(id);
    return h("section", {
      class: `pp-bloque${S.entra && !quieto() && ix >= 0 && ix < 3 ? " entra" : ""}`, "data-bloque": id,
      style: S.entra && !quieto() ? `animation-delay:${Math.max(ix, 0) * 50}ms` : null,
    },
      h("header", { class: "pp-bcab" }, h("h3", {}, titulo), nota ? h("p", { class: "pp-nota" }, nota) : null),
      contenido, acts);
  }

  function pulso(id) {
    const acts = cuerpo.querySelector(`[data-acts="${id}"]`);
    const btn = acts && acts.querySelector(".pp-guardar");
    if (!acts) return;
    if (quieto() || !btn) { acts.classList.add("marcado"); setTimeout(() => acts.classList.remove("marcado"), 300); return; }
    const r = btn.getBoundingClientRect(), base = acts.getBoundingClientRect();
    const onda = h("span", { class: "aj-onda", style: `left:${r.left - base.left + r.width / 2}px;top:${r.bottom - base.top}px` });
    const capa = h("span", { class: "aj-ondas", "aria-hidden": "true" }, onda);
    acts.append(capa);
    onda.addEventListener("animationend", () => capa.remove());
  }

  // Al guardar, los controles se apagan y el bloque se repinta: el foco vuelve a él (guardar con Intro no lo pierde).
  function enfocarBloque(id) {
    const acts = cuerpo.querySelector(`[data-acts="${id}"]`);
    if (!acts) return;
    const btn = acts.querySelector(".pp-guardar");
    const x = btn && !btn.disabled ? btn : acts.querySelector(".aj-aviso");
    if (x !== btn) x.tabIndex = -1;
    x.focus({ preventScroll: true });
  }

  async function guardarBloque(id, ruta, cuerpoReq, textoOk) {
    if (S.guardando || !S.det || S.det.id !== S.id) return; // nunca se escribe lo visto en otro proyecto
    const acts = cuerpo.querySelector(`[data-acts="${id}"]`);
    const conFoco = !!acts && acts.closest("[data-bloque]").contains(document.activeElement);
    // Tras una sin respuesta no se sabe si aquel guardado entró: si ahora hay conflicto, puede ser el propio.
    const dudoso = !!(S.avisos[id] && S.avisos[id].reintentar);
    S.guardando = id; S.avisos[id] = null; pintarTabs(); pintarCuerpo();
    S.pet++; // una lectura pedida antes de guardar ya es vieja
    let guardado = false;
    try {
      const det = await api(`/api/proyectos/${encodeURIComponent(S.id)}${ruta}`, { metodo: "PUT", cuerpo: cuerpoReq, limiteMs: LIMITE_GUARDAR_MS });
      S.pet++;
      S.det = det;
      S.bor[id] = {};
      S.avisos[id] = { texto: textoOk, tono: "ok" };
      refrescarLista();
      guardado = true;
    } catch (e) {
      if (e.status === 409) {
        S.avisos[id] = { texto: dudoso ? "Ya había un cambio guardado, puede que el tuyo. Lo recargo; revisa lo que ves." : "Otro cambio se guardó antes. Lo tuyo sigue aquí; revísalo y guarda otra vez.", tono: "mal" };
        // El borrador se queda: el siguiente «Guardar» parte de lo recién leído y solo manda lo suyo
        await cargarDetalle();
      } else if (e.limitado) {
        S.avisos[id] = { texto: "El PC no contesta: no sé si se guardó.", tono: "mal", reintentar: true };
      } else {
        const d = e.body && e.body.detalle;
        S.avisos[id] = { texto: e.status === 0 ? "Sin conexión con el PC: no se guardó." : (d || e.message || "No se pudo guardar."), tono: "mal" };
      }
    }
    S.guardando = null; pintarTabs(); pintarCuerpo();
    if (guardado) pulso(id);
    // Solo si sigue en el aire: si entretanto se fue a otra cosa, se queda donde esté.
    if (conFoco && (!document.activeElement || document.activeElement === document.body)) enfocarBloque(id);
  }

  // Mientras guarda no se puede pulsar nada: lo que se tocara se perdería sin decirlo.
  function bloquear(raiz) {
    if (S.guardando) raiz.querySelectorAll("button, input, textarea, select").forEach((x) => { x.disabled = true; });
  }

  // --- 1b. identidad visual --------------------------------------------------------------------------

  const urlImagen = (id) => `/api/adjuntos/${encodeURIComponent(id)}`;
  const TIPOS_IMG = /^image\/(png|jpeg|gif|webp)$/;

  const MOTIVOS_MARCA = {
    sin_cupo: "Claude no tiene cupo ahora.", sin_sesion: "Claude Code no tiene la sesión iniciada en tu ordenador.",
    no_responde: "Claude no ha contestado.", no_valido: "Lo que ha contestado Claude no me vale.",
  };

  function bloqueIdentidad() {
    const d = S.det, ide = d.identidad, b = bor("ide");
    const texto = b.texto !== undefined ? b.texto : ide.texto;
    const imgs = imagenesActuales();
    const nombreDe = (id) => (ide.imagenes.find((i) => i.id === id) || {}).nombre || S.nombres[id] || /*tr*/"imagen";
    const falta = (id) => !!(ide.imagenes.find((i) => i.id === id) || {}).falta;

    const area = h("textarea", {
      class: "pp-area", rows: "8", spellcheck: "true", maxlength: String(ide.maxTexto), "aria-label": "Descripción de la identidad visual",
      placeholder: textos.identidadHueco,
    });
    area.value = texto;
    const cuenta = h("span", { class: "pp-cuenta" }, `${texto.length} / ${ide.maxTexto}`);
    area.addEventListener("input", () => {
      if (area.value === ide.texto) delete b.texto; else b.texto = area.value;
      quitarAviso(); cuenta.textContent = `${area.value.length} / ${ide.maxTexto}`; actualizarBotones();
      if (traer) traer.hidden = area.value === ide.delRepo;
    });

    const entrada = h("input", { type: "file", multiple: "", accept: "image/png,image/jpeg,image/gif,image/webp", hidden: "", "aria-hidden": "true", tabindex: "-1" });
    entrada.addEventListener("change", () => { subirImagenes([...entrada.files]); entrada.value = ""; });

    const tarjeta = (im) => {
      const pie = h("input", { class: "pp-input pp-pie", type: "text", maxlength: String(ide.maxPie), "aria-label": `Pie de ${nombreDe(im.id)}`, placeholder: "Qué enseña (opcional)", value: im.pie });
      pie.addEventListener("input", () => {
        const copia = imagenesActuales().map((x) => ({ ...x }));
        const f = copia.find((x) => x.id === im.id); if (f) f.pie = pie.value;
        fijarImagenes(copia, false);
        actualizarBotones();
      });
      return h("figure", { class: `pp-ide-img${falta(im.id) ? " falta" : ""}`, role: "listitem", "data-img": im.id },
        falta(im.id)
          ? h("div", { class: "pp-ide-hueco" }, "Esta imagen ya no está en el PC")
          : h("a", { href: urlImagen(im.id), target: "_blank", rel: "noopener noreferrer", title: "Abrir en grande" },
            h("img", { src: urlImagen(im.id), alt: im.pie || nombreDe(im.id), loading: "lazy", decoding: "async" })),
        pie,
        h("button", { class: "btn sm pp-ide-quitar", type: "button", "aria-label": `Quitar ${nombreDe(im.id)}`, onclick: () => fijarImagenes(imagenesActuales().filter((x) => x.id !== im.id)) }, "Quitar"));
    };

    const lleno = imgs.length >= ide.maxImagenes;
    // Siempre en el DOM y solo se esconde: repintar al salir del texto se comería el clic.
    const traer = ide.delRepo
      ? h("button", { class: "btn sm", type: "button", title: "Rellena el texto con el DESIGN.md del repositorio; no se guarda hasta que pulses Guardar", onclick: () => { b.texto = ide.delRepo; if (b.texto === ide.texto) delete b.texto; S.avisos.ide = null; pintarCuerpo(); } }, "Traer el DESIGN.md del repo")
      : null;
    if (traer) traer.hidden = texto === ide.delRepo;
    const botones = h("div", { class: "pp-botones" },
      h("button", { class: "btn sm pp-subir", type: "button", disabled: lleno || S.subiendo ? "" : null, onclick: () => entrada.click() }, S.subiendo ? "Subiendo…" : "Añadir imágenes"),
      traer,
      entrada,
      h("span", { class: "pp-nota" }, `${imgs.length} de ${ide.maxImagenes} · png, jpeg, gif o webp · hasta 20 MB cada una${ide.delRepoRecortado ? " · el DESIGN.md del repo es más largo que el límite y se recorta" : ""}`));

    return bloque("ide", "Identidad visual", textos.identidadNota,
      h("div", { class: "pp-filas" },
        area, h("div", { class: "pp-ide-pie" }, cuenta),
        // El logo con el que nació el proyecto: como imagen, nunca como HTML.
        /^\/api\/bienvenida\/logo\//.test(ide.logo || "") ? h("img", { class: "pp-ide-logo", src: ide.logo, alt: "Logo del proyecto" }) : null,
        // La página web con la que nació, en el mismo visor aislado que al crearla.
        ide.web ? h("button", { class: "btn sm pp-web", type: "button", onclick: () => window.SBV.abrir({ clase: "html", src: ide.web, aislada: true, titulo: /*tr*/"Página web" }) }, "Ver página web") : null,
        // La marca que se ha dejado de pedir: se dice y se puede volver a pedir.
        ide.sinSalir ? h("div", { class: "pp-nota pp-sin-marca", role: "status" }, ide.sinSalir === /*id*/"logo" ? "El logo no ha salido." : ide.sinSalir === /*id*/"web" ? "La página web no ha salido." : ide.sinSalir === /*id*/"letra" ? "La letra no ha salido." : "Los colores no han salido.", " ",
          MOTIVOS_MARCA[ide.sinSalirMotivo] ? h("span", {}, MOTIVOS_MARCA[ide.sinSalirMotivo], " ") : null,
          ide.sinSalirMotivo === /*id*/"sin_sesion" ? window.SBPN.comoEntrar() : null,
          h("button", { class: "btn sm", type: "button", disabled: S.pidiendoMarca ? "" : null, onclick: pedirMarca }, S.pidiendoMarca ? "Pidiendo…" : "Reintentar")) : null,
        imgs.length ? h("div", { class: "pp-ide-grid", role: "list", "aria-label": "Imágenes de referencia" }, ...imgs.map(tarjeta)) : h("p", { class: "pp-nota" }, "Sin imágenes de referencia todavía."),
        botones),
      { guardar: () => guardarBloque("ide", "/identidad", { if_version: d.versiones.scope, cambios: { ...b } }, textos.identidadGuardada) });
  }

  // Un fallo al subir no se borra al seguir escribiendo: llega solo y quizá ni se ha visto
  function quitarAviso() {
    if (!(S.avisos.ide && S.avisos.ide.subida)) S.avisos.ide = null;
  }

  // Una subida empieza y acaba sola: con el cursor en un campo la sección no se rehace, así que lo suyo (el
  // botón de subir, «Guardar» y el aviso) se pone al día en su sitio.
  function pintarSubida() {
    pintarDeFuera();
    const acts = cuerpo.querySelector('[data-acts="ide"]');
    if (!acts) return;
    const btn = acts.closest("[data-bloque]").querySelector(".pp-subir");
    btn.disabled = !!S.subiendo || imagenesActuales().length >= S.det.identidad.maxImagenes;
    btn.textContent = S.subiendo ? "Subiendo…" : "Añadir imágenes";
    const msg = acts.querySelector(".aj-aviso"), aviso = S.avisos.ide;
    msg.className = `aj-aviso${aviso ? ` ${aviso.tono}` : ""}`;
    if (aviso) msg.textContent = aviso.texto;
    actualizarBotones();
  }

  // La lista de imágenes del borrador, leída cada vez: lo que se escribió o quitó mientras sube otra no se pisa.
  function imagenesActuales() {
    const b = bor("ide"), guardadas = S.det.identidad.imagenes.map((i) => ({ id: i.id, pie: i.pie }));
    return b.imagenes !== undefined ? b.imagenes : guardadas;
  }

  function fijarImagenes(lista, repintar = true) {
    const b = bor("ide"), guardadas = S.det.identidad.imagenes.map((i) => ({ id: i.id, pie: i.pie }));
    if (JSON.stringify(lista) === JSON.stringify(guardadas)) delete b.imagenes; else b.imagenes = lista;
    quitarAviso();
    if (repintar) pintarCuerpo();
  }

  // Cada imagen entra al borrador en cuanto sube (una victoria pequeña tras otra); si mientras tanto se cambió de proyecto, se descarta.
  async function subirImagenes(ficheros) {
    const sid = S.id, max = S.det.identidad.maxImagenes;
    let rechazo = null; // se pinta al final
    S.avisos.ide = null; // el fallo de la tanda anterior ya no cuenta
    for (const f of ficheros) {
      if (S.id !== sid || !S.det) return;
      if (!TIPOS_IMG.test(f.type)) { rechazo = { texto: `${f.name || "Ese archivo"} no es una imagen (png, jpeg, gif o webp).`, tono: "mal" }; continue; }
      if (imagenesActuales().length >= max) { rechazo = { texto: `Como mucho ${max} imágenes.`, tono: "mal" }; break; }
      if (f.size > 20 * 1024 * 1024) { rechazo = { texto: /*tr*/`${f.name} supera 20 MB.`, tono: "mal" }; continue; }
      S.subiendo++; pintarSubida();
      try {
        const m = await api(`/api/adjuntos?nombre=${encodeURIComponent(f.name || "imagen.png")}`, { metodo: "POST", bruto: f });
        if (S.id === sid && S.det) { S.nombres[m.id] = m.nombre; fijarImagenes([...imagenesActuales(), { id: m.id, pie: "" }], false); }
      } catch (e) {
        rechazo = { texto: e.status === 413 ? `${f.name} es demasiado grande.` : e.status === 507 ? "No queda espacio para imágenes en el PC." : e.status === 0 ? "Sin conexión con el PC: no se subió." : "No se pudo subir la imagen.", tono: "mal" };
      }
      S.subiendo--;
      if (S.id === sid) pintarSubida();
    }
    if (rechazo && S.id === sid) { S.avisos.ide = { ...rechazo, subida: true }; pintarSubida(); }
  }

  // --- 3. GitHub (heredado del estándar de todos los proyectos) --------------------------------------

  const SINO = (std) => [{ id: "igual", texto: `Estándar · ${std ? "Sí" : "No"}`, heredar: true, title: "Igual que el estándar" }, { id: "yes", texto: "Sí" }, { id: "no", texto: "No" }];

  function bloqueGit() {
    const d = S.det, g = d.git, b = bor("git");
    // valor propio: true/false o null (hereda); lo que hay guardado y, encima, el borrador
    const propio = (c) => (b[c] !== undefined ? b[c] : (c in g.override ? g.override[c] : SIN));
    const efectivo = (c) => { const v = propio(c); return v === SIN ? g.estandar[c] : v; };
    const elegir = (c, v, enfocar) => {
      const nuevo = v === "igual" ? SIN : v === "yes";
      const guardadoV = c in g.override ? g.override[c] : SIN;
      if (nuevo === guardadoV) delete b[c]; else b[c] = nuevo;
      // fusionar necesita PR: si se quita PR, la fusión se apaga también
      if (c === "pr" && !efectivo("pr") && efectivo("merge")) { const gm = "merge" in g.override ? g.override.merge : SIN; if (gm === false) delete b.merge; else b.merge = false; }
      S.avisos.git = null; pintarCuerpo();
      if (enfocar) { const x = cuerpo.querySelector(`.pp-gfila[data-c="${c}"] .aj-op[data-op="${v}"]`); if (x) x.focus(); }
    };
    const fila = (c, nombre, ayuda) => {
      const v = propio(c);
      const bloqueada = c === "merge" && !efectivo("pr");
      return h("div", { class: `pp-gfila${v === SIN ? " hereda" : " propio"}${b[c] !== undefined ? " cambiado" : ""}`, "data-c": c },
        h("div", { class: "aj-nom" }, h("b", {}, nombre), b[c] !== undefined ? h("span", { class: "aj-sin" }, "sin guardar") : (v !== SIN ? h("span", { class: "pp-propio" }, /*tr*/"propio") : null), h("span", { class: "aj-ayuda" }, bloqueada ? "Sin PRs no hay fusión." : ayuda)),
        escala(nombre, SINO(g.estandar[c]), v === SIN ? "igual" : v ? "yes" : "no", (x, e) => elegir(c, x, e), !g.editable || bloqueada),
        h("span", { class: "pp-traza", "aria-hidden": "true" }));
    };
    const remoto = h("input", {
      class: "pp-input", type: "text", spellcheck: "false", autocomplete: "off", "aria-label": "Remoto de git",
      placeholder: g.estandar.remote, value: b.remote !== undefined ? (b.remote || "") : (g.override.remote || ""),
      disabled: !g.editable ? "" : null,
    });
    remoto.addEventListener("input", () => {
      const txt = remoto.value.trim();
      const guardadoV = g.override.remote || "";
      if (txt === guardadoV) delete b.remote; else b.remote = txt === "" ? SIN : txt;
      S.avisos.git = null; actualizarBotones(); marcarRemoto();
    });
    const repo = g.repoUrl
      ? h("a", { class: "pp-repo", href: g.repoUrl, target: "_blank", rel: "noopener noreferrer" }, g.repoUrl.replace("https://", ""))
      : h("span", { class: "pp-fijo" }, g.editable ? "Sin remoto de GitHub en este repo" : "Sin repositorio");
    const remotoPropio = () => (b.remote !== undefined ? b.remote : g.override.remote);
    const contar = () => ["push", "pr", "merge"].filter((c) => propio(c) != null).length + (remotoPropio() ? 1 : 0);
    const marca = h("span", { class: "pp-propio" }, /*tr*/"propio");
    marca.hidden = !remotoPropio();
    // Al escribir el remoto, el contador, la marca y las diferencias cambian en su sitio, sin repintar.
    function marcarRemoto() {
      marca.hidden = !remotoPropio();
      const nota = g.editable && cuerpo.querySelector('[data-bloque="git"] .pp-bcab .pp-nota');
      if (nota) nota.textContent = `${contar()} de 4 propios`;
      const dif = cuerpo.querySelector(".pp-dif");
      if (dif) dif.replaceWith(diferencias());
    }
    return bloque("git", "GitHub", g.editable ? `${contar()} de 4 propios` : "Este proyecto no tiene repositorio: usa el estándar.",
      h("div", { class: "pp-filas" },
        h("div", { class: "pp-fila" }, h("b", { class: "pp-et" }, "Repositorio"), repo),
        fila("push", "Subir ramas", "git push de ramas"),
        fila("pr", "Abrir PRs", "Abrir y comentar pull requests"),
        fila("merge", "Fusionar PRs", textos.fusion),
        h("div", { class: "pp-fila" }, h("b", { class: "pp-et" }, "Remoto"), remoto, marca, h("span", { class: "pp-nota" }, `Vacío = estándar (${g.estandar.remote})`)),
        h("p", { class: "pp-nota" }, textos.limites),
        h("p", { class: "pp-nota" }, textos.motores)),
      { guardar: () => guardarBloque("git", "/git", { if_version: g.version, cambios: { ...b } }, "Guardado · vale desde el siguiente run de este proyecto") });
  }

  // --- 9. quitar el proyecto ---------------------------------------------------------------------------

  // Lo que pasa al quitar o recuperar se dice en la sección, no en el proyecto: el suyo ya no está.
  async function cambiarProyecto(ruta, metodo, alFallar, hecho) {
    S.guardando = "quitar"; pintarTabs(); pintarCuerpo();
    let r = null, fallo = "";
    try {
      r = await api(ruta, { metodo, limiteMs: LIMITE_GUARDAR_MS });
    } catch (e) {
      const d = e.body && e.body.detalle;
      fallo = e.limitado ? "El PC no contesta: no sé si se hizo. Recarga para comprobarlo." : e.status === 0 ? "Sin conexión con el PC: no se hizo nada." : (d || "No se pudo. Vuelve a probar.");
    }
    S.guardando = null; S.quitando = false;
    if (!fallo) S.error = ""; // si no quedaba ninguno, sigue diciéndolo
    if (fallo) { alFallar(fallo); pintarTabs(); pintarCuerpo(); return; }
    S.pet++; S.id = hecho(r); S.det = null; S.bor = {}; S.avisos = {}; S.lista = null;
    if (window.SBN && window.SBN.proyectosCambiados) window.SBN.proyectosCambiados();
    await cargar();
    sostenerFoco();
  }

  // Tras quitar o recuperar, Ajustes entero se rehace al llegar la lista nueva y el foco cae a la página: durante un
  // momento vuelve al aviso, salvo que la persona ya lo haya puesto en otro sitio.
  function sostenerFoco() {
    const hasta = Date.now() + 2500;
    const paso = () => {
      const x = document.activeElement, st = cuerpo.querySelector(".pp-hecho") || tabs.querySelector(".pp-tab.on");
      if (x && x !== document.body && x !== st) return;
      if (st && x !== st) st.focus({ preventScroll: true });
      if (Date.now() < hasta) setTimeout(paso, 100);
    };
    paso();
  }

  function bloqueQuitar() {
    const d = S.det;
    const quitar = () => cambiarProyecto(`/api/proyectos/${encodeURIComponent(d.id)}`, "DELETE",
      (texto) => { S.avisos.quitar = { texto, tono: "mal" }; },
      (r) => { S.hecho = { id: r.id, name: r.name }; return null; });
    const preguntar = (si) => {
      S.quitando = si; S.avisos.quitar = null; pintarCuerpo();
      const b = cuerpo.querySelector(si ? ".pp-quitar-no" : ".pp-quitar"); if (b) b.focus();
    };
    const aviso = S.avisos.quitar;
    return h("section", { class: "pp-bloque", "data-bloque": "quitar" },
      h("header", { class: "pp-bcab" }, h("h3", {}, "Quitar proyecto"),
        h("p", { class: "pp-nota" }, "Deja de salir en Scroll Builder. Su carpeta, sus conversaciones y sus tareas no se borran.")),
      algunoSucio() && S.quitando ? h("p", { class: "pp-nota" }, "Lo que no has guardado aquí se pierde.") : null,
      S.quitando
        ? h("div", { class: "pp-confirma", role: "group", "aria-label": "Confirmar" },
          h("span", {}, `¿Quitar «${d.name}»?`),
          h("button", { class: "btn sm pp-quitar-si", type: "button", onclick: quitar }, S.guardando === "quitar" ? "Quitando…" : "Sí, quitar"),
          h("button", { class: "btn sm pp-quitar-no", type: "button", onclick: () => preguntar(false) }, "No"))
        : h("div", { class: "pp-confirma" }, h("button", { class: "btn sm pp-quitar", type: "button", onclick: () => preguntar(true) }, "Quitar proyecto")),
      h("p", { class: `aj-aviso${aviso ? ` ${aviso.tono}` : ""}`, role: "status", "aria-live": "polite" }, aviso ? aviso.texto : ""));
  }

  const recuperar = (id) => {
    if (algunoSucio() && !confirm("Hay cambios sin guardar en este proyecto. ¿Descartarlos?")) return;
    cambiarProyecto(`/api/proyectos/quitados/${encodeURIComponent(id)}`, "POST",
      (texto) => { S.avisoQuitados = texto; }, (r) => { S.hecho = null; return r.id; });
  };

  function hecho() {
    if (!S.hecho) return null;
    const { id, name } = S.hecho;
    return h("p", { class: "pp-hecho", role: "status", tabindex: "-1" }, h("span", {}, `«${name}» ya no sale en Scroll Builder.`),
      h("button", { class: "btn sm", type: "button", onclick: () => recuperar(id) }, "Deshacer"));
  }

  function quitados() {
    if (!S.quitados.length) return null;
    return h("section", { class: "pp-bloque pp-quitados", "aria-label": "Proyectos quitados" },
      h("header", { class: "pp-bcab" }, h("h3", {}, "Quitados")),
      ...S.quitados.map((p) => h("div", { class: "pp-quitado", "data-quitado": p.id }, h("span", {}, p.name),
        h("button", { class: "btn sm", type: "button", "aria-label": /*tr*/`Recuperar ${p.name}`, onclick: () => recuperar(p.id) }, "Recuperar"))),
      S.avisoQuitados ? h("p", { class: "aj-aviso mal", role: "status" }, S.avisoQuitados) : null);
  }

  // Los que solo están en el tablero: aún no se lanza nada en ellos hasta que se les pone carpeta.
  function sinCarpeta() {
    const ps = window.SBN && window.SBN.sinCarpeta ? window.SBN.sinCarpeta() : [];
    if (!ps.length) return null;
    return h("section", { class: "pp-bloque", "data-bloque": "sin-carpeta", "aria-label": "Proyectos sin carpeta" },
      h("header", { class: "pp-bcab" }, h("h3", {}, "Sin carpeta"), h("p", { class: "pp-nota" }, "Aún no se lanza nada en ellos.")),
      ...ps.map((p) => h("div", { class: "pp-quitado", "data-sin-carpeta": p.id }, h("span", {}, p.name),
        h("button", { class: "btn sm", type: "button", "aria-label": /*tr*/`Ponerle carpeta a ${p.name}`, onclick: () => window.SBN.ponerCarpeta(p.id, () => cargar().then(sostenerFoco)) }, "Ponerle carpeta"))));
  }

  // --- pintar ----------------------------------------------------------------------------------------

  function actualizarBotones() {
    for (const id of conGuardar()) {
      const acts = cuerpo.querySelector(`[data-acts="${id}"]`);
      if (!acts) continue;
      const btn = acts.querySelector(".pp-guardar"), msg = acts.querySelector(".aj-aviso");
      if (btn) btn.disabled = !sucio(id) || !!S.guardando || (id === "ide" && S.subiendo > 0);
      if (msg && !S.avisos[id]) msg.textContent = sucio(id) ? "Sin guardar." : "Todo guardado.";
    }
  }

  function pintarTabs() {
    if (!S.lista) { poner(tabs); return; }
    poner(tabs, ...S.lista.map((p) => h("button", {
      class: `pp-tab${p.id === S.id ? " on" : ""}`, type: "button", role: "tab", "aria-selected": p.id === S.id ? "true" : "false",
      tabindex: p.id === S.id ? "0" : "-1", "data-proyecto": p.id,
      style: `--c:${BandejaExt.colorCss ? BandejaExt.colorCss(p.color) : "var(--faint)"}`,
      onclick: () => elegirProyecto(p.id),
    }, h("span", { class: "pp-punto", "aria-hidden": "true" }), p.name,
    p.propios ? h("small", { title: "Ajustes que decide por su cuenta" }, /*tr*/`${p.propios} propios`) : null,
    p.tipo === "project" ? h("small", {}, /*tr*/"proyecto") : null)));
    bloquear(tabs);
  }

  // La herencia a la vista: en qué se distingue este proyecto del global.
  function diferencias() {
    const d = S.det;
    if (!d) return null;
    const ps = [];
    const NOM = { push: "Subir ramas", pr: "Abrir PRs", merge: "Fusionar PRs", remote: "Remoto" };
    for (const c of ["push", "pr", "merge", "remote"]) {
      const v = S.bor.git && S.bor.git[c] !== undefined ? S.bor.git[c] : (c in d.git.override ? d.git.override[c] : null);
      if (v !== null && v !== "") ps.push([NOM[c], c === "remote" ? v : v ? "Sí" : "No"]);
    }
    if (!ps.length) return h("p", { class: "pp-dif" }, h("b", {}, "Igual que el global"), " en GitHub.");
    return h("p", { class: "pp-dif" }, h("b", {}, "Distinto del global: "),
      ...ps.flatMap(([a, b], i) => [i ? h("span", { class: "pp-sep" }, " · ") : null, h("span", { class: "pp-par" }, `${a} → `, h("b", {}, b))]));
  }

  function pintarCuerpo() {
    if (!S.lista || !S.det) {
      poner(cuerpo, S.error
        ? h("div", { class: "aj-error" }, h("p", {}, S.error), h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; pintarCuerpo(); cargar(); } }, "Reintentar"))
        : h("div", { class: "loading local" }, "Cargando los proyectos…"),
      S.error ? hecho() : null, S.error ? sinCarpeta() : null, S.error ? quitados() : null);
      bloquear(cuerpo);
      return;
    }
    const entra = S.entra;
    poner(cuerpo, hecho(), diferencias(), ...enOrden().map((b) => {
      try { return b.pintar(ctx); } catch (e) { console.error("bandeja: bloque de ajustes del proyecto", b.id, e); return null; }
    }), sinCarpeta(), quitados());
    if (entra) S.entra = false;
    bloquear(cuerpo);
  }

  // Lo que llega solo (datos nuevos, un bloque de una extensión) no rehace la sección con el cursor en un campo
  // (se perdería el foco): espera a que se salga. Lo que hace la persona se pinta al momento.
  function pintarDeFuera() {
    if (window.SBN && window.SBN.aplazar && window.SBN.aplazar(nodo, pintarDeFuera)) return;
    pintarCuerpo();
  }

  // --- los bloques -----------------------------------------------------------------------------------

  // Lo que recibe un bloque de extensión: el detalle del proyecto y las piezas comunes.
  const ctx = {
    get det() { return S.det; }, get avisos() { return S.avisos; },
    bor, bloque, escala, guardarBloque, pintar: () => pintarCuerpo(),
  };
  function anadirBloque(def) {
    if (!def || typeof def.id !== "string" || typeof def.pintar !== "function" || bloques.has(def.id)) return;
    bloques.set(def.id, { orden: 100, ...def });
    if (S.det) pintarDeFuera();
  }
  bloques.set("ide", { id: "ide", orden: 20, pintar: () => bloqueIdentidad() });
  bloques.set("git", { id: "git", orden: 40, pintar: () => bloqueGit() });
  bloques.set("quitar", { id: "quitar", orden: 900, guarda: false, pintar: () => bloqueQuitar() });
  // Quien llega desde un proyecto («Volver atrás» en «Más») ve ese, no el último que miró aquí.
  const elegir = (id) => { if (!S.lista || !S.lista.length) S.id = id; else if (S.lista.some((p) => p.id === id)) elegirProyecto(id); };
  window.SBPP = { bloque: anadirBloque, textos, elegir };

  async function pedirMarca() {
    const id = S.id;
    S.pidiendoMarca = true;
    pintarCuerpo();
    try {
      await api("/api/proyecto-nuevo/pendientes", { metodo: "POST", cuerpo: { reintentar: id }, limiteMs: 200000 });
    } catch (_) { /* sigue sin salir: se ve al releer */ }
    S.pidiendoMarca = false;
    if (id === S.id && await cargarDetalle()) pintarCuerpo();
  }

  // --- datos -----------------------------------------------------------------------------------------

  // Devuelve si la respuesta sigue valiendo: mientras llegaba se pudo pedir otra cosa.
  async function cargarDetalle() {
    const pet = ++S.pet, id = S.id;
    const vale = () => pet === S.pet && id === S.id;
    try {
      const det = await api(`/api/proyectos/${encodeURIComponent(id)}`);
      if (!vale()) return false;
      S.det = det;
      S.error = "";
    } catch (e) {
      if (!vale()) return false;
      if (!S.det) S.error = e.status === 0 ? "Sin conexión con el PC: no se pudo cargar el proyecto." : "No se pudo cargar el proyecto.";
    }
    return true;
  }

  async function refrescarLista() {
    const pet = ++S.petLista;
    try {
      const lista = await api("/api/proyectos");
      if (pet === S.petLista) { S.lista = lista; pintarTabs(); }
    } catch (_) { /* la lista de antes vale */ }
  }

  async function cargar() {
    try {
      [S.lista, S.quitados] = await Promise.all([api("/api/proyectos"), api("/api/proyectos/quitados").catch(() => [])]);
      S.avisoQuitados = "";
      let id = null;
      try { id = localStorage.getItem(CLAVE); } catch (_) { /* sin almacenamiento */ }
      if (!S.id || !S.lista.some((p) => p.id === S.id)) S.id = S.lista.some((p) => p.id === id) ? id : (S.lista[0] || {}).id || null;
      if (!S.id) { S.error = "Todavía no hay proyectos."; pintarTabs(); pintarCuerpo(); return; }
      pintarTabs();
      await cargarDetalle();
    } catch (e) {
      if (!S.lista) S.error = e.status === 0 ? "Sin conexión con el PC: no se pudieron cargar los proyectos." : "No se pudieron cargar los proyectos.";
    }
    S.entra = true; pintarTabs(); pintarCuerpo();
  }

  async function elegirProyecto(id) {
    if (id === S.id || S.guardando) return;
    if (algunoSucio() && !confirm("Hay cambios sin guardar en este proyecto. ¿Descartarlos?")) return;
    S.id = id; S.det = null; S.bor = {}; S.avisos = {}; S.error = ""; S.quitando = false; S.hecho = null;
    try { localStorage.setItem(CLAVE, id); } catch (_) { /* sin almacenamiento */ }
    pintarTabs(); pintarCuerpo();
    if (!(await cargarDetalle())) return;
    S.entra = true; pintarCuerpo();
  }

  tabs.addEventListener("keydown", (ev) => {
    if (!["ArrowLeft", "ArrowRight"].includes(ev.key) || !S.lista) return;
    const i = S.lista.findIndex((p) => p.id === S.id);
    const sig = S.lista[(i + (ev.key === "ArrowLeft" ? S.lista.length - 1 : 1)) % S.lista.length];
    ev.preventDefault();
    elegirProyecto(sig.id).then(() => { const b = tabs.querySelector(`[data-proyecto="${CSS.escape(sig.id)}"]`); if (b) b.focus(); });
  });

  // --- montaje: un bloque de «Ajustes», debajo de los modelos globales -----------------------------------

  function pedir() {
    if (!dentro() || (S.lista && S.lista.length) || S.cargando) return;
    S.cargando = true; S.error = ""; pintarCuerpo(); cargar().finally(() => { S.cargando = false; });
  }
  // La sección se monta antes de entrar (es de serie): los datos se piden cuando Ajustes se ve.
  let visible = false;
  if (window.ResizeObserver) new ResizeObserver(() => { const v = nodo.offsetWidth > 0; if (v && !visible) pedir(); visible = v; }).observe(nodo);

  // Llega uno sin carpeta, o se la ponen desde otro sitio: la lista y su bloque, al día sin recargar.
  window.addEventListener("sb-proyectos", () => {
    if (!S.lista || S.cargando) return;
    if (!S.id) { cargar(); return; }
    refrescarLista();
    pintarDeFuera();
  });

  BandejaExt.seccion("ajustes", {
    id: "proyecto",
    montar(donde) {
      if (!donde) return;
      donde.replaceChildren(nodo);
      pedir();
    },
    cambios(lista) {
      if (!S.id || S.guardando || algunoSucio()) return;
      if (lista.some(([c, id]) => (c === "scopes" && id === S.id) || (c === "config" && (id === "git" || id === "main" || id === "modelos")) || c === "roles")) {
        refrescarLista(); cargarDetalle().then((vale) => { if (vale) pintarDeFuera(); });
      }
    },
  });
})();
