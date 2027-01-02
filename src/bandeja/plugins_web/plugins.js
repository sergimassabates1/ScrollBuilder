"use strict";
// Plugins de la Bandeja: la vista «Plugins» (descubrir, instalar, quitar, publicar) y una vista
// «p-<id>» por cada plugin instalado, en un marco aislado. Todo lo que viene de un plugin o del catálogo lo escribe un
// desconocido: va como texto (`h` crea nodos de texto, nunca HTML) y su icono solo como imagen desde el núcleo.
(function () {
  const { h, poner, api } = BandejaExt;
  const ID = /^[a-z0-9-]{2,38}$/;
  const REPO = /^(?:(?:https:\/\/)?github\.com\/)?([A-Za-z0-9][A-Za-z0-9-]{0,38})\/([A-Za-z0-9._-]{1,100}?)(?:\.git)?\/?$/;
  const PERMISOS = {
    "tareas.leer": "leer tus tareas (título, estado, proyecto, prioridad y fecha)",
    "chat.proponer": "pedirle cosas a Claude, como buscar en internet (el mensaje lo envías tú)",
    "chat.escuchar": "recibir de Claude, sin preguntarte, lo que digas en tus chats sobre lo suyo",
    "gastos.leer": "leer lo que pagas por la IA: tu plan de Claude y el gasto de tus integraciones",
    "avisos.programar": "avisarte a la hora que él fije, aunque estés en otra pantalla",
    "chat.skills": "dar a Claude instrucciones suyas (skills) en tus chats, con sus permisos",
    "chat.acoplado": "poner un chat bajo su pantalla y decir a Claude qué miras (escribes tú)",
    "enlaces.proponer": "proponerte enlaces: ves la dirección y los abres tú",
    "medios.subir": "guardar en él las imágenes y los vídeos que elijas en tu equipo",
    "redes.publicar": "ver qué cuentas de redes conectas, leer las cifras de tus publicaciones y proponerte publicar (lo confirmas tú)",
    "espacio.interfaz": "cambiar el menú, el inicio y los colores cuando actives su espacio",
    "espacio.instrucciones": "decir a Claude cómo tratarte en los chats que abras en su espacio",
    "datos.ver": "que Claude vea lo que guardas en él, en tus chats sin proyecto",
    "datos.cambiar": "que Claude añada, cambie y quite lo que guardas en él cuando se lo digas",
  };
  const PROPIOS = "guardar sus propios datos";
  const noPodra = (permisos) => `conectarse por su cuenta, ver tus claves ni ${permisos.some((p) => p.id === "chat.escuchar") ? "el resto de" : ""} tus conversaciones`.replace("  ", " ");
  const AVISO = "Nadie ha revisado este plugin. Instálalo si te fías de su autor.";
  const BORRADOR = "Crea un plugin de Scroll Builder que … (usa la skill crear-plugin; si no la tienes, `bandeja plugin nuevo <id>` y su GUIA.md).";
  const VACIO = "Aún no hay plugins publicados. Crea el primero.";

  const S = {
    recom: null, deSerie: [], lista: null, errorLista: "", cuandoLista: 0, pidiendo: null,
    catalogo: null, errorCat: null, cargandoCat: false, cuandoCat: 0,
    tab: "descubrir", q: "", abierta: "", detalle: new Map(), ocupado: new Set(), errores: new Map(),
    fichas: {}, favoritos: new Set(), marcando: new Set(), cifras: {}, estrellas: {}, responsable: "", leyendo: new Set(), avisoAuto: "", quitando: "", borrarDatos: false, nuevas: new Map(), mirados: new Map(), publicar: null,
  };

  // --- piezas -----------------------------------------------------------------------------------------
  const NS = "http://www.w3.org/2000/svg";
  function trazo(d, clase) {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 14 14"); s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
    if (clase) s.setAttribute("class", clase);
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d); p.setAttribute("fill", "none"); p.setAttribute("stroke", "currentColor");
    p.setAttribute("stroke-width", "1.4"); p.setAttribute("stroke-linecap", "round"); p.setAttribute("stroke-linejoin", "round");
    s.append(p);
    return s;
  }
  const PIEZA = "M5.2 3.2a1.4 1.4 0 0 1 2.8 0h2.6v2.7a1.4 1.4 0 0 1 0 2.8v3.1H8a1.4 1.4 0 0 0-2.8 0H2.4V8.7a1.4 1.4 0 0 0 0-2.8V3.2z";
  const txt = (v, max) => String(v === null || v === undefined ? "" : v).slice(0, max || 300);
  const urlIcono = (p) => (p && p.icono && ID.test(p.id) ? `/api/plugins/${p.id}/icono?v=${encodeURIComponent(txt(p.version, 20)).replace(/%/g, "_")}` : "");
  // `otro`: el icono de uno que aún no está instalado (incluido o del catálogo).
  function icono(p, otro) {
    const src = urlIcono(p) || otro || "", caja = h("span", { class: "pl-ico", "aria-hidden": "true" });
    if (!src) { caja.append(trazo(PIEZA)); return caja; }
    const img = h("img", { src, alt: "", loading: "lazy" });
    img.addEventListener("error", () => poner(caja, trazo(PIEZA)));
    caja.append(img);
    return caja;
  }
  const boton = (texto, alPulsar, o) => h("button", {
    class: `btn${o && o.pri ? " pri" : ""}`, type: "button", disabled: !!(o && o.no), "data-foco": o && o.foco,
    "aria-label": o && o.etiqueta, "aria-pressed": o && o.pulsado, onclick: alPulsar,
  }, texto);
  const enlaceGithub = (url, texto) => (/^https:\/\/github\.com\/[^\s]+$/.test(String(url || ""))
    ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, texto) : null);
  const esperando = (texto) => h("p", { class: "pl-esperando", role: "status" }, texto);
  const fallo = (texto, reintentar) => h("div", { class: "pl-fallo", role: "alert" }, h("p", {}, texto), reintentar ? boton("Reintentar", reintentar) : null);

  // Lo que contesta el núcleo cuando algo falla, en lenguaje llano.
  const LLANO = {
    sin_red: "No hay conexión con GitHub ahora.",
    sin_cupo: "GitHub no admite más consultas por ahora. Prueba dentro de un rato.",
    bloqueado: "Este plugin está bloqueado: no se puede instalar ni abrir.",
    csrf: "La sesión ha cambiado. Recarga la página.",
    id_ocupado: "Ya tienes otro plugin con el mismo identificador. Quítalo antes de instalar este.",
  };
  function motivo(e) {
    const b = (e && e.body) || {};
    if (LLANO[b.error]) return LLANO[b.error];
    if (typeof b.detalle === "string" && b.detalle) return txt(b.detalle);
    if (typeof b.error === "string" && /\s/.test(b.error)) return txt(b.error);
    if (e && e.status === 0) return "No llega el ordenador. Vuelve a intentarlo.";
    return "No se pudo. Vuelve a intentarlo.";
  }
  const pedir = (ruta, cuerpo) => api(ruta, cuerpo === undefined ? { errorPropio: true } : { metodo: "POST", cuerpo, errorPropio: true });

  // --- los instalados y sus vistas ----------------------------------------------------------------
  const sana = (p) => p && typeof p === "object" && typeof p.id === "string" && ID.test(p.id);
  const abrible = (p) => !p.bloqueado && !p.error;
  const firma = (p) => JSON.stringify([p.sello, p.nombre, p.version, p.autor, p.permisos, p.origen && p.origen.commit, p.origen && p.origen.tipo]);
  const vistas = new Map(); // id -> firma de la vista puesta

  function ponerVistas() {
    atarChats(S.lista);
    if (ESP && ESP.aplicar(S.lista) && window.SBT && document.documentElement.dataset.sbListo) SBT.render();
    const siguen = new Set();
    for (const p of S.lista) {
      if (!abrible(p)) continue;
      siguen.add(p.id);
      vistas.set(p.id, firma(p));
      BandejaExt.anadirVista({ id: `p-${p.id}`, nombre: txt(p.nombre || p.id, 40), imagen: urlIcono(p) }, { montar: (donde) => montarPlugin(p.id, donde) });
    }
    for (const id of [...vistas.keys()]) {
      if (siguen.has(id)) continue;
      vistas.delete(id);
      if (vivo && vivo.id === id) cerrarMarco();
      BandejaExt.quitarVista(`p-${id}`);
    }
    if (vivo) { // se actualizó con él abierto: se vuelve a cargar
      const p = porId(vivo.id);
      // Si has escrito o pulsado algo dentro, no se borra solo: el marco viejo ya no puede pedir nada (409) y recargas tú.
      if (p && firma(p) !== vivo.firma) { if (vivo.escrito) vivo.avisar(); else rehacerMarco(); }
    }
  }
  // --- espacios -------------------------------------------------------------------------------------
  // Un plugin puede cambiar el menú, el inicio y los colores de toda la app. Instalarlo no lo activa: se entra y se sale a mano.
  const ESP = window.SBESP;
  const conEspacio = (p) => !!ESP && !!p && !!ESP.de(p);
  const enEspacio = (p) => !!ESP && !!ESP.activo && ESP.activo.id === p.id;
  function entrarEspacio(p) {
    if (!ESP.entrar(p)) return;
    SBT.setView(ESP.inicio(), { origen: "interno" });
    BandejaExt.avisoBreve(`Estás en «${txt(p.nombre, 40)}». Para salir, «Volver a Scroll Builder» en el menú.`, true);
  }
  function salirEspacio() { ESP.salir(); SBT.render(); pintar(); }
  const botonEspacio = (p, pri) => (!conEspacio(p) ? null : enEspacio(p)
    ? boton("Salir de su espacio", salirEspacio, { foco: `esp-${p.id}` })
    : boton("Usar su espacio", () => entrarEspacio(p), { pri, foco: `esp-${p.id}`, etiqueta: `Usar el espacio de ${txt(p.nombre, 40)}` }));
  BandejaExt.etiquetaEspacio((id, alQuitar, origen) => {
    const p = porId(id);
    if (!p || (origen && origen !== p.de) || !p.espacio || !p.espacio.instrucciones) return null; // sin el plugin, el chat ya no lleva nada suyo
    return h("details", { class: "pl-esp" }, h("summary", { title: "Este chat lleva instrucciones de un plugin" }, txt(p.nombre, 40)),
      h("div", {}, h("p", {}, `Claude sigue aquí las instrucciones de «${txt(p.nombre, 40)}», de ${txt(p.autor, 60)}:`), h("pre", { tabindex: "0" }, txt(p.espacio.instrucciones, 2000)),
        h("button", { class: "btn sm", type: "button", onclick: alQuitar }, "Quitarlas de este chat")));
  });
  const textoPermiso = (x, p) => (x === "chat.escuchar" && p.escucha ? `: «${p.escucha.cuando}»`
    : x === "espacio.interfaz" && p.espacio ? /*tr*/`. En el menú: ${p.espacio.barra.map((b) => b.nombre).join(", ")}`
      : x === "datos.ver" && p.datos ? `: ${Object.entries(p.datos).map(([k, d]) => `${k} (${d.que}; por ejemplo, ${Object.entries(d.ejemplo).map(([c, v]) => `${c}: ${v === true ? /*tr*/"sí" : v === false ? "no" : v}`).join(", ")})`).join("; ")}` : "");
  const porId = (id) => (S.lista || []).find((p) => p.id === id);

  // La lista manda: instalar o quitar desde otra pantalla o desde la terminal se nota al volver, sin recargar.
  function cargarLista() {
    if (S.pidiendo) return S.pidiendo;
    S.pidiendo = pedir("/api/plugins").then((r) => {
      const foto = () => JSON.stringify([S.lista, S.deSerie, [...S.favoritos].sort()]);
      const antes = foto(), habia = S.errorLista;
      S.deSerie = Array.isArray(r && r.de_serie) ? r.de_serie : [];
      const nadie = !S.responsable; S.responsable = txt(r && r.responsable, 80);
      S.lista = (Array.isArray(r && r.plugins) ? r.plugins : []).filter(sana);
      if (!S.marcando.size) S.favoritos = new Set(Array.isArray(r && r.favoritos) ? r.favoritos : []);
      S.errorLista = ""; S.cuandoLista = Date.now();
      ponerVistas();
      if (habia || (nadie && S.responsable) || antes !== foto()) pintar();
    }).catch((e) => { // sin lista no se quita nada: un corte no vacía la barra
      S.errorLista = motivo(e);
      pintar();
    }).finally(() => { S.pidiendo = null; });
    return S.pidiendo;
  }
  const recargarLista = () => (S.pidiendo ? S.pidiendo.then(cargarLista) : cargarLista());

  // Los de la semana vienen con la Bandeja: salen aunque no haya red.
  function cargarRecomendados() {
    pedir("/api/plugins/recomendados").then((r) => { S.recom = r && Array.isArray(r.plugins) ? r : null; pintar(); }).catch(() => null);
  }
  // Instalaciones de los que vienen con la Bandeja: solo hay cifras si compartes las estadísticas.
  function cargarCifras() {
    pedir("/api/plugins/cifras").then((r) => { S.cifras = (r && r.cifras) || {}; pintar(); }).catch(() => null);
  }
  function cargarEstrellas() {
    pedir("/api/plugins/estrellas").then((r) => { if (!S.marcando.size) S.estrellas = (r && r.estrellas) || {}; pintar(); }).catch(() => null);
  }
  const instalaciones = (id) => {
    const c = S.cifras[id];
    return c && Number.isInteger(c.instalaciones) ? cuenta(c.instalaciones, /*tr*/"instalación", /*tr*/"instalaciones") : "";
  };
  function filaRecomendado(p) {
    const clave = `r:${p.id}`, ver = () => abrirFila(clave, p.origen);
    const suyo = porId(p.id), inst = !!suyo && (suyo.origen || {}).tipo === "incluido"; // otro plugin con su id no es este
    const otro = !!suyo && !inst;
    return h("li", { class: "pl-item", "data-recomendado": p.id },
      h("div", { class: "pl-fila" }, icono(inst ? suyo : null, p.icono ? `/api/plugins/incluidos/${p.id}/icono` : ""), cabezaFila(clave, p, ver, [otro ? "Ya tienes otro con este identificador" : txt(p.porque, 140), instalaciones(p.id)].filter(Boolean).join(" · ")),
        inst ? h("span", { class: "pl-hecho" }, "Instalado") : S.abierta === clave ? null : boton(otro ? "Cambiar por este" : "Instalar", ver, { foco: `ins-${clave}`, etiqueta: otro ? `Cambiar a ${txt(p.nombre, 60)}` : `Instalar ${txt(p.nombre, 60)}` }),
        botonFavorito(p.id, p.nombre), galon(clave)),
      S.abierta === clave ? detalle(clave) : null);
  }
  function recomendados() {
    if (!S.recom || !S.recom.plugins.length) return null;
    const dia = new Date(`${txt(S.recom.semana, 10)}T12:00:00`);
    const de = Number.isNaN(dia.getTime()) ? "" : ` · semana del ${dia.toLocaleDateString("es-ES", { day: "numeric", month: "long" })}`;
    return h("section", { class: "pl-recom", "aria-label": "Recomendados" },
      h("h3", {}, `Recomendados${de}`), h("ul", { class: "pl-lista" }, primeroFavoritos(S.recom.plugins.filter(sana), (p) => p.id).map(filaRecomendado)));
  }

  function cargarCatalogo() {
    if (S.cargandoCat) return;
    S.cargandoCat = true; S.errorCat = null;
    pintar();
    pedir("/api/plugins/catalogo").then((r) => {
      S.catalogo = (Array.isArray(r && r.plugins) ? r.plugins : []).filter((p) => p && typeof p.repo === "string" && REPO.test(p.repo));
      S.cuandoCat = Date.now();
      cargarFichas();
    }).catch((e) => { S.errorCat = e; }).finally(() => { S.cargandoCat = false; pintar(); });
  }

  // Nombre, autor e instalaciones llegan después: la lista no espera por ellos.
  function cargarFichas() {
    pedir("/api/plugins/catalogo/fichas").then((r) => {
      S.fichas = (r && r.fichas && typeof r.fichas === "object") ? r.fichas : {};
      pintar();
    }).catch(() => null); // sin dato de instalaciones, no se enseña ninguno
  }
  const cuenta = (n, una, varias) => `${n.toLocaleString("es-ES")} ${n === 1 ? una : varias}`;
  // Las instalaciones (`descargas`: lo que cuenta GitHub al instalar), solo si se saben: un número que no se sabe no se inventa.
  function numeros(repo) {
    const f = S.fichas[repo] || {};
    return Number.isInteger(f.descargas) ? [cuenta(f.descargas, /*tr*/"instalación", /*tr*/"instalaciones")] : [];
  }

  // --- estrellas ------------------------------------------------------------------------------------
  // La clave es `dueño/repo` si el plugin está en GitHub, y su id si no. Los que tienen tu estrella salen primero.
  // La cifra es el total de Scroll Builder: quien la da no necesita cuenta de GitHub. Sin red no hay cifra.
  const ESTRELLA = "M7 1.6l1.65 3.4 3.75.5-2.75 2.6.7 3.7L7 10l-3.35 1.8.7-3.7L1.6 5.5l3.75-.5z";
  const claveDe = (p) => (p.origen && p.origen.repo) || p.id;
  const PRIVACIDAD = /*tr*/"https://github.com/sergimassabates1/scrollbuilder/blob/main/docs/privacidad.md#estrellas-de-los-plugins";
  // Se lee antes de dar una estrella (RGPD, art. 13): por eso va encima de la lista y no en el aviso de después.
  const avisoEstrellas = () => (S.responsable ? h("p", { class: "pl-aviso-fav" },
    `Al dar una estrella aceptas que se envíe a ${S.responsable} (Scroll Builder) qué plugin es y una marca al azar, para sumarla al total público. Puedes quitarla cuando quieras. Si tienes menos de 14 años, no la des. `,
    h("a", { href: PRIVACIDAD, target: "_blank", rel: "noopener noreferrer" }, "Privacidad")) : null);
  const estrellasDe = (clave) => { const n = S.estrellas[String(clave).toLowerCase()]; return Number.isInteger(n) ? n : 0; };
  const primeroFavoritos = (lista, clave) => [...lista].sort((a, b) => S.favoritos.has(clave(b)) - S.favoritos.has(clave(a)) || estrellasDe(clave(b)) - estrellasDe(clave(a)));
  function botonFavorito(clave, nombre) {
    const si = S.favoritos.has(clave), n = estrellasDe(clave) || null;
    const que = /*tr*/`${si ? "Quitar la" : "Dar una"} estrella: ${txt(nombre, 60)}`;
    return h("button", { class: `pl-fav${si ? " on" : ""}`, type: "button", "data-foco": `fav-${clave}`, "data-fav": clave,
      "aria-pressed": String(si), "aria-disabled": !S.lista || S.marcando.has(clave) ? "true" : undefined,
      "aria-label": n === null ? que : `${que} (${cuenta(n, /*tr*/"estrella", /*tr*/"estrellas")})`,
      title: "Estrella. Lo verás primero",
      onclick: () => marcar(clave) }, trazo(ESTRELLA), n === null ? null : h("span", {}, n.toLocaleString("es-ES")));
  }
  function marcar(clave) {
    if (!S.lista || S.marcando.has(clave)) return; // sin la lista aún no se ha visto a quién se manda
    const si = !S.favoritos.has(clave);
    const poner_ = (v) => { if (v) S.favoritos.add(clave); else S.favoritos.delete(clave); };
    S.marcando.add(clave); poner_(si); pintar();
    pedir("/api/plugins/favorito", { clave, favorito: si })
      .then((r) => {
        const total = r && Number.isInteger(r.total) ? r.total : null;
        if (total !== null) S.estrellas = { ...S.estrellas, [clave.toLowerCase()]: total };
        if (r && r.pendiente) BandejaExt.avisoBreve("Estrella guardada. Sumará al total cuando haya conexión.");
        else if (si && total !== null) BandejaExt.avisoBreve("Estrella dada. Suma en el total público, sin tu nombre.", true);
      })
      .catch(() => { poner_(!si); BandejaExt.avisoBreve("No se pudo guardar la estrella. Prueba otra vez."); })
      .finally(() => { S.marcando.delete(clave); pintar(); });
  }

  // --- mirar, instalar, actualizar, quitar ----------------------------------------------------------
  // Lo que se va a instalar, tal como lo ha mirado el núcleo: manifiesto, permisos, commit.
  function leerMirado(r) {
    const m = r.manifiesto || r.manifest || r;
    const crudos = Array.isArray(r.permisos) ? r.permisos : Array.isArray(m.permisos) ? m.permisos : [];
    const nuevos = new Set((Array.isArray(r.permisos_nuevos) ? r.permisos_nuevos : []).map((x) => (typeof x === "string" ? x : x && (x.id || x.permiso))));
    const permisos = crudos.map((x) => {
      const id = typeof x === "string" ? x : x && (x.id || x.permiso);
      const texto = String((x && x.texto) || PERMISOS[id] || id); // sin tope: lo que se aprueba se lee entero (lo limita el manifiesto)
      // Las instrucciones del espacio son largas: van aparte, plegadas.
      const largo = id === "espacio.instrucciones" && m.espacio ? txt(m.espacio.instrucciones, 5000) : "";
      const corto = largo ? PERMISOS[id] : texto;
      return { id, texto: corto.charAt(0).toLowerCase() + corto.slice(1), largo, nuevo: nuevos.has(id), detalle: (x && x.detalle) || [] };
    }).filter((x) => typeof x.id === "string");
    return { id: m.id, nombre: txt(m.nombre, 40), descripcion: txt(m.descripcion, 140), autor: txt(m.autor, 60), version: txt(m.version, 20), skills: Array.isArray(r.skills) ? r.skills : [],
      licencia: txt(m.licencia, 20), commit: r.commit, instalado: !!r.instalado, ocupado: !!r.id_ocupado, ocupadoPor: r.ocupado_por || null, permisos };
  }
  function mirar(clave, origen) {
    S.detalle.set(clave, { cargando: true, origen });
    pintar();
    return pedir("/api/plugins/mirar", { origen })
      .then((r) => { S.detalle.set(clave, { origen, mirado: leerMirado(r) }); })
      .catch((e) => { S.detalle.set(clave, { origen, error: motivo(e) }); })
      .finally(() => { pintar(); verPie(); });
  }
  // La franja fija no sube por encima de su ficha, y con «Instalar» ya a la vista no puede tapar «Podrá / No podrá»
  // ni «Leer las instrucciones»: si el botón queda fuera o la franja pisa alguno, se sube la fila. Si con una
  // descripción larga la línea de la primera skill sigue debajo, se desplaza lo que falta.
  function verPie() {
    const pie = cuerpo.querySelector(".pl-pie"), marco = nodo.closest(".scroll");
    if (!pie || !marco) return;
    const puede = pie.parentElement.querySelector(".pl-puede"), leer = pie.parentElement.querySelector(".pl-leer");
    const pisa = (x) => (x ? x.getBoundingClientRect().bottom - pie.getBoundingClientRect().top : -Infinity); // sin skills no hay línea
    if (pie.getBoundingClientRect().bottom > marco.getBoundingClientRect().bottom + 1 || pisa(puede) > -1 || pisa(leer) > -1) pie.closest(".pl-item").scrollIntoView({ block: "start" });
    if (pisa(leer) > -1) marco.scrollTop += pisa(leer) + 4;
  }
  function abrirFila(clave, origen) {
    S.abierta = S.abierta === clave ? "" : clave;
    S.quitando = "";
    const d = S.detalle.get(clave);
    if (S.abierta && origen && (!d || d.error)) mirar(clave, origen);
    else { pintar(); verPie(); }
  }
  // Solo el que viene con Scroll Builder puede ponerse en lugar de otro con su identificador, sin perder lo guardado.
  const cambiable = (d) => d.mirado.ocupado && String(d.origen).startsWith("incluido:");
  // Qué plugin se sustituye y cómo se vuelve a él. `a` es su nombre y su origen.
  function sustituido(a) {
    const o = (a && a.origen) || {}, n = txt(a && a.nombre, 40);
    if (o.tipo === "github") return [`Sustituye a «${n}», de GitHub (${txt(o.repo, 140)}).`, `Para volver: quita este, pega ${txt(o.repo, 140)} en el buscador de Plugins e instálalo.`];
    if (o.tipo === "carpeta") return [`Sustituye a «${n}», de tu carpeta ${txt(o.ruta, 300)}.`, `Para volver: quita este y pide en el chat «instala el plugin de la carpeta ${txt(o.ruta, 300)}».`];
    return [];
  }
  const notas = (lineas_) => lineas_.filter(Boolean).map((x) => h("p", { class: "pl-nota" }, x));
  const hecho = (c) => notas([...sustituido(c.anterior), "Lo que guardaba el anterior sigue ahí.", c.apartado ? `Lo que este tenía de otra vez no se ha borrado: está en ${txt(c.apartado, 300)}, en los nombres con «.antes».` : ""]);
  function instalar(clave) {
    const d = S.detalle.get(clave);
    if (!d || !d.mirado || S.ocupado.has(clave)) return;
    const cambiar = cambiable(d);
    S.ocupado.add(clave); S.errores.delete(clave);
    pintar();
    pedir("/api/plugins/instalar", { origen: d.origen, commit: d.mirado.commit, permisos: d.mirado.permisos.map((p) => p.id), cambiar })
      .then(async (r) => {
        S.nuevas.delete(d.mirado.id); S.mirados.delete(d.mirado.id);
        await recargarLista();
        if (cambiar) d.cambio = { anterior: d.mirado.ocupadoPor, apartado: r && r.apartado };
        d.mirado.instalado = true; d.mirado.ocupado = false;
        const f = clave.startsWith("c:") && S.fichas[clave.slice(2)];
        if (f && Number.isInteger(f.descargas)) f.descargas++;
        BandejaExt.avisoBreve(`«${d.mirado.nombre}» instalado. Está en «Más».`, true);
      })
      .catch((e) => {
        if (e.status === 409 && (!e.body || e.body.error !== "id_ocupado")) { S.errores.set(clave, "El plugin ha cambiado desde que lo miraste. Esto es lo que pide ahora."); mirar(clave, d.origen); }
        else S.errores.set(clave, motivo(e));
      })
      .finally(() => { S.ocupado.delete(clave); pintar(); });
  }
  function quitar(p) {
    const clave = `i:${p.id}`;
    S.ocupado.add(clave);
    pintar();
    pedir("/api/plugins/quitar", { id: p.id, borrar_datos: S.borrarDatos })
      .then(async () => {
        if (window.SBNAV) SBNAV.fijas.cambiar(`p-${p.id}`, false);
        S.quitando = ""; S.abierta = ""; S.detalle.clear();
        await recargarLista();
        if (window.SBT) SBT.render();
      })
      .catch((e) => S.errores.set(clave, motivo(e)))
      .finally(() => { S.ocupado.delete(clave); pintar(); });
  }
  // ¿Hay versión nueva en GitHub? Se mira al abrir «Instalados», como mucho cada 10 minutos. Uno que viene con la
  // Bandeja se actualiza con ella, pero lo que pide de más (un permiso, otra skill) espera a que se acepte.
  function buscarNuevas() {
    for (const p of S.lista || []) {
      const o = p.origen || {};
      const incluido = o.tipo === "incluido", origen = incluido ? `incluido:${p.id}` : o.repo;
      if ((o.tipo !== "github" && !incluido) || p.bloqueado || Date.now() - (S.mirados.get(p.id) || 0) < 600000) continue;
      S.mirados.set(p.id, Date.now());
      pedir("/api/plugins/mirar", { origen }).then((r) => {
        const m = leerMirado(r);
        if (incluido ? m.permisos.some((x) => x.nuevo) : m.commit && m.commit !== o.commit) S.nuevas.set(p.id, { origen, mirado: m });
        else S.nuevas.delete(p.id);
        pintar();
      }).catch(() => null); // sin red o sin cupo: no hay nada que ofrecer
    }
  }

  // --- fijar y abrir ---------------------------------------------------------------------------------
  // `vista`: `p-<id>` la de un plugin instalado; la de uno de serie es su id.
  const fijada = (vista) => !!window.SBNAV && SBNAV.fijas.lista([], () => true).includes(vista);
  function fijar(vista) {
    SBNAV.fijas.cambiar(vista, !fijada(vista));
    if (window.SBT) SBT.render();
    pintar();
  }
  // Desde el panel reducido, el plugin se abre en el panel; desde la pantalla completa, a pantalla completa.
  const abrir = (id) => abrirVista(`p-${id}`);
  function abrirVista(vista) {
    if (window.SBT) SBT.setView(vista, { origen: "interno", flota: !!document.querySelector(".app.flota") });
  }

  // --- publicar --------------------------------------------------------------------------------------
  function prepararPublicacion(id, privado) {
    const pub = { id, privado, cargando: true };
    S.publicar = pub;
    pintar();
    pedir(`/api/plugins/${id}/publicar/preparar`, { privado })
      .then((r) => { pub.preparado = r; })
      .catch((e) => { pub.error = motivo(e); })
      .finally(() => { pub.cargando = false; if (S.publicar === pub) pintar(); });
  }
  // `seguir`: tras crear el repositorio en GitHub. El servidor no lo crea nunca por su cuenta: solo sigue si ya está.
  function publicar(seguir) {
    const pub = S.publicar;
    if (!pub || !pub.preparado || pub.enviando) return;
    seguir = seguir === true;
    pub.enviando = true; pub.error = ""; pub.abierto = false;
    pintar();
    pedir(`/api/plugins/${pub.id}/publicar`, { huella: pub.preparado.huella, privado: pub.privado, seguir })
      .then((r) => { pub.hecho = r || {}; pub.crear = ""; S.cuandoCat = 0; })
      .catch((e) => {
        pub.crear = ""; pub.noEsta = false;
        if (e.status === 409 && (!e.body || e.body.error !== "repo_ajeno")) { // lo visto ya no es lo que hay
          prepararPublicacion(pub.id, pub.privado);
          S.publicar.aviso = "Algo ha cambiado desde que lo miraste. Revísalo otra vez antes de publicar.";
        } else if (e.body && e.body.error === "crear_repo") { pub.crear = e.body.url; pub.noEsta = seguir; }
        else if (e.status === 422 && e.body && Array.isArray(e.body.problemas)) pub.preparado.problemas = e.body.problemas;
        else pub.error = motivo(e);
      })
      .finally(() => { pub.enviando = false; pintar(); });
  }
  // La cuenta no puede crear repositorios desde aquí: se crea en GitHub con todo relleno y, al volver, se termina
  // solo. Es lo mismo que la persona ya confirmó: la huella no cambia.
  function seguirPublicando() {
    const pub = S.publicar;
    if (!document.hidden && pub && pub.crear && pub.abierto && !pub.enviando && nodo.isConnected) publicar(true);
  }
  window.addEventListener("focus", seguirPublicando);
  document.addEventListener("visibilitychange", seguirPublicando);
  function pasoCrear(pub) {
    const a = enlaceGithub(pub.crear, "Crear el repositorio en GitHub");
    if (!a) return null;
    a.className = "btn pri"; a.setAttribute("data-foco", "crear-repo");
    a.addEventListener("click", () => { pub.abierto = true; });
    return h("div", { class: "pl-puede", role: "status" },
      h("p", {}, "Falta un paso: tu sesión no puede crear repositorios desde aquí. Se abre GitHub con todo relleno: déjalo vacío, sin README, pulsa «Create repository» y vuelve. Se publicará solo."),
      pub.noEsta ? h("p", {}, "Todavía no veo el repositorio. Si ya lo has creado, tu sesión de GitHub en este ordenador no tiene acceso a él.") : null,
      h("div", { class: "pl-acciones" }, a, boton("Ya lo he creado", () => publicar(true), { foco: "ya-creado", no: !!pub.enviando })));
  }
  const tamano = (b) => (b < 1024 ? `${b} B` : b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1).replace(".", ",")} MB`);
  const salirDePublicar = () => (window.SBT ? window.SBT.subir(cerrarPublicar) : cerrarPublicar());
  function cerrarPublicar() {
    const id = S.publicar && S.publicar.id;
    S.publicar = null;
    pintar();
    const b = nodo.querySelector(`[data-foco="pub-${id}"]`);
    if (b) b.focus();
  }
  function panelPublicar() {
    const pub = S.publicar, p = porId(pub.id) || { id: pub.id, nombre: pub.id }, d = pub.preparado;
    const volver = h("button", { class: "btn sm", type: "button", "data-foco": "volver", onclick: salirDePublicar }, /*tr*/"‹ Instalados");
    const titulo = h("h2", {}, `Publicar «${txt(p.nombre, 40)}»`);
    if (pub.hecho) {
      return [volver, titulo, h("p", { role: "status" }, pub.privado ? "Publicado en privado: solo lo ves tú." : "Publicado. Ya lo puede instalar cualquiera."),
        h("p", { class: "pl-url" }, enlaceGithub(pub.hecho.url, pub.hecho.url))];
    }
    const radio = (privado, nombre, explica) => h("label", { class: "pl-radio" },
      h("input", { type: "radio", name: "pl-visibilidad", "data-foco": privado ? "privado" : "publico", checked: pub.privado === privado, disabled: !!pub.enviando,
        onchange: () => prepararPublicacion(pub.id, privado) }),
      h("span", {}, h("b", {}, nombre), h("small", {}, explica)));
    const problemas = d && Array.isArray(d.problemas) ? d.problemas : [];
    return [volver, titulo,
      pub.aviso ? h("p", { class: "pl-nota", role: "alert" }, pub.aviso) : null,
      h("fieldset", { class: "pl-quien" }, h("legend", {}, "Quién lo podrá ver"),
        radio(false, "Público", "Lo verá cualquiera y puede copiarse: no se podrá retirar del todo."),
        radio(true, "Privado", "Solo tú y quien invites en GitHub. No sale en Descubrir.")),
      pub.cargando ? esperando("Revisando los ficheros… puede tardar unos segundos.") : null,
      d ? [
        h("dl", { class: "pl-datos" },
          h("dt", {}, "Cuenta de GitHub"), h("dd", {}, txt(d.cuenta, 60)),
          h("dt", {}, "Repositorio"), h("dd", { class: "pl-mono" }, txt(d.repo, 160)),
          h("dt", {}, "Visibilidad"), h("dd", {}, d.visibilidad === "privado" ? "Privado" : "Público")),
        h("h3", {}, "Ficheros que se suben"),
        h("ul", { class: "pl-ficheros" }, (Array.isArray(d.ficheros) ? d.ficheros : []).map((f) => h("li", {}, h("span", { class: "pl-mono" }, txt(f.nombre, 80)), h("span", { class: "pl-mono" }, tamano(Number(f.bytes) || 0))))),
        problemas.length ? h("div", { class: "pl-problemas", role: "alert" }, h("h3", {}, "Hay que arreglar esto antes de publicar"),
          h("ul", {}, problemas.map((x) => h("li", {}, txt(typeof x === "string" ? x : x && (x.texto || x.detalle), 300))))) : null,
      ] : null,
      pub.error ? fallo(pub.error, () => prepararPublicacion(pub.id, pub.privado)) : null,
      pub.crear ? pasoCrear(pub) : null,
      pub.enviando ? esperando("Publicando en GitHub… puede tardar un minuto.") : null,
      h("div", { class: "pl-acciones" },
        pub.crear ? null : boton("Publicar en GitHub", publicar, { pri: true, foco: "publicar", no: !d || pub.cargando || pub.enviando || problemas.length > 0 }),
        boton("Cancelar", salirDePublicar, { foco: "cancelar", no: !!pub.enviando }))];
  }

  // --- la vista «Plugins» ----------------------------------------------------------------------------
  const estrecho = !!window.matchMedia && matchMedia("(max-width:760px), (max-width:1000px) and (max-height:500px) and (pointer:coarse)").matches; // en el móvil, el texto largo se corta
  const buscador = h("input", { type: "search", class: "pl-q", placeholder: estrecho ? "Buscar o pegar de GitHub" : "Buscar plugins o pegar una dirección de GitHub",
    "aria-label": "Buscar plugins o pegar una dirección de GitHub", autocomplete: "off", spellcheck: "false" });
  buscador.addEventListener("input", () => {
    S.q = buscador.value;
    if (REPO.test(S.q.trim())) S.tab = "descubrir";
    pintar();
  });
  const crear = h("button", { class: "btn pri pl-crear", type: "button", onclick: () => BandejaExt.borradorPlugin(BORRADOR) }, trazo("M7 3v8M3 7h8"), "Crear uno");
  const pestanas = h("div", { class: "pl-tabs", role: "tablist" });
  const cuerpo = h("div", { class: "pl-cuerpo", role: "tabpanel" });
  const cabeza = h("div", { class: "pl-cab" }, h("div", { class: "pl-busca" }, buscador, crear), pestanas);
  const nodo = h("div", { class: "pl", "data-vivo": true }, cabeza, cuerpo);

  // Lo largo de un permiso va plegado bajo una línea que dice qué es y cómo empieza; dentro, entero: es lo que se aprueba.
  function plegado(clave, resumen, cuerpo_) {
    return h("details", { class: "pl-ejemplo", open: S.leyendo.has(clave), ontoggle: (ev) => { if (ev.target.open) S.leyendo.add(clave); else S.leyendo.delete(clave); } },
      h("summary", { "data-foco": `ej-${clave}` }, h("span", { class: "chev", "aria-hidden": "true" }, "›"), h("span", { class: "pl-resumen" }, resumen)), cuerpo_);
  }
  function punto(p, id) {
    const clave = `${id}/${p.id}`;
    return h("li", {}, p.texto, p.nuevo ? h("span", { class: "tag pl-nuevo" }, "Nuevo") : null,
      p.largo ? plegado(clave, `Instrucciones: «${p.largo.slice(0, 120)}»`, h("p", { class: "pl-entero" }, p.largo)) : null,
      p.detalle && p.detalle.length ? plegado(clave, "Ver un ejemplo de lo que recibe", h("ul", {}, p.detalle.map((l) => h("li", {}, String(l))))) : null);
  }
  function lineas(permisos, id) {
    return h("div", { class: "pl-puede" },
      h("p", {}, trazo("M2.8 7.4l2.8 2.8 5.6-6", /*id*/"si"), h("span", {}, h("b", {}, "Podrá:"))),
      h("ul", { class: "pl-permisos" }, permisos.map((p) => punto(p, id)), h("li", {}, PROPIOS)),
      h("p", {}, trazo("M7 2a5 5 0 1 0 0 10A5 5 0 0 0 7 2zM3.6 3.6l6.8 6.8", "no"), h("span", {}, h("b", {}, permisos.some((p) => p.id === "chat.skills") ? "Su pantalla no podrá: " : "No podrá: "), noPodra(permisos))));
  }
  // Lo que Claude sabrá hacer con él en el chat. Antes de instalar, con el texto entero de cada skill.
  function skills(lista, id, puestas) {
    if (!Array.isArray(lista) || !lista.length) return null;
    return h("div", { class: "pl-skills" }, h("p", {}, h("b", {}, "En el chat: "), "Claude las usa solo cuando toca, o las pides tú escribiendo «/»."),
      !puestas && lista.some((s) => s.texto) ? h("p", { class: "pl-nota" }, "Son instrucciones para Claude, que trabaja con los permisos de tu chat. Ábrelas y léelas antes de aceptar.") : null,
      h("ul", {}, lista.map((s) => {
        const cabeza_ = [h("b", {}, txt(s.nombre, 40)), " · ", txt(s.descripcion, 300)];
        if (!s.texto) return h("li", {}, cabeza_);
        const clave = `${id}/${s.nombre}`, n = String(s.texto).split("\n").length;
        return h("li", {}, h("details", { open: S.leyendo.has(clave), ontoggle: (ev) => { if (ev.target.open) S.leyendo.add(clave); else S.leyendo.delete(clave); } },
          h("summary", { "data-foco": `sk-${clave}` }, cabeza_,
          h("span", { class: "pl-leer" }, h("span", { class: "chev", "aria-hidden": "true" }, "›"), ` Leer las instrucciones · ${cuenta(n, /*tr*/"línea", /*tr*/"líneas")}`)), h("pre", { tabindex: "0" }, txt(s.texto, 50000))));
      })));
  }
  // «Usar también en tareas automáticas»: apagado de serie; encenderlo pide leer el riesgo. Solo con skills aceptadas.
  function automaticas(p) {
    if (!p.huella || p.bloqueado) return null;
    const clave = `a:${p.id}`, si = !!p.automaticas, avisando = !si && S.avisoAuto === p.id, ocupado = S.ocupado.has(clave);
    const poner_ = (activo) => {
      S.ocupado.add(clave); S.errores.delete(clave);
      pintar();
      pedir("/api/plugins/automaticas", { id: p.id, activo, huella: p.huella })
        .then(() => { S.avisoAuto = ""; return recargarLista(); })
        .catch((e) => { S.errores.set(clave, motivo(e)); S.avisoAuto = ""; return recargarLista(); })
        .finally(() => { S.ocupado.delete(clave); pintar(); });
    };
    return h("div", { class: "pl-auto" },
      h("button", { class: "pl-sw", type: "button", role: "switch", "aria-checked": String(si), disabled: ocupado, "data-foco": clave,
        onclick: () => { if (si) poner_(false); else { S.avisoAuto = avisando ? "" : p.id; pintar(); } } },
        h("span", { class: "pl-pista", "aria-hidden": "true" }), "Usar también en tareas automáticas"),
      avisando ? h("div", { class: "pl-riesgo", role: "group", "aria-label": "Antes de encenderlo" },
        h("p", {}, "Claude seguirá estas instrucciones sin nadie delante y con los permisos de cada tarea. Enciéndelo solo si las has leído y te fías."),
        h("div", { class: "pl-acciones" }, boton("Encender", () => poner_(true), { pri: true, foco: `${clave}-si`, no: ocupado }),
          boton("Cancelar", () => { S.avisoAuto = ""; pintar(); }, { foco: `${clave}-no` })))
        : h("p", { class: "pl-nota" }, si ? "Encendido. Si cambian sus instrucciones, se apaga solo." : "Apagado: solo se usan en tus chats."),
      S.errores.has(clave) ? h("p", { class: "pl-mal", role: "alert" }, S.errores.get(clave)) : null);
  }
  // El botón que decide y su aviso, fijos al pie de la ficha abierta: se ven sin desplazar, también con una skill abierta.
  const piePara = (origen, ...hijos) => h("div", { class: "pl-pie" }, h("p", { class: "pl-nota" }, String(origen).startsWith("incluido:") ? "Viene con Scroll Builder." : AVISO), ...hijos);
  function detalle(clave, extra) {
    const d = S.detalle.get(clave), error = S.errores.get(clave);
    if (!d) return null;
    if (d.cargando) return h("div", { class: "pl-det" }, error ? h("p", { class: "pl-nota", role: "alert" }, error) : null, esperando("Mirando qué pide este plugin… puede tardar unos segundos."));
    if (d.error) return h("div", { class: "pl-det" }, fallo(d.error, () => mirar(clave, d.origen)));
    const m = d.mirado, ocupado = S.ocupado.has(clave);
    const ya = !m.ocupado && (m.instalado || !!porId(m.id));
    const cambiar = cambiable(d);
    return h("div", { class: "pl-det" },
      lineas(m.permisos, clave), skills(m.skills, m.id),
      h("p", { class: "pl-meta" }, [`Versión ${m.version}`, m.licencia ? `Licencia ${m.licencia}` : "", m.autor ? `por ${m.autor}` : ""].filter(Boolean).join(" · "),
        extra ? [" · ", extra] : null),
      piePara(d.origen,
      cambiar ? [...notas(sustituido(m.ocupadoPor)), h("p", { class: "pl-ocupado" }, "Lo que guardaste se conserva: se copia a este, y el anterior se queda con lo suyo.")]
        : d.cambio ? hecho(d.cambio)
        : m.ocupado ? h("p", { class: "pl-mal", role: "alert" }, LLANO.id_ocupado) : null,
      error ? h("p", { class: "pl-mal", role: "alert" }, error) : null,
      ocupado ? esperando("Instalando… puede tardar unos segundos.") : null,
      h("div", { class: "pl-acciones" }, ya
        ? [h("span", { class: "pl-hecho", role: "status" }, "Instalado"), porId(m.id) && abrible(porId(m.id)) ? boton("Abrir", () => abrir(m.id), { pri: !conEspacio(porId(m.id)), foco: `abrir-${clave}` }) : null, botonEspacio(porId(m.id), true)]
        : boton(cambiar ? "Cambiar por este" : "Instalar", () => instalar(clave), { pri: true, foco: `ok-${clave}`, no: ocupado || (m.ocupado && !cambiar) }))));
  }
  // El autor lo escribe quien publica, así que va en su propia línea: no puede hacerse pasar por la cuenta ni por las cifras.
  const cabezaFila = (clave, p, alPulsar, pie, firma_) => h("button", { class: "pl-txt", type: "button", "aria-expanded": String(S.abierta === clave), "data-foco": clave, onclick: alPulsar },
    h("b", {}, txt(p.nombre, 60)), p.descripcion ? h("span", {}, txt(p.descripcion, 140)) : null, pie ? h("small", {}, pie) : null, firma_ ? h("small", { class: "pl-firma" }, `Firmado por ${firma_}`) : null);
  const galon = (clave) => trazo(S.abierta === clave ? "M3.5 8.8L7 5.3l3.5 3.5" : "M3.5 5.3L7 8.8l3.5-3.5", "pl-galon");

  function filaCatalogo(p, origen) {
    const clave = `c:${p.repo}`, ver = () => abrirFila(clave, origen || p.repo);
    const inst = !!p.instalado || (S.lista || []).some((x) => x.origen && x.origen.repo === p.repo);
    const f = S.fichas[p.repo] || {}, autor = txt(f.autor, 60);
    const pie = [p.autor ? `por ${txt(p.autor, 60)}` : "", ...numeros(p.repo)].filter(Boolean).join(" · ");
    if (f.nombre && !origen) p = Object.assign({}, p, { nombre: txt(f.nombre, 40) });
    return h("li", { class: "pl-item", "data-repo": p.repo },
      h("div", { class: "pl-fila" }, icono((S.lista || []).find((x) => x.origen && x.origen.repo === p.repo), `/api/plugins/catalogo/icono?repo=${encodeURIComponent(p.repo)}`), cabezaFila(clave, p, ver, pie, autor && autor !== p.autor ? autor : ""),
        inst ? h("span", { class: "pl-hecho" }, "Instalado") : S.abierta === clave ? null : boton("Instalar", ver, { foco: `ins-${clave}`, etiqueta: `Instalar ${txt(p.nombre, 60)}` }),
        botonFavorito(p.repo, p.nombre), galon(clave)),
      S.abierta === clave ? detalle(clave, enlaceGithub(p.url, "Ver el código")) : null);
  }

  function descubrir() {
    const q = S.q.trim(), m = REPO.exec(q), llano = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const out = [];
    if (m) {
      const repo = `${m[1]}/${m[2]}`;
      out.push(h("ul", { class: "pl-lista" }, filaCatalogo({ repo, nombre: repo, descripcion: "La dirección que has pegado.", url: `https://github.com/${repo}` }, repo)));
      return out;
    }
    if (!q) out.push(recomendados());
    if (S.errorCat) {
      const codigo = S.errorCat.body && S.errorCat.body.error;
      out.push(fallo(`${codigo === "sin_red" || codigo === "sin_cupo" ? LLANO[codigo] : motivo(S.errorCat)} Si tienes la dirección de un plugin, pégala arriba.`, cargarCatalogo));
    } else if (!S.catalogo) out.push(h("div", { class: "loading local", role: "status" }, "Buscando plugins en GitHub… puede tardar unos segundos."));
    if (S.catalogo) {
      const t = llano(q);
      const lista = S.catalogo.filter((p) => !(S.fichas[p.repo] || {}).no_vale).filter((p) => !t || llano(`${p.nombre} ${p.descripcion} ${p.autor} ${p.repo} ${(S.fichas[p.repo] || {}).nombre || ""} ${(S.fichas[p.repo] || {}).autor || ""}`).includes(t));
      if (lista.length) out.push(h("ul", { class: "pl-lista" }, primeroFavoritos(lista, (p) => p.repo).map((p) => filaCatalogo(p))));
      else if (!S.errorCat) out.push(h("p", { class: "pl-vacio" }, t ? "Ningún plugin coincide con lo que buscas." : VACIO));
    }
    return out;
  }

  function filaInstalado(p) {
    const clave = `i:${p.id}`, o = p.origen || {}, nueva = S.nuevas.get(p.id), abierta = S.abierta === clave;
    const carpeta = o.tipo === "carpeta", ocupado = S.ocupado.has(clave), nombre = txt(p.nombre || p.id, 40);
    const permisos = (Array.isArray(p.permisos) ? p.permisos : []).map((x) => ({ id: x, texto: (PERMISOS[x] || x) + textoPermiso(x, p), largo: x === "espacio.instrucciones" && p.espacio ? txt(p.espacio.instrucciones, 5000) : "", detalle: x === "chat.escuchar" ? p.detalle_escucha : [] }));
    const pie = [o.repo ? `por ${txt(o.repo, 140).split("/")[0]}` : "", p.version ? `versión ${txt(p.version, 20)}` : "", carpeta ? "desde una carpeta tuya" : "", o.tipo === "incluido" ? "viene con Scroll Builder" : "", p.automaticas ? "en tareas automáticas" : "", o.tipo === "incluido" ? instalaciones(p.id) : "", ...numeros(o.repo)].filter(Boolean).join(" · ");
    const claveNueva = `u:${p.id}`;
    let abajo = null;
    if (S.quitando === p.id) {
      abajo = h("div", { class: "pl-det", role: "group", "aria-label": `Quitar ${nombre}` },
        h("p", {}, `¿Quitar «${nombre}»?`),
        h("label", { class: "pl-check" }, h("input", { type: "checkbox", "data-foco": "borrar", checked: S.borrarDatos, onchange: (ev) => { S.borrarDatos = ev.target.checked; } }), "Borrar también lo que ha guardado"),
        p.datos_de_otros ? h("p", { class: "pl-nota" }, "Si lo marcas, se borra también lo que guardaron otros plugins con este identificador y las copias apartadas.") : null,
        notas(sustituido(p.sustituye)),
        S.errores.has(clave) ? h("p", { class: "pl-mal", role: "alert" }, S.errores.get(clave)) : null,
        h("div", { class: "pl-acciones" }, boton("Sí, quitar", () => quitar(p), { pri: true, foco: `si-${p.id}`, no: ocupado }), boton("No", () => { S.quitando = ""; pintar(); }, { foco: `no-${p.id}` })));
    } else if (abierta) {
      const sube = S.detalle.get(claveNueva);
      abajo = sube && nueva ? detalle(claveNueva) : h("div", { class: "pl-det" }, lineas(permisos, clave), skills(p.skills, p.id, true), automaticas(p), o.tipo === "github" ? h("p", { class: "pl-meta" }, enlaceGithub(`https://github.com/${o.repo}`, "Ver el código")) : o.ruta ? h("p", { class: "pl-meta pl-mono" }, txt(o.ruta, 300)) : null);
    }
    // La actualización se mira aquí mismo: enseña lo que pide la versión nueva y se confirma.
    const actualizar = () => {
      S.detalle.set(claveNueva, { origen: nueva.origen, mirado: Object.assign({}, nueva.mirado, { instalado: false }) });
      S.abierta = clave; S.quitando = "";
      pintar();
      verPie();
    };
    let cambio = null;
    if (abierta && nueva && S.detalle.has(claveNueva)) {
      const d = S.detalle.get(claveNueva);
      cambio = h("div", { class: "pl-det" }, d.cargando ? esperando("Mirando la versión nueva…") : d.error ? fallo(d.error, () => mirar(claveNueva, d.origen)) : [
        h("p", {}, h("b", {}, `Versión ${d.mirado.version}`)), lineas(d.mirado.permisos), skills(d.mirado.skills, p.id),
        piePara(d.origen,
        S.errores.has(claveNueva) ? h("p", { class: "pl-mal", role: "alert" }, S.errores.get(claveNueva)) : null,
        S.ocupado.has(claveNueva) ? esperando("Actualizando…") : null,
        h("div", { class: "pl-acciones" }, boton("Actualizar ahora", () => instalar(claveNueva), { pri: true, foco: `ok-${claveNueva}`, no: S.ocupado.has(claveNueva) })))]);
      if (S.quitando !== p.id) abajo = cambio;
    }
    return h("li", { class: "pl-item", "data-id": p.id },
      h("div", { class: "pl-fila" }, icono(p),
        cabezaFila(clave, Object.assign({}, p, { nombre }), () => { S.detalle.delete(claveNueva); abrirFila(clave); }, pie, txt(p.autor, 60)),
        botonFavorito(claveDe(p), nombre), galon(clave)),
      p.automaticas_apagada ? h("p", { class: "pl-det pl-mal", role: "status" }, "Han cambiado sus instrucciones: se apagó «Usar también en tareas automáticas».") : null,
      p.bloqueado ? h("p", { class: "pl-det pl-mal" }, "Bloqueado: no se puede abrir. Quítalo.") : p.error ? h("p", { class: "pl-det pl-mal" }, `No se puede abrir: ${txt(p.error)}`) : null,
      h("div", { class: "pl-botones" },
        abrible(p) ? boton("Abrir", () => abrir(p.id), { foco: `abrir-${p.id}`, etiqueta: `Abrir ${nombre}` }) : null,
        abrible(p) ? botonEspacio(p) : null,
        abrible(p) ? botonFijar(`p-${p.id}`) : null,
        nueva && abrible(p) ? boton("Actualizar", actualizar, { foco: `act-${p.id}`, etiqueta: `Actualizar ${nombre}` }) : null,
        carpeta && abrible(p) ? boton("Publicar", () => { prepararPublicacion(p.id, false); if (window.SBT) SBT.nav(); }, { foco: `pub-${p.id}`, etiqueta: `Publicar ${nombre}` }) : null,
        boton("Quitar", () => { S.quitando = p.id; S.borrarDatos = false; S.errores.delete(clave); pintar(); }, { foco: `quitar-${p.id}`, etiqueta: `Quitar ${nombre}` })),
      abajo);
  }

  function botonFijar(vista) {
    const si = fijada(vista);
    return h("button", { class: `btn pl-pin${si ? " on" : ""}`, type: "button", "data-foco": `pin-${vista}`, "aria-pressed": String(si), onclick: () => fijar(vista) },
      trazo("M5 2h4M5.6 2v3.6L3.8 8h6.4L8.4 5.6V2M7 8v4"), si ? "Fijado" : "Fijar");
  }
  // Los que trae la Bandeja: no se instalan ni se quitan, se apagan. Encender o apagar recarga la página.
  function encender(p) {
    const clave = `s:${p.id}`;
    S.ocupado.add(clave); S.errores.delete(clave);
    pintar();
    pedir("/api/plugins/de-serie", { id: p.id, activo: !p.activo }).then(() => location.reload())
      .catch((e) => { S.errores.set(clave, motivo(e)); S.ocupado.delete(clave); pintar(); });
  }
  function filaDeSerie(p) {
    const clave = `s:${p.id}`, nombre = txt(p.nombre, 40);
    return h("li", { class: "pl-item", "data-id": p.id },
      h("div", { class: "pl-fila" }, icono(null, p.imagen), h("div", { class: "pl-txt" }, h("b", {}, nombre), h("span", {}, txt(p.descripcion, 140)), h("small", {}, [p.privado ? "Privado" : "Viene con Scroll Builder", p.activo ? "" : /*tr*/"apagado", p.privado ? "" : instalaciones(p.id)].filter(Boolean).join(" · "))), botonFavorito(p.id, nombre)),
      S.errores.has(clave) ? h("p", { class: "pl-det pl-mal", role: "alert" }, S.errores.get(clave)) : null,
      h("div", { class: "pl-botones" },
        p.activo ? [boton("Abrir", () => abrirVista(p.id), { foco: `abrir-${p.id}`, etiqueta: `Abrir ${nombre}` }), botonFijar(p.id)] : null,
        boton(p.activo ? "Apagar" : "Encender", () => encender(p), { foco: `enc-${p.id}`, no: S.ocupado.has(clave), etiqueta: `${p.activo ? "Apagar" : "Encender"} ${nombre}` })));
  }

  function instalados() {
    if (!S.lista) return [S.errorLista ? fallo(S.errorLista, cargarLista) : h("div", { class: "loading", role: "status" }, "Cargando tus plugins…")];
    const t = REPO.test(S.q.trim()) ? "" : S.q.trim().toLowerCase();
    const serie = S.deSerie.filter((p) => !t || `${p.nombre} ${p.descripcion}`.toLowerCase().includes(t));
    const lista = S.lista.filter((p) => !t || `${p.nombre} ${p.descripcion} ${p.autor}`.toLowerCase().includes(t));
    const filas = primeroFavoritos([...serie.map((p) => ({ clave: p.id, fila: () => filaDeSerie(p) })),
      ...lista.map((p) => ({ clave: claveDe(p), fila: () => filaInstalado(p) }))], (x) => x.clave);
    if (filas.length) return [h("ul", { class: "pl-lista" }, filas.map((x) => x.fila()))];
    if (!S.lista.length && !S.deSerie.length) return [h("p", { class: "pl-vacio" }, "Todavía no tienes ningún plugin. Busca uno en Descubrir o crea el tuyo.")];
    return [h("p", { class: "pl-vacio" }, "Ningún plugin coincide con lo que buscas.")];
  }

  function irTab(tab) {
    S.tab = tab; S.abierta = ""; S.quitando = "";
    if (tab === "instalados") buscarNuevas();
    else if (!S.catalogo && !S.errorCat) cargarCatalogo();
    pintar();
  }
  function pintarPestanas() {
    const una = (id, nombre, n) => h("button", { class: "pl-tab", type: "button", role: "tab", "data-foco": `tab-${id}`, "aria-selected": String(S.tab === id), onclick: () => irTab(id),
      onkeydown: (ev) => {
        if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
        ev.preventDefault(); irTab(id === "descubrir" ? "instalados" : "descubrir");
        const otra = pestanas.querySelector('[aria-selected="true"]'); if (otra) otra.focus();
      } }, nombre, n === undefined ? null : h("span", { class: "pl-n" }, String(n)));
    poner(pestanas, una("descubrir", "Descubrir"), una("instalados", "Instalados", S.lista ? S.lista.length + S.deSerie.length : undefined));
  }
  function pintar() {
    const activo = document.activeElement, foco = activo && nodo.contains(activo) ? activo.getAttribute("data-foco") : null;
    cabeza.hidden = !!S.publicar;
    pintarPestanas();
    crear.classList.toggle("pri", !S.abierta && !S.quitando);
    if (S.publicar) poner(cuerpo, h("div", { class: "pl-publicar" }, panelPublicar().flat()));
    else poner(cuerpo, ...[avisoEstrellas(), S.tab === "descubrir" ? descubrir() : instalados()].flat());
    if (foco) {
      const otro = [...nodo.querySelectorAll("[data-foco]")].find((x) => x.getAttribute("data-foco") === foco && !x.disabled);
      if (otro) otro.focus({ preventScroll: true });
    }
  }

  function entrar() {
    if (S.tab === "descubrir") cargarRecomendados();
    cargarCifras();
    cargarEstrellas();
    if (S.tab === "descubrir" && !S.cargandoCat && (!S.catalogo || Date.now() - S.cuandoCat > 600000)) cargarCatalogo();
    else if (S.tab === "instalados") buscarNuevas();
    if (Date.now() - S.cuandoLista > 2000) cargarLista();
    pintar();
  }

  // --- un plugin abierto -----------------------------------------------------------------------------
  // El marco no comparte nada con la Bandeja (origen propio, sin cookie, sin red): solo habla por mensajes, y cada
  // llamada la comprueba el núcleo. El plugin es el del marco que manda el mensaje, nunca el que diga el mensaje.
  const METODOS = new Set(["tareas.leer", "datos.leer", "datos.entregas", "datos.guardar", "datos.medios", "chat.proponer", "gastos.leer", "redes.ver", "avisos.programar"]);
  const DE_LA_WEB = new Set(["datos.medio", "datos.descargar", "chat.contexto", "enlaces.proponer", "medios.subir", "redes.conectar", "redes.publicar", "redes.cifras"]); // no llegan a /llamar
  const MEDIO = /^[a-z0-9][a-z0-9_-]{0,79}\.[a-z0-9]{3,4}$/;
  let vivo = null; // {id, firma, nodo, oir, marco}

  // Claro u oscuro con la app: el plugin abierto cambia sin recargar, así no se pierde lo que tenga a medias.
  const temaActual = () => (getComputedStyle(document.documentElement).colorScheme.includes("dark") ? "oscuro" : "claro");
  function avisarTema() {
    if (vivo && vivo.marco.contentWindow) vivo.marco.contentWindow.postMessage({ bandeja: 1, aviso: "tema", tema: temaActual() }, "*");
  }
  if (window.matchMedia) matchMedia("(prefers-color-scheme:dark)").addEventListener("change", avisarTema);
  new MutationObserver(avisarTema).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  function cerrarMarco() {
    if (!vivo) return;
    window.removeEventListener("message", vivo.oir);
    vivo = null;
  }
  // Cada petición de una pantalla abierta lleva el sello del origen que se abrió, puesto aquí y no por el plugin. Si en
  // su id hay ahora otro, el núcleo contesta 409 «sustituido» y la lista nueva vuelve a cargar la pantalla.
  const rutaDe = (p, resto) => `/api/plugins/${p.id}/${resto}${resto.includes("?") ? "&" : "?"}sello=${encodeURIComponent(txt(p.sello, 32))}`;
  const siSustituido = (codigo) => { if (codigo === "sustituido") recargarLista(); };

  // Un vídeo o una imagen del plugin: lo pide la web (el marco no tiene red) y se lo pasa entero.
  async function traerMedio(p, nombre) {
    if (typeof nombre !== "string" || !MEDIO.test(nombre)) throw new Error("nombre_no_valido");
    const r = await fetch(rutaDe(p, `medios/${nombre}`), { credentials: "same-origin" });
    if (r.status === 409) { siSustituido("sustituido"); throw new Error("sustituido"); }
    if (!r.ok) throw new Error(r.status === 404 ? "no_existe" : "error");
    return r.blob();
  }

  // Lo que la persona ha elegido dentro del plugin. El marco no tiene red: la subida la hace la web, con su sesión.
  const SUBIDA_MAX = 40 * 1024 * 1024;
  async function subirMedio(p, nombre, fichero) {
    if (!permitido(p, "medios.subir")) throw new Error("sin_permiso");
    if (typeof nombre !== "string" || !MEDIO.test(nombre)) throw new Error("nombre_no_valido");
    if (!(fichero instanceof Blob) || !fichero.size) throw new Error("fichero_no_valido");
    if (fichero.size > SUBIDA_MAX) throw new Error("demasiado_grande");
    try { return await api(rutaDe(p, `medios/${nombre}`), { metodo: "POST", bruto: fichero, errorPropio: true }); } catch (e) { siSustituido(e.body && e.body.error); throw new Error((e.body && e.body.error) || (e.status ? "error" : "sin_conexion")); }
  }

  // Leer cifras no saca nada: no hay hoja, va directo al núcleo, que comprueba el permiso y la red.
  async function leerCifras(p, args) {
    if (!permitido(p, "redes.publicar")) throw new Error("sin_permiso");
    const cuerpo = { red: args.red, cuenta: args.cuenta, ids: args.ids };
    try { return await api(rutaDe(p, "redes/cifras"), { metodo: "POST", cuerpo, errorPropio: true }); } catch (e) { siSustituido(e.body && e.body.error); throw new Error((e.body && e.body.detalle) || (e.status ? "error" : "sin_conexion")); }
  }

  // Conectar una red y publicar los enseña la Bandeja por encima del plugin (redes.js), que solo recibe cómo acabó.
  let cargaRedes = null, redesHasta = 0;
  function conRedes() {
    if (window.SBRedes) return Promise.resolve(window.SBRedes);
    if (!cargaRedes) cargaRedes = new Promise((ok, ko) => {
      const el = h("script", { src: "/ext/integraciones/redes.js" });
      el.addEventListener("load", () => (window.SBRedes ? ok(window.SBRedes) : ko(new Error("error"))));
      el.addEventListener("error", () => { cargaRedes = null; el.remove(); ko(new Error("sin_conexion")); });
      document.head.append(el);
    });
    return cargaRedes;
  }
  async function enRedes(p, metodo, args) {
    if (!permitido(p, "redes.publicar")) throw new Error("sin_permiso");
    if (!(p.redes || []).includes(args.red)) throw new Error("red_no_declarada");
    const R = await conRedes();
    // Una hoja a la vez, y al cerrarla el plugin no la puede reabrir al instante.
    if (R.abierta() || Date.now() < redesHasta) throw new Error(/*id*/"ocupado");
    if (!vivo || vivo.id !== p.id) throw new Error(/*id*/"cerrado");
    try {
      if (metodo === "redes.conectar") return { cuentas: await R.conectar(args.red) };
      const e = await R.publicar(p.id, args, p.sello);
      siSustituido(e.error);
      return { estado: e.estado, url: e.url || null, cuando: e.cuando || null };
    } finally { redesHasta = Date.now() + 1000; }
  }

  // --- el chat acoplado -------------------------------------------------------------------------------
  // Un campo de la Bandeja bajo el marco. El plugin solo pone «Sobre: …» y la pista: el texto lo escribe y lo envía la
  // persona, y lo que el plugin añade es exactamente lo que se lee en esa etiqueta.
  const permitido = (p, cual) => (p.permisos || []).some((x) => (typeof x === "string" ? x : x && x.id) === cual);
  const conChat = (p) => permitido(p, "chat.acoplado");
  // Un enlace solo se abre desde la barra de la Bandeja, con la dirección a la vista: el plugin no puede abrirlo.
  function urlSegura(v) {
    try {
      const u = new URL(String(v));
      return u.protocol === "https:" && !u.username && !u.password && u.href.length <= 300 ? u : null;
    } catch (_) { return null; }
  }
  const limpio = (v, max) => (typeof v === "string" ? v.replace(/[\p{C}\p{Zl}\p{Zp}\s\p{Default_Ignorable_Code_Point}\u2800]+/gu, " ").trim().slice(0, max) : "");
  const memoria = {
    leer(id) { try { return JSON.parse(localStorage.getItem(`sb-acoplado-${id}`)) || {}; } catch (_) { return {}; } },
    guardar(id, x) { try { localStorage.setItem(`sb-acoplado-${id}`, JSON.stringify(x)); } catch (_) { /* sin sitio: solo se olvida */ } },
  };
  // Lo del chat va atado al id y a quién lo ocupa (`p.de`): otro plugin con ese id empieza de cero, y volver al de antes lo recupera.
  const suChat = (p) => `${p.id}@${p.de}`;
  // Lo apuntado antes solo por id pasa al que hay ahora en él; sin nadie en el id se olvida (la conversación sigue en Chat).
  function atarChats(lista) {
    try {
      for (const k of Object.keys(localStorage)) {
        const m = /^sb-acoplado-([^@/]+)(\/[^@]*)?$/.exec(k);
        if (!m) continue;
        const p = lista.find((x) => x.id === m[1]), suya = p && `sb-acoplado-${suChat(p)}${m[2] || ""}`;
        if (suya && localStorage.getItem(suya) === null) localStorage.setItem(suya, localStorage.getItem(k));
        localStorage.removeItem(k);
      }
    } catch (_) { /* sin almacén no hay nada que atar */ }
  }
  const borradores = new Map(); // clave del chat -> lo que estaba a medias
  // Con un dictado aún vivo, el chat de ese plugin es el mismo al recargarlo o al volver a él: su texto se escribirá ahí.
  const acoplados = new Map(); // suChat(p) -> el último que se montó
  const PISTA = "Pide un cambio…", EN_CURSO = new Set(["queued", "running"]);
  function crearAcoplado(p, avisar, marco) {
    // Un plugin con varios asuntos (p. ej. marcas) pone un `hilo` por cada uno: conversación, proyecto y borrador propios.
    let clave = suChat(p), m = memoria.leer(clave), hay = null, pide = "", pendiente = null;
    const fallidos = new Set(); // hilos cuyo envío falló mientras se miraba otro
    let sobre = "", enviando = false, reloj = 0, visto = "", fallos = 0, pasos = 0;
    // Lo que pone el plugin (la etiqueta o un borrador) hay que poder leerlo antes de enviarlo: «Enviar» espera un momento.
    // Tras un envío no admite borradores hasta que se vuelve a tocar el plugin: un doble toque no manda uno suyo.
    let quieto = 0, enviadoA = 0, suyo = "", deEl = false;
    const calma = () => { quieto = Date.now() + 1000; ajustar(); setTimeout(ajustar, 1050); };
    const tocado = () => { if (!nodoA.isConnected) window.removeEventListener("blur", tocado); else if (document.activeElement === marco) enviadoA = 0; };
    window.addEventListener("blur", tocado);
    const chip = h("span", { class: "pl-ac-sobre", hidden: true });
    const campo = h("textarea", { class: "pl-ac-campo", rows: "1", maxlength: "3500", placeholder: PISTA, "aria-label": "Mensaje para Claude" });
    const voz = window.SBN.dictado(campo, () => m.sesion, { suelto: true }); // el mismo micro que el chat
    voz.caja.classList.add("en-pildora");
    const enviar = h("button", { class: "pl-ac-enviar", type: "submit", "aria-label": "Enviar", disabled: true }, trazo("M7 11.5v-9M3.2 6.2L7 2.4l3.8 3.8"));
    const proyecto = h("select", { class: "pl-ac-proy", "aria-label": "Proyecto donde trabaja Claude", title: "Proyecto donde trabaja Claude" });
    const punto = h("span", { class: "pl-ac-punto", "aria-hidden": "true" }), dice = h("div", { class: "pl-ac-dice", role: "status" });
    const abrirla = h("button", { class: "btn sm", type: "button", onclick: () => BandejaExt.abrirSesion(m.sesion) }, "Conversación ›");
    const otra = h("button", { class: "btn sm", type: "button", title: "Empezar otra conversación", onclick: () => { delete m.sesion; memoria.guardar(clave, m); clearTimeout(reloj); pintarEstado(null); campo.focus(); } }, "Nueva");
    const estado = h("div", { class: "pl-ac-estado", hidden: true }, punto, dice, abrirla, otra);
    const nodoA = h("form", { class: "pl-ac" }, estado, h("div", { class: "pl-ac-caja" }, h("div", { class: "pl-ac-cab" }, chip, proyecto), h("div", { class: "pl-ac-fila" }, voz.caja, enviar)));

    // Mientras quede texto del plugin, el campo crece lo que haga falta: no puede llevar nada fuera de la vista.
    const tope = () => (deEl ? Math.round(innerHeight * 0.6) : 120);
    const ajustar = () => { if (!campo.value.trim()) deEl = false; campo.style.maxHeight = `${tope()}px`; campo.style.height = "auto"; campo.style.height = `${Math.min(campo.scrollHeight, tope())}px`; enviar.disabled = enviando || Date.now() < quieto || (!campo.value.trim() && !voz.activo()); };
    // Dictando se puede enviar aunque el campo siga vacío: con una voz de nube el texto llega al parar.
    new MutationObserver(() => ajustar()).observe(voz.caja, { attributes: true, attributeFilter: ["data-voz"] });
    const pintarEstado = (x) => {
      estado.hidden = !x;
      if (!x) return;
      estado.dataset.e = x.e; dice.textContent = x.texto;
      abrirla.hidden = !m.sesion; otra.hidden = !m.sesion || x.e === "va";
    };
    const ultimoTexto = (t) => { const ts = (t.steps || []).filter((s) => s && s.type === "text" && s.text); return ts.length ? limpio(ts[ts.length - 1].text.replace(/[*`#]+/g, ""), 400) : ""; };
    async function mirarla() {
      clearTimeout(reloj);
      const sesion = m.sesion;
      if (!sesion || !nodoA.isConnected) return;
      let sigue = true;
      try {
        const r = await pedir(`/api/sesiones/${encodeURIComponent(sesion)}/mensajes?limite=1`);
        if (m.sesion !== sesion) return;
        fallos = 0;
        const t = ((r && r.mensajes) || []).slice(-1)[0];
        if (!t) { pintarEstado(null); return; }
        const va = EN_CURSO.has(t.status), texto = ultimoTexto(t);
        // Cada paso puede traer una entrega: el plugin la enseña sin esperar al final.
        if (va && (t.steps || []).length !== pasos) { pasos = (t.steps || []).length; avisar(); }
        if (va) pintarEstado({ e: "va", texto: texto || "Claude está en ello…" });
        else if (t.status === "stopped") pintarEstado({ e: "mal", texto: "Se paró antes de terminar." });
        else pintarEstado(t.status === "failed" ? { e: "mal", texto: "No ha podido terminar. Ábrela para ver qué ha pasado." } : { e: "ok", texto: texto || "Hecho." });
        if (visto === "va" && !va) avisar(); // ha terminado: el plugin vuelve a leer lo suyo
        visto = va ? "va" : "fin"; sigue = va;
      } catch (e) {
        if (m.sesion !== sesion) return;
        if (e && e.status === 404) { delete m.sesion; memoria.guardar(clave, m); pintarEstado(null); return; }
        if (++fallos > 5) { pintarEstado({ e: "mal", texto: "No llega el ordenador. Ábrela para ver cómo va." }); return; }
      }
      if (sigue) reloj = setTimeout(mirarla, document.hidden ? 15000 : 3000);
    }
    let esperaVoz = false; // el aviso de que el dictado llegará luego se quita al llegar
    async function mandar() {
      if (enviando || Date.now() < quieto) return;
      if (voz.activo()) { // enviar dictando: para, espera a lo último que se oyó y envía
        const antes = sobre;
        let completo = true;
        enviando = true; ajustar();
        try { completo = await voz.acabar(); } finally { enviando = false; ajustar(); }
        if (!completo) { esperaVoz = true; pintarEstado({ e: "mal", texto: "Tu dictado está guardado y se escribirá solo en cuanto se pueda. Envía entonces." }); return; }
        if (sobre !== antes) { pintarEstado({ e: "mal", texto: "No se ha enviado: ha cambiado de qué trata. Míralo y envía." }); return; }
      }
      const escrito = campo.value.trim();
      if (!escrito) return;
      esperaVoz = false;
      const texto = sobre ? `Sobre: ${sobre} (lo indica el plugin «${txt(p.nombre, 40)}»)\n\n${escrito}` : escrito; // la etiqueta se ve entera
      const suya = clave, mm = m, scope = proyecto.value; // si se cambia de hilo a medias, la respuesta es del que envió
      enviando = true; ajustar();
      pintarEstado({ e: "va", texto: "Enviando…" });
      try {
        if (mm.sesion) await pedir(`/api/sesiones/${encodeURIComponent(mm.sesion)}/mensajes`, { texto });
        else {
          const r = await pedir("/api/sesiones", { texto, scope, ...(ESP && ESP.activo && ESP.activo.id === p.id ? { espacio: p.id, espacio_origen: p.de } : {}) });
          mm.sesion = r.session.id; mm.scope = scope; memoria.guardar(suya, mm);
        }
        borradores.delete(suya); enviadoA = Date.now();
        if (suya !== clave) return;
        m = mm;
        campo.value = ""; suyo = ""; pasos = 0; visto = "va";
        pintarEstado({ e: "va", texto: "Claude está en ello…" });
        reloj = setTimeout(mirarla, 1200);
      } catch (e) { if (suya !== clave) { borradores.set(suya, escrito); fallidos.add(suya); } else pintarEstado({ e: "mal", texto: `No se ha enviado. ${motivo(e)}` }); } finally { enviando = false; ajustar(); }
    }
    nodoA.addEventListener("submit", (e) => { e.preventDefault(); mandar(); });
    campo.addEventListener("input", () => { borradores.set(clave, campo.value); ajustar(); });
    campo.addEventListener("sb-dictado-fin", () => { if (esperaVoz && !voz.vivo()) { esperaVoz = false; pintarEstado(null); mirarla(); } ajustar(); });
    campo.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !estrecho) { e.preventDefault(); mandar(); } });
    // Cambiar de proyecto es empezar otra conversación: la de antes sigue en Chat.
    proyecto.addEventListener("change", () => { m.scope = proyecto.value; delete m.sesion; memoria.guardar(clave, m); clearTimeout(reloj); pintarEstado(null); });
    // El que se eligió la última vez en este hilo; si no, el que pide el plugin; si no, el primero. Siempre a la vista.
    const elegir = () => {
      if (!hay) return;
      const vale = (v) => hay.some((s) => s.id === v);
      proyecto.value = m.scope !== undefined && (m.scope === "" || vale(m.scope)) ? m.scope : vale(pide) ? pide : hay.length ? hay[0].id : "";
    };
    const cambiarHilo = (nueva) => {
      // Solo se guarda lo que ha escrito la persona: un borrador del plugin no espera escondido en otro hilo.
      clearTimeout(reloj); if (campo.value === suyo) borradores.delete(clave); else borradores.set(clave, campo.value);
      clave = nueva; m = memoria.leer(clave); visto = ""; pasos = 0; fallos = 0; suyo = "";
      campo.value = borradores.get(clave) || ""; deEl = !!campo.value;
      const fallo = fallidos.delete(clave);
      elegir(); pintarEstado(fallo ? { e: "mal", texto: "No se envió. Tu mensaje sigue aquí." } : null); calma();
      if (!fallo) mirarla(); // si no, el «Hecho.» del mensaje anterior taparía el aviso
    };
    pedir("/api/scopes").then((l) => {
      hay = (Array.isArray(l) ? l : []).filter((s) => s && typeof s.id === "string" && !s.sinCarpeta);
      poner(proyecto, ...hay.map((s) => h("option", { value: s.id }, txt(s.name || s.id, 40))), h("option", { value: "" }, "Sin proyecto"));
      elegir(); calma();
    }).catch(() => poner(proyecto, h("option", { value: "" }, "Sin proyecto")));
    campo.value = borradores.get(clave) || ""; deEl = !!campo.value;
    requestAnimationFrame(() => { ajustar(); mirarla(); });
    window.SBN.sobreCuadro(nodoA); // la tira de lo que espera al PC no tapa este cuadro
    // Con la persona escribiendo o dictando aquí, nada cambia de hilo bajo sus dedos: se hace cuando acaba.
    const ocupado = () => nodoA.contains(document.activeElement) || voz.vivo();
    let espera = 0;
    const retomar = () => {
      clearTimeout(espera);
      if (!pendiente || !nodoA.isConnected) return;
      if (!ocupado()) acoplado.contexto(pendiente); else if (voz.vivo()) espera = setTimeout(retomar, 500);
    };
    nodoA.addEventListener("focusout", () => setTimeout(retomar));
    const acoplado = {
      nodo: nodoA,
      vivo: () => voz.vivo(),
      // Pasa a la pantalla recién cargada: el marco es otro y el cuadro, el mismo.
      atar(nuevoP, nuevoAvisar, nuevoMarco) {
        p = nuevoP; avisar = nuevoAvisar; marco = nuevoMarco; pendiente = null;
        window.addEventListener("blur", tocado);
        window.SBN.sobreCuadro(nodoA);
        requestAnimationFrame(() => { ajustar(); mirarla(); });
      },
      contexto(c) {
        if (c.hilo !== undefined && !(typeof c.hilo === "string" && /^[a-z0-9][a-z0-9-]{0,39}$/.test(c.hilo))) return null;
        const nueva = c.hilo ? `${suChat(p)}/${c.hilo}` : suChat(p);
        pendiente = null;
        if (nueva !== clave) {
          if (ocupado()) { pendiente = { ...c, borrador: "" }; retomar(); return { borrador: false }; }
          pide = typeof c.proyecto === "string" ? c.proyecto : "";
          cambiarHilo(nueva);
        }
        const nuevo = limpio(c.sobre, 120);
        if (nuevo !== sobre) { sobre = nuevo; chip.textContent = sobre ? `Sobre: ${sobre}` : ""; chip.hidden = !sobre; calma(); }
        campo.placeholder = limpio(c.pista, 60) || PISTA;
        // Un borrador del plugin solo entra en un campo vacío (o con otro borrador suyo sin tocar) que nadie está usando.
        const b = limpio(c.borrador, 500);
        const libre = (!campo.value.trim() || campo.value === suyo) && document.activeElement !== campo && !voz.vivo() && Date.now() - enviadoA > 10000;
        if (!libre || (!b && !suyo)) return { borrador: false };
        campo.value = suyo = b; deEl = !!b; calma();
        if (campo.scrollHeight > campo.clientHeight + 1) { campo.value = suyo = ""; ajustar(); } // ni así cabe: no entra
        borradores.delete(clave);
        return { borrador: !!campo.value };
      },
    };
    return acoplado;
  }

  function crearMarco(id) {
    const p = porId(id);
    const caja = h("div", { class: "pl-abierto" });
    if (!p || !abrible(p)) { caja.append(h("p", { class: "pl-vacio" }, "Este plugin ya no está disponible.")); return caja; }
    const tema = temaActual();
    const marco = h("iframe", { sandbox: "allow-scripts", referrerpolicy: "no-referrer", title: txt(p.nombre, 40),
      src: rutaDe(p, `marco?tema=${tema}`) });
    let cargas = 0, enVuelo = 0, propuesto = "";
    const avisarCambio = () => { if (marco.isConnected && marco.contentWindow) marco.contentWindow.postMessage({ bandeja: 1, aviso: "cambio" }, "*"); };
    let acoplado = null;
    if (conChat(p)) {
      acoplado = acoplados.get(suChat(p));
      if (acoplado && acoplado.vivo()) acoplado.atar(p, avisarCambio, marco);
      else acoplados.set(suChat(p), (acoplado = crearAcoplado(p, avisarCambio, marco)));
    }
    const verMensaje = h("button", { class: "btn sm pl-mensaje", type: "button", hidden: true, title: "Lo lees en el chat y lo envías tú",
      onclick: () => { if (!propuesto) return; cerrarMarco(); BandejaExt.borrador(propuesto); } }, "Ver mensaje");
    const hueco = h("span", { class: "pl-aviso", role: "status" }, verMensaje);
    // Una sola cosa a la vez: la última que ha pedido el plugin. Recién puesta no responde, para que no cambie bajo el dedo.
    let ofrecidoA = 0, avisado = false;
    // Con «Ha cambiado» puesto ya no se ofrece nada más: lo taparía y no volvería.
    const ofrecer = (nodoO) => { if (avisado) return; ofrecidoA = Date.now(); poner(hueco, nodoO); };
    // Un enlace o un fichero propuesto se va al usarlo o al minuto: si no, se quedaría junto a otra cosa.
    const ofrecerUnRato = (nodoO) => {
      ofrecer(nodoO);
      nodoO.addEventListener("click", () => setTimeout(() => nodoO.remove(), 0));
      setTimeout(() => nodoO.remove(), 60000);
    };
    hueco.addEventListener("click", (e) => { if (Date.now() - ofrecidoA < 800) { e.preventDefault(); e.stopPropagation(); } }, true);
    const oir = (ev) => {
      if (!vivo || vivo.oir !== oir) return;
      if (!marco.isConnected) { cerrarMarco(); return; }
      if (ev.source !== marco.contentWindow) return;
      const d = ev.data;
      if (d && d.bandeja === 1 && d.escrito === true) { vivo.escrito = true; return; }
      if (!d || d.bandeja !== 1 || !Number.isInteger(d.n)) return;
      const contestar = (x) => { if (marco.isConnected && marco.contentWindow) marco.contentWindow.postMessage(Object.assign({ bandeja: 1, n: d.n }, x), "*"); };
      if (!METODOS.has(d.metodo) && !DE_LA_WEB.has(d.metodo)) { contestar({ error: "metodo_desconocido" }); return; }
      if (enVuelo >= 8) { contestar({ error: "demasiadas_peticiones" }); return; }
      const args = d.args && typeof d.args === "object" ? d.args : {};
      let peso = Infinity;
      try { peso = JSON.stringify(args).length; } catch (_) { /* no va en JSON */ }
      if (peso > 300000) { contestar({ error: "demasiado_grande" }); return; }
      if (d.metodo === "chat.contexto") {
        const r = acoplado && acoplado.contexto(args);
        contestar(!acoplado ? { error: "sin_permiso" } : r ? { resultado: r } : { error: "hilo_no_valido" });
        return;
      }
      // Con «Ha cambiado» puesto no se ofrece nada: se le dice, para que no cuente que está arriba.
      const noCabe = () => avisado && (contestar({ error: "ha_cambiado" }), true);
      if (d.metodo === "enlaces.proponer") {
        if (noCabe()) return;
        const u = permitido(p, "enlaces.proponer") ? urlSegura(args.url) : null;
        if (!u) { contestar({ error: "enlace_no_valido" }); return; }
        const resto = `${u.pathname === "/" ? "" : u.pathname}${u.search}${u.hash}`; // el dominio, siempre entero
        ofrecerUnRato(h("a", { class: "btn sm pl-mensaje", href: u.href, target: "_blank", rel: "noopener noreferrer", title: u.href }, `Abrir ${u.host}${resto.length > 30 ? `${resto.slice(0, 29)}…` : resto} ↗`));
        contestar({ resultado: true });
        return;
      }
      if (d.metodo === "datos.descargar") {
        if (noCabe()) return;
        if (typeof args.nombre !== "string" || !MEDIO.test(args.nombre)) { contestar({ error: "nombre_no_valido" }); return; }
        // Si el plugin ya es otro, la descarga falla (409) y al pulsar se vuelve a mirar la lista.
        ofrecerUnRato(h("a", { class: "btn sm pl-mensaje", href: rutaDe(p, `medios/${args.nombre}`), download: args.nombre, onclick: () => { recargarLista(); } }, `Guardar ${args.nombre.length > 30 ? `${args.nombre.slice(0, 29)}…` : args.nombre}`));
        contestar({ resultado: true });
        return;
      }
      enVuelo++;
      if (d.metodo === "datos.medio") {
        traerMedio(p, args.nombre).then((b) => contestar({ resultado: b })).catch((e) => contestar({ error: e.message })).finally(() => { enVuelo--; });
        return;
      }
      if (d.metodo === "medios.subir") {
        subirMedio(p, args.nombre, args.fichero).then((m) => contestar({ resultado: m })).catch((e) => contestar({ error: e.message })).finally(() => { enVuelo--; });
        return;
      }
      if (d.metodo === "redes.cifras") {
        leerCifras(p, args).then((r) => contestar({ resultado: r })).catch((e) => contestar({ error: e.message })).finally(() => { enVuelo--; });
        return;
      }
      if (d.metodo === "redes.conectar" || d.metodo === "redes.publicar") {
        enRedes(p, d.metodo, args).then((r) => contestar({ resultado: r })).catch((e) => contestar({ error: e.message })).finally(() => { enVuelo--; });
        return;
      }
      pedir(rutaDe(p, "llamar"), { metodo: d.metodo, args }).then((r) => {
        const res = r ? r.resultado : null;
        if (d.metodo !== "chat.proponer") { contestar({ resultado: res }); return; }
        if (!vivo || vivo.oir !== oir || !marco.isConnected) return; // ya se salió del plugin
        const texto = res && typeof res.texto === "string" ? res.texto : args.texto;
        if (typeof texto !== "string" || !texto.trim() || texto.length > 4000) { contestar({ error: "texto_no_valido" }); return; }
        if (noCabe()) return;
        contestar({ resultado: res });
        // El plugin no abre el chat: si lo hiciera, «Enviar» saldría bajo el cursor de quien está pulsando dentro. El
        // mensaje espera en la barra de la Bandeja, donde el plugin no llega, y lo abre la persona.
        if (propuesto === texto && verMensaje.isConnected && !verMensaje.hidden) return; // el mismo: no vuelve a esperar
        propuesto = texto;
        verMensaje.hidden = false; ofrecer(verMensaje);
      }).catch((e) => { contestar({ error: (e.body && e.body.error) || "error" }); siSustituido(e.body && e.body.error); }).finally(() => { enVuelo--; });
    };
    // Un marco que cambia de página ya no es el plugin que se abrió: se corta.
    marco.addEventListener("load", () => {
      // El tema pudo cambiar mientras cargaba; y la lista, ser vieja: el marco no sabe decir que le han contestado 409.
      if (++cargas < 2) { avisarTema(); recargarLista(); return; }
      cerrarMarco();
      poner(caja, fallo("Este plugin ha intentado cambiar de página y se ha cerrado.", rehacer));
    });
    const rehacer = () => { const nuevo = crearMarco(id); caja.replaceWith(nuevo); };
    cerrarMarco();
    window.addEventListener("message", oir);
    caja.setAttribute("data-vivo", "");
    const suyo = ESP && ESP.activo && ESP.activo.id === id; // en su espacio, la franja habla de la herramienta, no del plugin
    caja.append(h("div", { class: "pl-barra" },
      h("span", {}, suyo ? txt(p.nombre, 40) : p.autor && !/^(An[oó]nimo|Anonymous)$/.test(p.autor) ? `Plugin de ${txt(p.autor, 60)}` : "Plugin"), // el de la plantilla no es nadie
      hueco,
      h("button", { class: "btn sm", type: "button", onclick: rehacer }, "Recargar"),
      suyo ? h("button", { class: "btn sm", type: "button", "data-act": "espaciosalir" }, "Volver a Scroll Builder")
        : h("button", { class: "btn sm", type: "button", onclick: () => { S.tab = "instalados"; S.publicar = null; if (window.SBT) SBT.setView("plugins", { origen: "interno", flota: !!document.querySelector(".app.flota") }); } }, "Gestionar")), marco, acoplado ? acoplado.nodo : "");
    const avisar = () => {
      if (avisado) return;
      ofrecer(h("span", { class: "pl-cambiado" }, "Ha cambiado: copia lo que tengas a medias y pulsa «Recargar»."));
      avisado = true;
    };
    vivo = { id, firma: firma(p), nodo: caja, oir, marco, avisar };
    return caja;
  }
  function rehacerMarco() {
    const { id, nodo: viejo } = vivo;
    if (viejo.isConnected) viejo.replaceWith(crearMarco(id));
    else cerrarMarco();
  }
  function montarPlugin(id, donde) { if (donde) donde.replaceWith(crearMarco(id)); }

  // --- avisos que un plugin programó ----------------------------------------------------------------
  // Una sola banda encima de cualquier pantalla (el chat, un montón, el visor), que no se va sola: enseña el más
  // antiguo y cuántos quedan. Con Scroll Builder cerrado los da el push.
  const VISTOS = "sb.avisos-vistos";
  const vistos = () => { try { const v = JSON.parse(localStorage.getItem(VISTOS)); return Array.isArray(v) ? v : []; } catch (_) { return []; } };
  const banda = h("div", { class: "pl-avisos", role: "alert" });
  let cola = [], pintado = "";
  function pintarAviso() {
    const ya = new Set(vistos()); // lo atendido en otra pestaña tampoco vuelve
    cola = cola.filter((a) => !ya.has(a.clave) && sana({ id: a.plugin }));
    const a = cola[0], mas = cola.length - 1;
    if (!a) { banda.remove(); pintado = ""; return; }
    if (pintado === `${a.clave} ${mas}` && banda.isConnected) return; // repintar lo mismo quitaría el foco y repetiría el anuncio
    pintado = `${a.clave} ${mas}`;
    banda.replaceChildren(h("div", { class: "pl-avisado", "data-aviso": a.clave },
      h("div", { class: "pl-txt" },
        h("small", {}, h("span", {}, txt(a.nombre, 40)), mas ? h("span", { class: "pl-mas" }, ` · ${cuenta(mas, /*tr*/"aviso más", /*tr*/"avisos más")}`) : null),
        h("b", {}, txt(a.texto, 120))),
      h("div", { class: "pl-av-botones" },
        boton("Abrir", () => { darPorVisto(a.clave); despejar(() => abrir(a.plugin)); }),
        boton("Entendido", () => darPorVisto(a.clave), { pri: true }))));
    if (!banda.isConnected) document.body.append(banda);
  }
  function darPorVisto(clave) {
    try { localStorage.setItem(VISTOS, JSON.stringify([...vistos(), clave].slice(-100))); } catch (_) { /* sin almacén: se quita igual */ }
    cola = cola.filter((a) => a.clave !== clave);
    pintarAviso();
  }
  // «Abrir» con algo a pantalla completa encima: se cierra antes por su propio botón, que deshace su entrada del historial.
  function despejar(luego, quedan = 3) {
    const x = document.querySelector(".vis-full .vis-cerrar") || document.querySelector(".pq-hoja .ph-x") || document.querySelector(".cj-juego .cj-x");
    if (!x || !quedan) return luego();
    let hecho = false;
    const sigue = () => { if (hecho) return; hecho = true; window.removeEventListener("popstate", sigue); setTimeout(() => despejar(luego, quedan - 1), 50); };
    window.addEventListener("popstate", sigue);
    setTimeout(sigue, 500);
    x.click();
  }
  function mirarAvisos() {
    if (!(S.lista || []).some((p) => permitido(p, "avisos.programar"))) return;
    pedir("/api/plugins/avisos").then((r) => {
      const ya = new Set(cola.map((a) => a.clave));
      cola.push(...((r && r.avisos) || []).filter((a) => !ya.has(a.clave)));
      pintarAviso();
    }).catch(() => null); // sin PC no hay aviso que enseñar: se vuelve a mirar
  }
  setInterval(mirarAvisos, 10000);
  window.addEventListener("focus", mirarAvisos);

  BandejaExt.vista("plugins", { nivel: () => (S.publicar ? `publicar:${S.publicar.id}` : null), ponerNivel(p) { if (!p && S.publicar) cerrarPublicar(); }, montar(donde) { if (S.publicar && S.publicar.hecho) S.publicar = null; donde.replaceWith(nodo); entrar(); }, refrescar() { if (S.tab === "descubrir") entrar(); else cargarLista(); } });
  BandejaExt.alCambiarVista(() => {
    const v = window.SBT && SBT.vista();
    if (vivo && v !== `p-${vivo.id}`) cerrarMarco();
    if (Date.now() - S.cuandoLista > 5000) cargarLista();
  });
  window.addEventListener("focus", () => cargarLista());
  setInterval(() => { if (!document.hidden && Date.now() - S.cuandoLista > 25000) cargarLista(); }, 30000);
  BandejaExt.esperar(cargarLista().then(mirarAvisos)); // antes de dar la web por lista: un plugin fijado sigue ahí al recargar
})();
