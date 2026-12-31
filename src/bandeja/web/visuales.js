"use strict";
// Visuales que Claude enseña al usuario: la tarjeta del hilo para `mcp__bandeja__mostrar`
// (imagen, vídeo, PDF, HTML o enlace) y su vista a pantalla completa, que se cierra con atrás.
// Título y nota los escribe Claude: van con textContent. El HTML va en un iframe con
// sandbox="allow-scripts" (sin allow-same-origin) y el núcleo lo sirve con su propia CSP en
// `sandbox`: corre en un origen opaco, sin la cookie ni la API de la bandeja. Solo se pintan
// enlaces http(s) y rutas de /api/visuales con un id del almacén.
(function () {
  const { h, poner } = window.SBN;

  const ETIQUETA = { imagen: "Imagen", video: "Vídeo", pdf: "PDF", html: "HTML", url: "Enlace" };
  const ID = /^[0-9a-f]{32}$/;
  const web = (u) => /^https?:\/\/[^\s]+$/i.test(String(u || ""));
  // `src`: lo que no está en el almacén de visuales (un adjunto del chat, o su vista previa mientras sube).
  const SRC = /^(blob:|\/api\/adjuntos\/|\/api\/proyecto-nuevo\/web)/;
  const ruta = (v, vista) => (SRC.test(String(v.src || "")) ? v.src : !ID.test(String(v.id || "")) ? null : vista ? `/api/visuales/${v.id}/vista` : `/api/visuales/${v.id}`);
  // Día o noche de los HTML: "" (como venga), "claro" u "oscuro". Se elige una vez y vale para todos; lo aplica
  // el guion que hoja.py añade a cada uno, porque aquí no se puede entrar en su marco.
  const CLAVE_TEMA = "sb-tema-html";
  const vale = (t) => (t === "claro" || t === "oscuro" ? t : "");
  let tema = "";
  try { tema = vale(localStorage.getItem(CLAVE_TEMA)); } catch (_) { /* sin almacenamiento */ }
  // `v=2`: el navegador guarda una semana los HTML, y los de antes no traen el guion.
  const rutaHtml = (v) => (ID.test(String(v.id || "")) && !v.src ? `${ruta(v)}?v=2${tema ? `#sbtema=${tema}` : ""}` : ruta(v));
  function ponerTema(t) {
    tema = vale(t);
    try { if (tema) localStorage.setItem(CLAVE_TEMA, tema); else localStorage.removeItem(CLAVE_TEMA); } catch (_) { /* sin almacenamiento */ }
    for (const f of document.querySelectorAll("iframe[data-visual]")) delete f.dataset.auto;
    for (const f of document.querySelectorAll("iframe[data-visual]")) f.contentWindow.postMessage({ sbPon: tema }, "*");
  }
  // Un marco que cargó después de elegir (los de más abajo cargan tarde) aún trae el de antes: se le dice.
  window.addEventListener("message", (ev) => {
    const t = ev.data && vale(ev.data.sbTema);
    if (!t || t === tema) return;
    for (const f of document.querySelectorAll("iframe[data-visual]")) {
      if (f.contentWindow !== ev.source) continue;
      if (!tema) { // en automático vale lo que diga, salvo que cargara con una elección ya quitada: se le dice una vez
        if (f.dataset.auto || !String(f.getAttribute("src")).includes("#sbtema=")) continue;
        f.dataset.auto = "1";
      }
      f.contentWindow.postMessage({ sbPon: tema }, "*");
    }
  });
  // Lo que se puede pintar: un fichero del almacén o un enlace web.
  const valido = (v) => !!v && (v.clase === "url" ? web(v.url) : !!ETIQUETA[v.clase] && !!ruta(v));
  const host = (u) => { try { return new URL(u).host; } catch (_) { return String(u); } };
  const quieto = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  // Un «recorrido» (un proceso entero con sus capturas) es un HTML, pero su tarjeta no lo pinta en un marco: enseña la
  // tira de las primeras capturas numeradas y un botón que lo abre entero.
  const esRecorrido = (v) => !!(v && v.clase === "html" && v.recorrido && Array.isArray(v.recorrido.capturas));
  function recorrido(v, ver) {
    const r = v.recorrido;
    const ids = r.capturas.filter((x) => ID.test(String(x)));
    const abre = ver || (() => abrir({ ...v }));
    const pasos = ids.map((id, k) => {
      const img = h("img", { src: `/api/visuales/${id}`, alt: "", loading: "lazy", decoding: "async", draggable: "false" });
      const paso = h("span", { class: "rec-paso" }, img, h("b", {}, String(k + 1)));
      img.addEventListener("load", () => { if (img.naturalWidth > img.naturalHeight) paso.classList.add("apaisada"); });
      return paso;
    });
    const n = Number(r.pasos) || ids.length, m = Number(r.partes) || 1;
    return h("div", { class: "rec-caja" },
      h("button", { class: `rec-tira${n > ids.length ? " hay-mas" : ""}`, type: "button", "aria-label": `Ver el recorrido: ${v.titulo || ""}`, onclick: abre }, pasos),
      h("p", { class: "rec-cuenta" }, `${n} ${n === 1 ? "paso" : "pasos"} · ${m} ${m === 1 ? "parte" : "partes"}`),
      h("button", { class: "btn pri rec-ver", type: "button", onclick: abre }, "Ver el recorrido"));
  }

  // De dónde sale una imagen: el usuario juzga distinto lo que hay (captura) que lo que podría
  // haber (generada por un modelo, dibujo). El texto lo pone el núcleo, no el modelo que enseña.
  const ORIGEN = { generada: "Generada", captura: "Captura", dibujo: "Dibujo" };
  const DETALLE = { generada: "modelo de imagen", captura: "de un programa", dibujo: "hecho con código" };
  const corto = (m) => String(m || "").split("/").pop();
  function sello(v) {
    if (!v || !ORIGEN[v.origen]) return null;
    const detalle = v.origen === "generada" && v.modelo ? corto(v.modelo) : DETALLE[v.origen];
    return h("span", { class: "vis-sello", "data-origen": v.origen, title: v.origen === "generada" ? "Generada con un modelo de imagen: no es una captura de nada real" : v.origen === "captura" ? "Captura de pantalla de un programa o una web real" : "Boceto, diagrama o render hecho con código" },
      h("b", {}, ORIGEN[v.origen]), h("span", { class: "vis-det" }, ` · ${detalle}`));
  }

  // Los tres botones del veredicto sobre una imagen: «Esta» (sigue desde ella), «Ajustar…» (con qué
  // cambiar) y «Descartar». `juzgar(v, tipo, comentario)` lo da quien pinta la tarjeta y devuelve una
  // promesa; `ya` es el veredicto que ya se dio (al recargar). Un solo veredicto por imagen.
  const VEREDICTO = { esta: "Esta", ajustar: "Ajustar", descartar: "Descartar" };
  const AJUSTES = new Map(); // «Qué cambiarías» a medias de cada imagen: la tarjeta se rehace al repintar
  function juicio(v, o) {
    if (!o || !o.juzgar || (v.clase !== "imagen" && !o.cualquiera) || !ID.test(String(v.id || ""))) return null;
    const caja = h("div", { class: "vis-juicio" });
    const hecho = (tipo, texto) => poner(caja, h("p", { class: "vis-juicio-hecho", "data-tipo": tipo },
      tipo === "ya" ? h("b", {}, "Ya tenía veredicto")
        : [h("b", {}, `Tu veredicto: ${VEREDICTO[tipo] || tipo}`), texto ? ` · ${texto}` : tipo === "ajustar" ? " · enviado a la conversación" : /*tr*/" · registrado"]));
    const ya = o.ya ? o.ya(v.id) : null;
    if (ya) { hecho(ya, ""); return caja; }
    const error = h("p", { class: "vis-juicio-error", role: "alert", hidden: true });
    const enviar = async (tipo, comentario, botones) => {
      error.hidden = true;
      botones.forEach((b) => { b.disabled = true; });
      try { await o.juzgar(v, tipo, comentario); AJUSTES.delete(v.id); hecho(tipo, comentario); }
      catch (e) {
        botones.forEach((b) => { b.disabled = false; });
        if (e && e.status === 409) { hecho("ya", ""); return; }
        error.textContent = (e && e.message) || "No se pudo enviar."; error.hidden = false;
      }
    };
    const campo = h("input", { type: "text", class: "vis-juicio-campo", "data-borrador": "", placeholder: "Qué cambiarías", "aria-label": "Qué cambiarías de esta imagen", hidden: true });
    const mandar = h("button", { class: "btn sm pri", type: "button", hidden: true }, "Enviar ajuste");
    const esta = h("button", { class: "btn sm pri", type: "button" }, "Esta");
    const ajustar = h("button", { class: "btn sm", type: "button", "aria-expanded": "false" }, "Ajustar…");
    const descartar = h("button", { class: "btn sm", type: "button" }, "Descartar");
    const todos = [esta, ajustar, descartar, mandar, campo];
    esta.addEventListener("click", () => enviar("esta", "", todos));
    descartar.addEventListener("click", () => enviar("descartar", "", todos));
    const abrirAjuste = () => {
      campo.hidden = mandar.hidden = false;
      ajustar.setAttribute("aria-expanded", "true");
    };
    ajustar.addEventListener("click", () => { abrirAjuste(); campo.focus(); });
    campo.addEventListener("input", () => { if (campo.value) AJUSTES.set(v.id, campo.value); else AJUSTES.delete(v.id); });
    if (AJUSTES.has(v.id)) { campo.value = AJUSTES.get(v.id); abrirAjuste(); }
    const aEnviar = () => { const t = campo.value.trim(); if (!t) { campo.focus(); return; } enviar("ajustar", t, todos); };
    mandar.addEventListener("click", aEnviar);
    campo.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); aEnviar(); } });
    caja.append(h("div", { class: "vis-juicio-botones" }, esta, ajustar, descartar), h("div", { class: "vis-juicio-ajuste" }, campo, mandar), error);
    return caja;
  }

  // Un PDF se abre en el visor del navegador, que vuelve a pedir el archivo por su cuenta y sin la cookie de
  // sesión (`SameSite=Strict`): daba «sin sesión». Se abre con un enlace firmado del núcleo (unas horas, solo
  // ese PDF). La pestaña se abre ya, dentro del clic (si no, el móvil la bloquea), y se lleva allí al llegar.
  function abrirPdf(ev, v) {
    if (ev.button || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return; // clic normal; el resto, como un enlace
    const w = window.open("", "_blank");
    if (!w) return; // sin ventana nueva, el enlace de siempre
    ev.preventDefault();
    try { w.opener = null; } catch (_) { /* ya aislada */ }
    const ir = (u) => w.location.replace(u);
    fetch(`/api/visuales/${v.id}/enlace`, { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d) => ir(typeof d.url === "string" && d.url.startsWith(ruta(v)) ? d.url : ruta(v)))
      .catch(() => ir(ruta(v)));
  }

  function aparte(v, texto, pri) {
    const href = v.clase === "url" ? v.url : v.clase === "html" ? rutaHtml(v) : ruta(v);
    return h("a", { class: `btn sm${pri ? " pri" : ""}`, href, target: "_blank", rel: "noopener noreferrer", onclick: v.clase === "pdf" ? (ev) => abrirPdf(ev, v) : null }, texto);
  }

  // Bajar el fichero. Lo del almacén, con su nombre; un adjunto del chat ya trae el suyo.
  function descargar(v) {
    if (v.clase === "url" || v.aislada) return null;
    const propio = v.src ? v.src : `${ruta(v)}?descargar=1`;
    return h("a", { class: "vis-flota vis-bajar", href: propio, download: v.nombre || v.titulo || "", "aria-label": "Descargar", title: "Descargar" }, trazo(/*id*/"M12 4v11M7 10.5l5 5 5-5M5 20h14"));
  }

  // Un HTML puede avisar de lo que mide (`postMessage({sbAltura})`, como la tarjeta del Rumbo) y su
  // marco se ajusta (entre 160 y 900 px) en vez de esconder la mitad. Solo se atiende al mensaje de ese marco.
  function ajustarAltura(f) {
    let puesto = false; // el marco se crea antes de pintarse: solo se da por quitado tras haber estado
    let alto = 0, firma = 0; // `sbFirma`: lo que mide la firma que añade hoja.py, que el HTML no cuenta
    const oir = (ev) => {
      if (f.isConnected) puesto = true;
      else if (puesto) { window.removeEventListener("message", oir); return; }
      if (!f.isConnected || ev.source !== f.contentWindow || !ev.data) return;
      if (Number.isFinite(ev.data.sbFirma)) firma = Math.min(200, Math.max(0, ev.data.sbFirma));
      else if (Number.isFinite(ev.data.sbAltura)) alto = ev.data.sbAltura;
      else return;
      if (alto) f.style.height = `${Math.min(900, Math.max(160, Math.round(alto + firma)))}px`;
    };
    window.addEventListener("message", oir);
  }

  // El medio, tal cual: en la tarjeta (`grande` falso) o a pantalla completa.
  function medio(v, grande) {
    const src = ruta(v);
    if (v.clase === "imagen") return h("img", { src, alt: v.titulo || "", loading: grande ? null : "lazy", decoding: "async" });
    if (v.clase === "video") return h("video", { src, controls: true, playsinline: true, preload: "metadata" });
    // Que el HTML navegue su marco a otra web (una página falsa de «vuelve a entrar») lo corta el
    // `frame-src 'self'` de la CSP de la bandeja (app.py), no este iframe.
    if (v.clase === "html") {
      // `aislada`: la página web de una marca, sin scripts siquiera.
      const f = h("iframe", { src: rutaHtml(v), "data-visual": "", sandbox: v.aislada ? "" : "allow-scripts", title: v.titulo || "HTML", loading: grande ? null : "lazy", referrerpolicy: "no-referrer" });
      if (!grande) ajustarAltura(f);
      return f;
    }
    if (v.clase === "pdf") {
      if (grande) return hojas(v);
      return v.vista ? h("img", { src: ruta(v, true), alt: `Primera página de ${v.titulo || "el PDF"}`, loading: "lazy", decoding: "async" })
        : h("span", { class: "vis-doc" }, h("b", {}, "PDF"), h("small", {}, v.nombre || ""));
    }
    return null;
  }

  // Un PDF entero: sus páginas en columna, cada una como imagen (los móviles no pintan un PDF dentro de la web).
  // Cada página guarda su sitio desde el principio y solo se piden las que se ven y sus vecinas.
  // `el.listas(a, b)`: las páginas de la `a` a la `b` están a la vista. `el.tops`: dónde empieza cada una.
  const HUECO_HOJAS = 10, HOJAS_LEJOS = 8;
  function hojas(v) {
    const el = h("div", { class: "vis-hojas" }, h("span", { class: "vis-espera" }, "Abriendo el PDF…"));
    const base = `/api/visuales/${v.id}`;
    let marcos = [];
    el.tops = [];
    el.medir = () => { el.tops = marcos.map((m) => m.offsetTop); };
    el.listas = (a, b) => marcos.forEach((m, k) => {
      const img = m.firstElementChild;
      if (k >= a - 1 && k <= b + 1) {
        if (!img) {
          const nueva = h("img", { src: `${base}/pagina/${k + 1}`, alt: `Página ${k + 1}`, draggable: "false", decoding: "async" });
          nueva.addEventListener("error", () => poner(m, h("span", { class: "vis-error" }, `No se pudo pintar la página ${k + 1}.`)));
          m.append(nueva);
        }
      } else if (img && (k < a - HOJAS_LEJOS || k > b + HOJAS_LEJOS)) poner(m); // un PDF largo no llena la memoria del móvil
    });
    fetch(`${base}/paginas`, { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d) => {
        marcos = d.paginas.map(([w, a]) => h("div", { class: "vis-hoja", style: `aspect-ratio:${Number(w)} / ${Number(a)}` }));
        const faltan = d.total - marcos.length;
        poner(el, marcos, faltan > 0 ? h("p", { class: "vis-espera" }, `Hay ${faltan} páginas más: usa «Abrir aparte».`) : null);
        el.style.gap = `${HUECO_HOJAS}px`;
        el.dataset.listo = "1";
        if (el.alListo) el.alListo();
      })
      .catch(() => { poner(el, h("span", { class: "vis-error" }, "No se pudo abrir aquí. Prueba con «Abrir aparte».")); });
    return el;
  }

  // La portada de un PDF se confunde con una imagen suelta: una píldora dice que es un PDF y que se abre entero.
  // Sin vista previa no hace falta: la placa ya dice «PDF» y la píldora taparía el nombre.
  const senalPdf = (v, corta) => (v.clase === "pdf" && v.vista ? h("span", { class: "vis-pdf" }, h("b", {}, "PDF"), corta ? null : " · Toca para verlo entero") : null);
  const verEnGrande = (v) => `Ver en grande${v.clase === "pdf" ? " el PDF" : ""}: ${v.titulo || ""}`;

  // `inicio`: lo que se sabe al llegar la llamada (clase, título y nota); `listo(v)` lo pinta al
  // llegar el resultado (con el id del almacén) y `fallo(texto)` cuenta por qué no se ve.
  function tarjeta(inicio, opciones) {
    const o = opciones || {};
    const marco = h("div", { class: "vis-marco" }, h("span", { class: "vis-espera" }, "Preparando…"));
    const nota = h("p", { class: "vis-nota", hidden: !inicio.nota }, inicio.nota || "");
    const acts = h("div", { class: "vis-acts" });
    const titulo = h("b", { class: "vis-t", title: o.corto ? inicio.titulo || "" : null }, o.corto || inicio.titulo || "");
    const sellos = h("span", { class: "vis-sellos" }, o.compacta ? null : sello(inicio));
    // `compacta`: la miniatura de una tira, sin etiqueta, sellos, nota, botones ni valoración; todo eso va en el visor.
    const etiqueta = h("span", { class: "vis-et" }, `Claude te enseña · ${ETIQUETA[inicio.clase] || "Visual"}`);
    const cab = h("figcaption", { class: "vis-cab" }, o.compacta ? null : etiqueta, o.compacta ? null : sellos, titulo);
    const el = h("figure", { class: `vis${o.compacta ? " compacta" : ""}${o.entra && !quieto() ? " entra" : ""}`, "data-clase": inicio.clase || "", "data-estado": "preparando" },
      cab, marco, o.compacta ? null : nota, o.compacta ? null : acts);
    const c = { el, hecho: false };
    c.fallo = (texto) => {
      c.hecho = true;
      el.dataset.estado = "fallo";
      poner(marco, h("span", { class: "vis-error" }, texto || "No se pudo mostrar."));
      poner(acts);
    };
    // Una extensión puede dar un valorador (`BandejaExt.valorador`): su sello va en la esquina de
    // la tarjeta y su tira se abre dentro de la misma tarjeta, sobre su línea de suelo. Sin extensión,
    // no se pinta nada.
    function valorar(v) {
      if (c.valorador || !window.SBN || !window.SBN.valorador) return;
      c.valorador = window.SBN.valorador({
        que: { tipo: "visual", id: v.id, url: v.clase === "url" ? v.url : null },
        titulo: v.titulo || "", clase: v.clase, autor: v.autor, pide: v.pideNota,
      });
      if (!c.valorador) return;
      cab.append(c.valorador.sello, c.valorador.lineas);
      el.append(c.valorador.tira);
    }
    c.listo = (v) => {
      if (!valido(v)) { c.fallo("No se pudo mostrar."); return; }
      c.hecho = true;
      el.dataset.estado = "listo";
      // `o.grupo` + `o.k`: las hermanas de un mismo carrusel (el chat); cada una ocupa su sitio al llegar y el visor pasa entre las que ya están.
      if (o.grupo && v.clase === "imagen") o.grupo[o.k] = v;
      titulo.textContent = o.corto || v.titulo || "";
      nota.textContent = v.nota || "";
      nota.hidden = !v.nota;
      if (o.compacta) { miniatura(v); return; }
      poner(sellos, sello(v));
      valorar(v);
      const comentar = o.comentar ? h("button", { class: "btn sm", type: "button", onclick: () => o.comentar(v.titulo || "") }, "Comentar") : null;
      if (v.clase === "url") {
        poner(marco, h("a", { class: "vis-enlace", href: v.url, target: "_blank", rel: "noopener noreferrer" },
          h("b", {}, host(v.url)), h("small", {}, v.url)));
        poner(acts, aparte(v, "Abrir", true), comentar);
        return;
      }
      if (esRecorrido(v)) {
        etiqueta.textContent = `Claude te enseña · Recorrido`;
        el.dataset.clase = "recorrido";
        poner(marco, recorrido(v, () => abrir(v, o)));
        poner(acts, aparte(v, "Abrir aparte"), comentar);
        return;
      }
      const m = medio(v, false);
      m.addEventListener("error", () => c.fallo("No se pudo cargar (¿se borró del PC?)."));
      // Una imagen o un PDF se abren al tocarlos; un vídeo o un HTML se usan en la tarjeta.
      const ver = () => abrir(v, o.grupo ? { ...o, lista: o.grupo.filter(Boolean) } : o);
      poner(marco, v.clase === "imagen" || v.clase === "pdf" ? h("button", { class: "vis-medio", type: "button", "aria-label": verEnGrande(v), onclick: ver }, m, senalPdf(v)) : m);
      poner(acts, h("button", { class: "btn sm pri", type: "button", onclick: ver }, "Ver en grande"), aparte(v, "Abrir aparte"), comentar);
      const j = juicio(v, o);
      if (j) el.append(j);
    };
    // La miniatura de la tira: la pieza entera abre el visor en su sitio de la lista. Un HTML o un vídeo
    // van como placa o primer fotograma, no en vivo: un iframe de 100 px no se lee y se queda con el
    // deslizamiento de la tira.
    function miniatura(v) {
      const abre = () => abrir(v, { ...o, lista: o.lista, i: o.i });
      let m;
      if (v.clase === "imagen" || v.clase === "pdf") m = medio(v, false);
      else if (esRecorrido(v) && ID.test(String(v.recorrido.capturas[0]))) m = h("img", { src: `/api/visuales/${v.recorrido.capturas[0]}`, alt: v.titulo || "", loading: "lazy", decoding: "async" });
      else if (v.clase === "video") m = h("video", { src: ruta(v), muted: true, playsinline: true, preload: "metadata" });
      else m = h("span", { class: "vis-doc" }, h("b", {}, ETIQUETA[v.clase] || "Visual"));
      if (m.addEventListener) m.addEventListener("error", () => c.fallo("No se pudo cargar (¿se borró del PC?)."));
      poner(marco, h("button", { class: "vis-medio", type: "button", "aria-label": verEnGrande(v), onclick: abre }, m, senalPdf(v, true)));
    }
    return c;
  }

  // --- pantalla completa: deja su entrada en el historial y atrás la cierra ---

  let abierta = null; // { el, empujada, vuelta }
  function tecla(ev) {
    if (abierta && ev.key === "Tab") abierta.conTeclado(); // con el teclado, los botones no se esconden
    if (ev.key === "Escape") { if (!abierta || !abierta.cerrarInfo()) cerrar(false); }
    else if (abierta && abierta.mando.recorrer(ev)) ev.preventDefault();
    else if (abierta && abierta.paso && (ev.key === "ArrowLeft" || ev.key === "ArrowRight") && !ev.defaultPrevented) {
      // Las flechas son de quien las usa: las estrellas y la caja de opinión de la valoración, un vídeo, un campo.
      const f = document.activeElement;
      if (f && ((f.closest && f.closest(".vis-full-info")) || /^(INPUT|TEXTAREA|SELECT|VIDEO)$/.test(f.tagName || ""))) return;
      abierta.paso(ev.key === "ArrowRight" ? 1 : -1);
    }
  }

  function cerrar(desdeAtras) {
    if (!abierta) return;
    const a = abierta;
    abierta = null;
    a.el.remove();
    document.removeEventListener("keydown", tecla);
    if (a.empujada && !desdeAtras) history.go(a.ampliada ? -2 : -1); // la entrada del visor y, si la hay, la del zoom
    // El foco vuelve a la miniatura (o al botón) desde la que se abrió.
    // (con un retardo: «atrás» repinta la vista justo después y le quitaría el foco)
    // Solo si nadie más lo ha cogido (p. ej. «Comentar» lleva el foco al compositor: no se le quita).
    const volver = () => {
      const f = document.activeElement;
      if (f && f !== document.body) return;
      if (a.vuelta && a.vuelta.isConnected && a.vuelta.focus) a.vuelta.focus({ preventScroll: true });
    };
    volver();
    setTimeout(volver, 60);
  }

  // Los gestos del visor, como en la app de Fotos del móvil: pellizco y doble toque para ampliar (y arrastrar lo
  // ampliado), deslizar a un lado para pasar de visual, y arrastrar arriba o abajo (o juntar los dedos) para cerrar y
  // volver a lo de debajo. Un toque enseña o esconde los botones. Con ratón: clic y rueda amplían; clic fuera cierra.
  // Un PDF es lo mismo con una «imagen» más alta que la pantalla: el dedo (con inercia) y la rueda la recorren, Ctrl + rueda
  // amplía, y en el final seguir tirando hacia arriba cierra.
  // `v`: { cuerpo, pista, cab, el, fondo, img(), varios, paso(d), cerrar(dir), alTocar(), cerrarInfo(), alZoom(z), alAmpliar(), alMover(e, m) }.
  function gestos(v) {
    const Z = window.SBZ;
    const dedos = new Map();
    let e = { z: 1, x: 0, y: 0 }; // zoom y desplazamiento de la imagen que se ve
    let g = null; // el gesto en curso: { x0, y0, t, modo, vx, vy, ult }
    let toque = null; // { t, x, y, espera }: para distinguir un toque de dos
    const diapo = () => v.pista.firstElementChild; // la actual va primera en el DOM
    const medidas = () => {
      const img = v.img();
      if (img && img.dataset.listo) return { vw: v.cuerpo.clientWidth, vh: v.cuerpo.clientHeight, iw: img.offsetWidth, ih: img.offsetHeight, natural: 1, hojas: true };
      if (!img || !img.naturalWidth) return null;
      const vw = v.cuerpo.clientWidth, vh = v.cuerpo.clientHeight, k = Math.min(1, vw / img.naturalWidth, vh / img.naturalHeight);
      return { vw, vh, iw: img.naturalWidth * k, ih: img.naturalHeight * k, natural: 1 / k };
    };
    const centro = (x, y) => { const r = v.cuerpo.getBoundingClientRect(); return [x - r.left - r.width / 2, y - r.top - r.height / 2]; };
    function pintarZoom(suave) {
      const img = v.img();
      if (!img) return;
      img.style.transition = suave && !quieto() ? "transform .22s ease-out" : "none";
      img.style.transform = e.z === 1 && !e.x && !e.y ? "" : `translate(${e.x}px, ${e.y}px) scale(${e.z})`;
      v.cuerpo.classList.toggle("real", e.z > 1.01);
      v.alZoom(e.z);
      if (img.dataset.listo) v.alMover(e, medidas());
    }
    // La inercia: al soltar, el PDF sigue y se va frenando. Un toque lo para.
    let inercia = 0;
    const frenar = () => { if (!inercia) return false; cancelAnimationFrame(inercia); inercia = 0; return true; };
    function lanzar(vx, vy) {
      frenar();
      if (quieto() || Math.hypot(vx, vy) < 0.05) return;
      let t0 = performance.now();
      const sigue = (t) => {
        const m = medidas(), dt = Math.min(40, Math.max(0, t - t0));
        t0 = t;
        inercia = 0;
        if (!m || !v.el.isConnected) return;
        const n = Z.limitar({ z: e.z, x: e.x + vx * dt, y: e.y + vy * dt }, m.vw, m.vh, m.iw, m.ih);
        const parado = dt > 0 && n.x === e.x && n.y === e.y;
        e = n;
        pintarZoom(false);
        const k = Math.exp(-dt / 325);
        vx *= k; vy *= k;
        if (!parado && Math.hypot(vx, vy) > 0.02) inercia = requestAnimationFrame(sigue);
      };
      inercia = requestAnimationFrame(sigue);
    }
    // De vuelta al tamaño de la pantalla (atrás, con algo ampliado). Dice si había zoom que quitar.
    function ajustar() {
      const m = medidas();
      if (!m || e.z <= 1.01) return false;
      frenar();
      e = Z.alAjuste(e, 0, 0, m.vw, m.vh, m.iw, m.ih);
      pintarZoom(true);
      return true;
    }
    const asentar = () => { if (e.z > 1.01) v.alAmpliar(); };
    // Todo vuelve a su sitio (al pintar otra imagen, o al soltar sin llegar al umbral).
    function colocar(suave) {
      const t = suave && !quieto() ? "transform .22s ease-out" : "none";
      v.pista.style.transition = t; v.pista.style.transform = "";
      const d = diapo(); if (d) { d.style.transition = t; d.style.transform = ""; }
      v.fondo.style.transition = suave && !quieto() ? "opacity .22s ease-out" : "none"; v.fondo.style.opacity = "";
      v.el.classList.remove("arrastrando");
    }
    function reiniciar() {
      // Un toque a la espera de ser doble no vale para lo que viene: escondería los botones sobre un HTML.
      if (toque) { clearTimeout(toque.espera); toque = null; }
      frenar();
      e = { z: 1, x: 0, y: 0 }; g = null; dedos.clear(); colocar(false);
      const m = medidas();
      if (m && m.hojas) { v.img().medir(); e = Z.limitar({ z: 1, x: 0, y: Infinity }, m.vw, m.vh, m.iw, m.ih); } // por el principio
      pintarZoom(false);
    }
    // Al girar el móvil o cambiar la ventana, un PDF sigue por la página que se leía.
    function reajustar() {
      const m = medidas(), hojas = m && m.hojas ? v.img() : null;
      if (!hojas || !hojas.tops.length || !hojas.alto) { reiniciar(); return; }
      const antes = hojas.alto, y = antes / 2 - e.y / e.z; // el punto del PDF que estaba en el centro
      reiniciar();
      e = Z.limitar({ z: 1, x: 0, y: m.ih / 2 - (y * m.ih) / antes }, m.vw, m.vh, m.iw, m.ih);
      pintarZoom(false);
    }
    function ampliar(x, y) {
      const m = medidas(); if (!m) return;
      const [cx, cy] = centro(x, y);
      e = Z.dobleToque(e, cx, cy, m.vw, m.vh, m.iw, m.ih); pintarZoom(true); asentar();
    }
    // «Tamaño real»: un píxel de la imagen por píxel de pantalla (y de vuelta).
    function real() {
      const m = medidas(); if (!m) return;
      if (ajustar()) return;
      e = Z.zoomEn(e, m.natural > 1.05 ? m.natural : Z.ZOOM_DOBLE, 0, 0, m.vw, m.vh, m.iw, m.ih);
      pintarZoom(true); asentar();
    }
    function arrastrarCierre(dx, dy) {
      const d = diapo(); if (!d) return;
      v.el.classList.add("arrastrando");
      d.style.transition = "none";
      d.style.transform = `translate(${dx}px, ${dy}px) scale(${Z.escalaAlCerrar(dy)})`;
      v.fondo.style.transition = "none"; v.fondo.style.opacity = String(Z.fondoAlCerrar(dy));
    }
    function irse(dy) {
      const d = diapo();
      if (d && !quieto()) { d.style.transition = "transform .18s ease-in, opacity .18s"; d.style.transform = `translate(0, ${Math.sign(dy || 1) * window.innerHeight}px) scale(.7)`; d.style.opacity = "0"; }
      v.fondo.style.transition = "opacity .18s"; v.fondo.style.opacity = "0";
      v.cerrar(quieto() ? 0 : 180);
    }
    // Clic fuera de la imagen: se apaga donde está. El doble clic que la abrió no cuenta como «fuera».
    const nacido = performance.now();
    let saliendo = false;
    function salir() {
      if (performance.now() - nacido < 400) return;
      saliendo = true;
      v.el.classList.add("arrastrando");
      for (const x of [diapo(), v.fondo]) if (x) { x.style.transition = quieto() ? "none" : "opacity .14s"; x.style.opacity = "0"; }
      v.cerrar(350); // ya no se ve, pero recoge el segundo clic de un doble clic: no cae en lo de debajo
    }
    // Los controles de un vídeo (barra de abajo) son suyos: arrastrar ahí es moverse por el vídeo.
    const esControl = (ev) => ev.target.tagName === "VIDEO" && ev.clientY > ev.target.getBoundingClientRect().bottom - 64;
    function baja(ev, zona) {
      if (ev.pointerType === "mouse" && ev.button !== 0) return;
      if (saliendo || document.fullscreenElement || esControl(ev)) return;
      dedos.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      const parado = frenar(); // tocar un PDF en marcha solo lo para
      if (dedos.size === 2) { // pellizco: deja lo que hubiera a medias
        if (g && (g.modo === "x" || g.modo === "y")) colocar(false);
        const [p1, p2] = [...dedos.values()];
        g = { modo: "pellizco", z: e.z, crudo: e.z, d0: Math.max(1, Math.hypot(p1.x - p2.x, p1.y - p2.y)) };
        for (const id of dedos.keys()) capturar(zona, id);
        return;
      }
      if (dedos.size > 2) return;
      g = { x0: ev.clientX, y0: ev.clientY, t: ev.timeStamp, modo: null, vx: 0, vy: 0, ult: { x: ev.clientX, y: ev.clientY, t: ev.timeStamp }, tipo: ev.pointerType, zona, parado };
    }
    const capturar = (zona, id) => { try { zona.setPointerCapture(id); } catch (_) { /* el puntero ya no está */ } };
    function mueve(ev) {
      const d = dedos.get(ev.pointerId);
      if (!d || !g) return;
      const antes = { x: d.x, y: d.y };
      d.x = ev.clientX; d.y = ev.clientY;
      if (g.modo === "pellizco") {
        if (dedos.size < 2) return;
        const otro = [...dedos.entries()].find(([id]) => id !== ev.pointerId)[1];
        // Desde la distancia inicial, sin tope: juntar mucho los dedos desde el tamaño de pantalla cierra.
        g.crudo = g.z * Math.hypot(d.x - otro.x, d.y - otro.y) / g.d0;
        const m = medidas();
        if (m) {
          const [cx, cy] = centro((d.x + otro.x) / 2, (d.y + otro.y) / 2);
          const movido = { z: e.z, x: e.x + (d.x - antes.x) / 2, y: e.y + (d.y - antes.y) / 2 };
          const z = Math.max(Z.ZOOM_MIN, Math.min(Z.ZOOM_MAX, g.crudo));
          e = Z.zoomEn(movido, z / e.z, cx, cy, m.vw, m.vh, m.iw, m.ih);
          pintarZoom(false);
        }
        const medio = v.img() || (diapo() && diapo().firstElementChild);
        if (g.z <= 1.01 && g.crudo < 1 && medio) { const k = Math.max(0.6, g.crudo); medio.style.transform = `translate(${e.x * k}px, ${e.y * k}px) scale(${k})`; v.fondo.style.opacity = String(Math.max(0.3, g.crudo)); }
        return;
      }
      const dx = ev.clientX - g.x0, dy = ev.clientY - g.y0, dt = ev.timeStamp - g.ult.t;
      if (dt > 0) { g.vx = (ev.clientX - g.ult.x) / dt; g.vy = (ev.clientY - g.ult.y) / dt; g.ult = { x: ev.clientX, y: ev.clientY, t: ev.timeStamp }; }
      if (!g.modo) {
        if (Math.hypot(dx, dy) < 8) return;
        const m = medidas();
        // Ampliada: se mueve la imagen; en el borde, seguir tirando hacia fuera pasa a la siguiente.
        const alBorde = m && Math.abs(dx) > Math.abs(dy) && Math.abs(e.x - Math.sign(dx) * Math.max(0, (m.iw * e.z - m.vw) / 2)) < 1;
        if (e.z > 1.01 && !(alBorde && v.varios)) g.modo = "mover";
        else g.modo = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
        // Un PDF se recorre arrastrando; solo cierra desde su principio o su final, tirando hacia fuera.
        if (g.modo === "y" && m && m.hojas && g.zona === v.cuerpo && !Z.enExtremo(e, dy, m.vh, m.ih)) g.modo = "mover";
        capturar(g.zona, ev.pointerId);
      }
      if (g.modo === "mover") {
        const m = medidas(); if (!m) return;
        e = Z.limitar({ z: e.z, x: e.x + (d.x - antes.x), y: e.y + (d.y - antes.y) }, m.vw, m.vh, m.iw, m.ih);
        pintarZoom(false);
      } else if (g.modo === "x") {
        v.pista.style.transition = "none";
        v.pista.style.transform = `translateX(${v.varios ? dx : dx / 4}px)`; // solo una: cede un poco y vuelve
      } else arrastrarCierre(dx, dy);
    }
    function sube(ev) {
      if (!dedos.delete(ev.pointerId) || !g) return;
      const cancelado = ev.type === "pointercancel";
      if (g.modo === "pellizco") {
        if (dedos.size) return; // queda un dedo: el gesto acaba al levantarlo
        const cierra = !cancelado && g.z <= 1.01 && g.crudo < 0.75;
        g = null;
        if (cierra) { irse(1); return; }
        const medio = diapo() && diapo().firstElementChild;
        if (medio && !v.img()) medio.style.transform = "";
        colocar(true); pintarZoom(true); asentar();
        return;
      }
      const fin = g;
      g = null;
      const dx = ev.clientX - fin.x0, dy = ev.clientY - fin.y0;
      if (fin.modo === "x" || fin.modo === "y") {
        const eje = fin.modo, quePasa = cancelado ? null : Z.alSoltar(eje, eje === "x" ? dx : dy, eje === "x" ? fin.vx : fin.vy);
        if (quePasa === "cerrar") irse(dy);
        else if (quePasa && v.varios) pasar(quePasa === "siguiente" ? 1 : -1);
        else colocar(true);
        return;
      }
      if (fin.modo === "mover" && !cancelado && v.img() && v.img().dataset.listo && ev.timeStamp - fin.ult.t < 80) lanzar(fin.vx, fin.vy);
      if (fin.modo || cancelado || fin.parado || fin.zona !== v.cuerpo) return;
      if (v.cerrarInfo()) return; // con los detalles abiertos, tocar fuera de ellos solo los cierra
      // Un toque sin mover: con ratón amplía (y fuera de la imagen, cierra); con el dedo, uno enseña o esconde los botones y dos amplían.
      if (fin.tipo === "mouse") {
        if (ev.target.tagName === "IMG") ampliar(ev.clientX, ev.clientY);
        else if (!ev.target.closest("video, .vis-hojas, .vis-doc, .vis-error")) salir();
        return;
      }
      if (ev.target.tagName === "VIDEO") return;
      if (toque && ev.timeStamp - toque.t < 300 && Math.hypot(ev.clientX - toque.x, ev.clientY - toque.y) < 40) {
        clearTimeout(toque.espera); toque = null; ampliar(ev.clientX, ev.clientY); return;
      }
      toque = { t: ev.timeStamp, x: ev.clientX, y: ev.clientY, espera: setTimeout(() => { toque = null; v.alTocar(); }, 300) };
    }
    // La tira se desliza hasta la vecina y entonces se repinta centrada.
    function pasar(d) {
      if (quieto()) { v.paso(d); return; }
      v.pista.style.transition = "transform .2s ease-out";
      v.pista.style.transform = `translateX(${-d * 100}%)`;
      setTimeout(() => { if (v.el.isConnected) v.paso(d); }, 200);
    }
    for (const zona of [v.cuerpo, v.cab]) { // un HTML se queda con sus gestos: su franja de arriba es la que se arrastra para cerrar
      zona.addEventListener("pointerdown", (ev) => { if (zona === v.cab && ev.target.closest("button, a, input, textarea")) return; baja(ev, zona); });
      zona.addEventListener("pointermove", mueve);
      zona.addEventListener("pointerup", sube);
      zona.addEventListener("pointercancel", sube);
    }
    v.cuerpo.addEventListener("dragstart", (ev) => ev.preventDefault());
    // La rueda recorre un PDF. En el final hay que parar y volver a girar para salir: llegar con impulso no cierra.
    const rueda = { t: -Infinity, armada: false, suma: 0 };
    function girar(ev, m) {
      const px = ev.deltaMode === 1 ? 32 : ev.deltaMode === 2 ? m.vh : 1;
      const dx = ev.shiftKey && !ev.deltaX ? ev.deltaY : ev.deltaX, dy = ev.shiftKey && !ev.deltaX ? 0 : ev.deltaY;
      const pausa = ev.timeStamp - rueda.t;
      rueda.t = ev.timeStamp;
      frenar();
      const alFinal = e.z <= 1.01 && dy > 0 && Z.enExtremo(e, -1, m.vh, m.ih);
      if (!alFinal || pausa > 1500) rueda.suma = 0;
      if (pausa > 250) rueda.armada = alFinal;
      if (alFinal) {
        if (rueda.armada && (rueda.suma += dy * px) >= 200) { rueda.armada = false; irse(-1); }
        return;
      }
      rueda.armada = false;
      e = Z.limitar({ z: e.z, x: e.x - dx * px, y: e.y - dy * px }, m.vw, m.vh, m.iw, m.ih);
      pintarZoom(false);
    }
    v.cuerpo.addEventListener("wheel", (ev) => {
      const m = medidas(); if (!m) return;
      ev.preventDefault();
      if (m.hojas && !ev.ctrlKey) { girar(ev, m); return; }
      const [cx, cy] = centro(ev.clientX, ev.clientY);
      e = Z.zoomEn(e, Math.exp(-ev.deltaY * (ev.ctrlKey ? 0.012 : 0.002)), cx, cy, m.vw, m.vh, m.iw, m.ih);
      pintarZoom(false); asentar();
    }, { passive: false });
    // Las teclas de recorrer un PDF. Dice si la tecla era suya.
    function recorrer(ev) {
      const m = medidas(), f = document.activeElement;
      if (!m || !m.hojas || ev.ctrlKey || ev.metaKey || ev.altKey || (f && f.closest && f.closest(".vis-full-info, input, textarea"))) return false;
      const paso = { ArrowDown: -80, ArrowUp: 80, PageDown: -m.vh * 0.9, PageUp: m.vh * 0.9, Home: Infinity, End: -Infinity }[ev.key];
      if (!paso) return false;
      frenar();
      e = Z.limitar({ z: e.z, x: e.x, y: e.y + paso }, m.vw, m.vh, m.iw, m.ih);
      pintarZoom(false);
      return true;
    }
    // Lo que cuenta un HTML de los dedos que tiran de él (documento-gestos.js): es el mismo cierre que el de una imagen.
    function tirar(dy) { if (!saliendo && Number.isFinite(dy)) arrastrarCierre(0, dy); }
    function soltarTiron({ dy, v: vy, cancelado }) {
      if (!cancelado && Z.alSoltar("y", Number(dy) || 0, Number(vy) || 0) === "cerrar") irse(dy);
      else colocar(true);
    }
    return { reiniciar, reajustar, real, ajustar, recorrer, tirar, soltarTiron };
  }

  const VISIBLES_MS = 2500; // lo que tardan en irse los botones que flotan sobre la imagen
  function trazo(d, grosor) {
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    for (const [k, val] of Object.entries({ viewBox: "0 0 24 24", width: "20", height: "20", fill: "none", stroke: "currentColor", "stroke-width": String(grosor || 2), "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) svg.setAttribute(k, val);
    p.setAttribute("d", d);
    svg.append(p);
    return svg;
  }

  const cabe = (x) => valido(x) && x.clase !== "url" && (x.clase !== "pdf" || ID.test(String(x.id || "")));
  // `o.lista` + `o.i`: la tira de la que viene; el visor pasa de uno al siguiente sin cerrarse.
  function abrir(v0, opciones) {
    if (!cabe(v0)) return; // un enlace se abre en otra pestaña
    const o = opciones || {};
    const vuelta = document.activeElement;
    const heredada = !!(abierta && abierta.empujada), ampliadaAntes = !!(abierta && abierta.ampliada);
    cerrar(heredada); // sobre otro visor: se queda su entrada; history.back() es asíncrono y su popstate cerraría el nuevo
    const lista = (o.lista && o.lista.length ? o.lista : [v0]).filter(cabe);
    let i = Math.max(0, lista.indexOf(v0) >= 0 ? lista.indexOf(v0) : lista.findIndex((x) => x.id === v0.id));
    const varios = lista.length > 1;
    const x = h("button", { class: "vis-flota vis-cerrar", type: "button", "aria-label": "Cerrar", onclick: () => cerrar(false) }, trazo(/*id*/"M15 5l-7 7 7 7"));
    const selloSlot = h("span", { class: "vis-sellos" });
    const titulo = h("b", {});
    const nota = h("small", {});
    const cuenta = h("span", { class: "vis-cuenta", "aria-live": "polite" });
    const pista = h("div", { class: "vis-pista" });
    const pagina = h("span", { class: "vis-pagina", "aria-live": "polite", hidden: true });
    const opcion = h("span", { class: "vis-opcion", "aria-live": "polite", hidden: true }); // de qué opción de una pregunta es
    const cuerpo = h("div", { class: "vis-full-cuerpo" }, pista, pagina, opcion);
    const val = h("div", { class: "vis-full-val" });
    const real = h("button", { class: "btn sm vis-real", type: "button", "aria-pressed": "false" }, "Tamaño real");
    const aparteSlot = h("span", { class: "vis-full-aparte" });
    const comentarSlot = h("span", {});
    const ant = h("button", { class: "vis-flota vis-paso ant", type: "button", "aria-label": "Anterior", onclick: () => paso(-1) }, trazo(/*id*/"M15 5l-7 7 7 7"));
    const sig = h("button", { class: "vis-flota vis-paso sig", type: "button", "aria-label": "Siguiente", onclick: () => paso(1) }, trazo(/*id*/"M9 5l7 7-7 7"));
    const fondo = h("div", { class: "vis-full-fondo" });
    // Encima de la imagen solo flotan la ✕ y, si hay algo más que contar o hacer, «⋯» con los detalles.
    const bajarSlot = h("span", { class: "vis-slot" });
    const cabTitulo = h("b", { class: "vis-cab-t" }); // solo en un HTML, que lleva cabecera
    const luz = h("button", { class: "vis-flota vis-luz", type: "button", hidden: true, onclick: () => elegirTema(el.dataset.tema === "oscuro" ? "claro" : "oscuro") });
    const botonesTema = [["claro", "Día"], ["oscuro", "Noche"], ["", "Automático"]].map(([t, texto]) => [t, h("button", { class: "btn sm", type: "button", "data-t": t, onclick: () => elegirTema(t) }, texto)]);
    const temas = h("div", { class: "vis-temas", role: "group", "aria-label": "Aspecto del documento", hidden: true }, botonesTema.map(([, b]) => b));
    const mas = h("button", { class: "vis-flota vis-mas", type: "button", "aria-label": "Detalles", "aria-expanded": "false", onclick: () => { if (!cerrarInfo()) abrirInfo(); } }, trazo(/*id*/"M5 12h.01M12 12h.01M19 12h.01", 3.5));
    const info = h("div", { class: "vis-full-info", hidden: true },
      h("div", { class: "vis-full-t" }, selloSlot, titulo, nota),
      h("div", { class: "vis-full-acts" }, comentarSlot, aparteSlot, real), temas, val);
    // Si se pide tu valoración, los pulgares flotan también: valorar es un toque. Tras «no me gusta», el comentario va en los detalles.
    const votos = h("div", { class: "vis-votos" });
    votos.addEventListener("click", () => { const t = val.querySelector(".val-tira"); if (t && !t.hidden) abrirInfo(); });
    const cab = h("div", { class: "vis-full-cab" }, votos, cabTitulo, varios ? cuenta : null, luz, bajarSlot, mas, x);
    const el = h("div", { class: `vis-full${quieto() ? "" : " entra"}`, role: "dialog", "aria-modal": "true", "aria-label": "Visual" },
      fondo, cab, info,
      h("div", { class: "vis-full-mar" }, varios ? ant : null, cuerpo, varios ? sig : null));

    // Cómo se ve ahora el HTML (lo dice él mismo): la cabecera va a juego y el botón ofrece lo contrario.
    function pintarTema(t) {
      if (t) el.dataset.tema = t; else delete el.dataset.tema;
      const noche = t === "oscuro";
      luz.setAttribute("aria-label", noche ? "Pasar a modo día" : "Pasar a modo noche");
      luz.title = noche ? "Pasar a modo día" : "Pasar a modo noche";
      poner(luz, trazo(noche ? /*id*/"M12 8a4 4 0 100 8 4 4 0 000-8M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" : /*id*/"M20 14.5A8.5 8.5 0 019.5 4a8.5 8.5 0 1010.5 10.5z"));
      for (const [de, b] of botonesTema) b.setAttribute("aria-pressed", String(de === tema));
    }
    function elegirTema(t) { ponerTema(t); pintarTema(el.dataset.tema); } // la cabecera cambia cuando el documento contesta
    const oirTema = (ev) => {
      if (!el.isConnected) { window.removeEventListener("message", oirTema); return; }
      const f = pista.querySelector("iframe");
      if (!f || ev.source !== f.contentWindow || !ev.data) return;
      if (vale(ev.data.sbTema)) {
        f.contentWindow.postMessage({ sbVisor: 1 }, "*"); // a pantalla completa, tirar de él lo cierra
        luz.hidden = temas.hidden = false; pintarTema(ev.data.sbTema);
      } else if ("sbTirar" in ev.data) mando.tirar(ev.data.sbTirar);
      else if (ev.data.sbSoltar) mando.soltarTiron(ev.data.sbSoltar);
    };

    // Los botones se ven al abrir, al tocar o al mover el ratón, y se van solos para dejar la imagen entera.
    let reloj = 0, teclado = false, raton = "";
    // Un HTML o un vídeo se quedan los toques: ahí no habría cómo traerlos de vuelta.
    const fijos = () => teclado || !info.hidden || lista[i].clase === "html" || lista[i].clase === "video";
    function mostrar() {
      el.classList.remove("limpio");
      clearTimeout(reloj);
      reloj = setTimeout(() => {
        if (!el.isConnected || fijos()) return;
        if (window.matchMedia("(hover: hover)").matches && el.querySelector(".vis-flota:hover, .vis-votos:hover")) mostrar();
        else el.classList.add("limpio");
      }, VISIBLES_MS);
    }
    function alTocar() {
      if (el.classList.contains("limpio") || fijos()) mostrar();
      else { clearTimeout(reloj); el.classList.add("limpio"); }
    }
    function abrirInfo() { info.hidden = false; mas.setAttribute("aria-expanded", "true"); mostrar(); }
    // Dice si había detalles que cerrar.
    function cerrarInfo() {
      if (info.hidden) return false;
      const dentro = info.contains(document.activeElement);
      info.hidden = true;
      mas.setAttribute("aria-expanded", "false");
      if (dentro) mas.focus();
      mostrar();
      return true;
    }
    el.addEventListener("pointermove", (ev) => {
      const donde = `${ev.clientX},${ev.clientY}`; // un cambio de la página también lanza el evento, sin que el ratón se mueva
      if (ev.pointerType === "mouse" && donde !== raton) { raton = donde; mostrar(); }
    });
    el.addEventListener("pointerdown", () => { teclado = false; });
    el.addEventListener("focusin", mostrar);
    const vecino = (d) => lista[(i + d + lista.length) % lista.length];
    // Una diapositiva: la actual (`d` 0) con su medio; las vecinas solo adelantan la imagen (un vídeo o un HTML, al llegar).
    function diapo(d) {
      const v = vecino(d);
      const caja = h("div", { class: "vis-diapo", "data-clase": v.clase, "data-p": String(d), "aria-hidden": d ? "true" : null });
      if (d && v.clase !== "imagen") { caja.append(h("span", { class: "vis-doc" }, h("b", {}, ETIQUETA[v.clase] || "Visual"))); return caja; }
      const m = medio(v, true);
      if (v.clase === "imagen") {
        m.setAttribute("draggable", "false");
        m.addEventListener("error", () => { poner(caja, h("span", { class: "vis-error" }, "No se pudo cargar (¿se borró del PC?).")); if (!d) real.hidden = true; });
      } else if (v.clase === "pdf") m.alListo = () => { if (m.isConnected) { real.hidden = false; mando.reiniciar(); } };
      caja.append(m);
      return caja;
    }
    const mando = gestos({
      cuerpo, pista, cab, el, fondo, varios,
      img: () => { const m = pista.firstElementChild && pista.firstElementChild.firstElementChild; return m && (m.tagName === "IMG" || m.classList.contains("vis-hojas")) ? m : null; },
      paso: (d) => paso(d),
      alTocar, cerrarInfo,
      cerrar: (ms) => { setTimeout(() => { if (abierta && abierta.el === el) cerrar(false); }, ms); },
      alZoom: (z) => { const on = z > 1.01; real.setAttribute("aria-pressed", String(on)); real.textContent = on ? "Ajustar" : lista[i].clase === "pdf" ? "Ampliar" : "Tamaño real"; },
      // Ampliar deja su entrada en el historial: atrás vuelve al ajuste y, otra vez, cierra.
      alAmpliar: () => {
        if (!abierta || abierta.el !== el || !abierta.empujada || abierta.ampliada) return;
        try { history.pushState({ ...(history.state || {}), sbVisual: 2 }, ""); abierta.ampliada = true; } catch (_) { /* sin historial */ }
      },
      alMover: (e, m) => {
        const hojas = pista.firstElementChild.firstElementChild, Z = window.SBZ, medio = m.vh / 2;
        hojas.alto = m.ih;
        hojas.listas(Z.paginaEn({ ...e, y: e.y + medio }, m.ih, hojas.tops), Z.paginaEn({ ...e, y: e.y - medio }, m.ih, hojas.tops));
        // En el principio y en el final manda la primera y la última, aunque no crucen el centro.
        const n = Z.enExtremo(e, -1, m.vh, m.ih) && m.ih > m.vh ? hojas.tops.length : Z.enExtremo(e, 1, m.vh, m.ih) ? 1 : Z.paginaEn(e, m.ih, hojas.tops) + 1;
        const texto = `${n} / ${hojas.tops.length}`;
        if (pagina.textContent !== texto) pagina.textContent = texto;
        pagina.hidden = hojas.tops.length < 2;
      },
    });
    real.addEventListener("click", () => mando.real());
    const alCambiarTamano = () => { if (!el.isConnected) window.removeEventListener("resize", alCambiarTamano); else mando.reajustar(); };
    window.addEventListener("resize", alCambiarTamano);
    function paso(d) {
      if (!varios) return;
      i = (i + d + lista.length) % lista.length;
      pintar();
    }
    function pintar() {
      const v = lista[i];
      poner(selloSlot, sello(v));
      titulo.textContent = cabTitulo.textContent = v.titulo || "";
      nota.textContent = v.nota || "";
      nota.hidden = !v.nota;
      poner(bajarSlot, descargar(v));
      luz.hidden = temas.hidden = true; // salen cuando el HTML contesta: el que no corre scripts no puede cambiar
      pintarTema("");
      cuenta.textContent = `${i + 1} de ${lista.length}`;
      opcion.textContent = v.opcion || "";
      opcion.hidden = !v.opcion;
      el.setAttribute("aria-label", v.titulo || "Visual");
      real.hidden = v.clase !== "imagen"; // en un PDF sale al llegar sus páginas
      pagina.hidden = true;
      cuerpo.dataset.clase = el.dataset.clase = v.clase;
      cerrarInfo();
      if (!el.classList.contains("limpio") || fijos() || v.opcion) mostrar(); // si estaban escondidos, pasar de imagen no los trae, salvo para decir qué opción es
      poner(pista, diapo(0), varios ? diapo(1) : null, varios ? diapo(-1) : null);
      mando.reiniciar();
      poner(aparteSlot, v.aislada ? null : aparte(v, "Abrir aparte"));
      poner(comentarSlot, o.comentar ? h("button", { class: "btn sm", type: "button", onclick: () => { cerrar(false); o.comentar(v.titulo || ""); } }, "Comentar") : null);
      // La valoración vive aquí, donde el usuario ya ha mirado lo que puntúa, y no en la miniatura.
      poner(val);
      // El valorador lo da la extensión (`BandejaExt.valorador`): sin él, no se pinta nada.
      const vv = o.lista && !o.sinValorar && window.SBN && window.SBN.valorador
        ? window.SBN.valorador({ que: { tipo: "visual", id: v.id }, titulo: v.titulo || "", clase: v.clase, autor: v.autor, pide: v.pideNota })
        : null;
      poner(votos, vv ? vv.sello : null);
      if (vv) {
        poner(val, vv.lineas, vv.tira);
        // «No se guardó» sale en los detalles: si pasa, se abren.
        const fallo = vv.lineas.querySelector(".val-fallo");
        if (fallo) new MutationObserver(() => { if (!fallo.hidden && fallo.isConnected) abrirInfo(); }).observe(fallo, { attributes: true, attributeFilter: ["hidden"] });
      }
      mas.hidden = (v.clase === "imagen" || v.aislada) && !v.nota && !v.origen && !o.comentar && !vv; // una foto sola: nada más que la ✕
    }
    pintar();
    document.body.append(el);
    window.addEventListener("message", oirTema);
    let empujada = heredada;
    if (!heredada) { try { history.pushState({ ...(history.state || {}), sbVisual: 1 }, ""); empujada = true; } catch (_) { /* sin historial */ } }
    abierta = { el, empujada, ampliada: heredada && ampliadaAntes, vuelta, mando, cerrarInfo, paso: (d) => { paso(d); mostrar(); }, conTeclado: () => { teclado = true; mostrar(); } };
    document.addEventListener("keydown", tecla);
    if (x.focus) x.focus();
  }

  // Atrás con la pantalla completa abierta: con algo ampliado, vuelve al ajuste; si no, la cierra (tablero.js repinta la misma vista).
  window.addEventListener("popstate", () => {
    // Con los detalles abiertos, atrás solo los cierra: se repone la entrada que se acaba de gastar.
    if (abierta && abierta.empujada && abierta.cerrarInfo()) {
      try { history.pushState({ ...(history.state || {}), sbVisual: abierta.ampliada ? 2 : 1 }, ""); return; } catch (_) { /* sin historial: se cierra */ }
    }
    if (abierta && abierta.ampliada && history.state && history.state.sbVisual === 1) {
      abierta.ampliada = false;
      if (!abierta.mando.ajustar()) cerrar(false); // ya se había encogido con los dedos: atrás cierra
      return;
    }
    cerrar(true);
  });

  // El HTML adjunto a una pregunta (la tarjeta del Rumbo), pintado en línea: el mismo marco aislado que
  // la tarjeta del chat, con su alto ajustado al contenido.
  function marcoHtml(id, titulo) {
    const f = h("iframe", { class: "vis-en-linea", src: rutaHtml({ id }), "data-visual": "", sandbox: "allow-scripts", title: titulo || "Adjunto", referrerpolicy: "no-referrer" });
    ajustarAltura(f);
    return f;
  }

  // Lo que no se pinta en línea en el Mazo: la portada de un PDF, que lo abre en el visor (con `lista`, se pasa a los demás),
  // o la de un enlace, que lo abre en otra pestaña.
  function portada(v, lista) {
    if (v.clase === "pdf") return h("button", { class: "vis-portada", type: "button", "aria-label": verEnGrande(v), onclick: () => abrir(v, { lista }) }, medio(v, false), senalPdf(v));
    if (!web(v.url)) return null;
    return h("a", { class: "vis-portada vis-enlace", href: v.url, target: "_blank", rel: "noopener noreferrer" }, h("b", {}, host(v.url)), h("small", {}, v.url));
  }

  window.SBV = { tarjeta, abrir, cerrar, sello, juicio, marcoHtml, portada, recorrido, esRecorrido };
})();
