"use strict";
// Vista «Publicar»: la web de un proyecto. Se mira una vez, se aprueba y después es un toque. Qué se pinta sale de
// `GET /api/publicar/{id}` con la tabla de `docs/diseno/publicar-brief.md`: gana el primer estado que se cumple.
(function () {
  const { api, h, poner } = BandejaExt;
  const S = { lista: null, pid: null, f: null, sinred: false, ocupado: "", aviso: "", claves: false, datos: false, otras: false, huella: "", ultimo: 0, turno: 0 };
  const nodo = h("div", { class: "pub" });
  const hoja = h("dialog", { class: "pub-hoja", "aria-label": "Detalle" });
  hoja.addEventListener("click", (e) => { if (e.target === hoja) hoja.close(); });
  if (BandejaExt.alCambiarVista) BandejaExt.alCambiarVista(() => { if (hoja.open) hoja.close(); });

  // --- decir las cosas --------------------------------------------------------------------------------

  const corta = (url) => String(url || "").replace(/^https?:\/\//, "").replace(/\/$/, "");
  const fecha = (at) => { const m = /^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)/.exec(at || ""); return m ? new Date(Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6])) : null; };
  const hora = (d, seg) => d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: seg ? "2-digit" : undefined });
  const dia = (d) => d.toLocaleDateString("es-ES", { day: "numeric", month: "short" });
  function hace(d) { // días de calendario
    const a = new Date(), b = new Date(d);
    a.setHours(0, 0, 0, 0); b.setHours(0, 0, 0, 0);
    return Math.round((a - b) / 864e5);
  }
  function cuando(at, seg) {
    const d = fecha(at);
    if (!d) return "";
    const n = hace(d);
    return n === 0 ? `Hoy, ${hora(d, seg)}` : n === 1 ? `Ayer, ${hora(d, seg)}` : `${dia(d)}, ${hora(d, seg)}`;
  }
  function volverA(at, puesta) {
    if (cuando(at) === cuando(puesta)) return "Volver a la anterior";
    const d = fecha(at), n = hace(d);
    return n === 0 ? `Volver a la de las ${hora(d)}` : n === 1 ? "Volver a la versión de ayer" : `Volver a la del ${dia(d)}`;
  }
  const peso = (b) => (b < 1e6 ? `${Math.max(1, Math.round(b / 1e3))} KB` : `${(b / 1e6).toLocaleString("es-ES", { maximumFractionDigits: 1 })} MB`);
  const LUGAR = { cloudflare: "Tu cuenta de Cloudflare", carpeta: "Una carpeta de este equipo", servidor: "Tu servidor" };
  // Una web privada vive en este Scroll Builder: su dirección es la de donde se está mirando.
  const privada = (d) => !!d && d.tipo === "privada";
  const suya = (f) => `${location.origin}/w/${encodeURIComponent(f.id)}/`;
  // Mirada desde este ordenador, su dirección no sirve en el móvil: se enseña y se copia la de fuera, si la hay.
  const ESTE_EQUIPO = ["localhost", "127.0.0.1", "[::1]", "::1"].includes(location.hostname);
  const paraCompartir = (f) => (ESTE_EQUIPO && f.fuera ? `${f.fuera}/w/${encodeURIComponent(f.id)}/` : suya(f));
  const esPrivada = (f) => !!f.receta && privada(f.receta.destino);
  const APAGADO = "Con tu ordenador apagado no se abre.";
  const nube = (d) => d.tipo === "cloudflare" || d.tipo === "workers"; // las dos piden la clave de Cloudflare
  const lugar = (d) => (nube(d) ? LUGAR.cloudflare : `${LUGAR[d.tipo]} · ${d.tipo === "servidor" ? d.servidor : d.ruta}`);
  const version = (f, id) => f.versiones.find((v) => v.id === id) || null;
  const tipo = (t) => t.replace(/^\./, "");

  // --- qué estado toca --------------------------------------------------------------------------------

  const saliendo = () => S.ocupado === "publicar" || S.ocupado === "volver";
  function cual(f) {
    if (!f.receta) return "sin";
    if (f.fase || saliendo()) return "publicando";
    if (!f.vista || f.vista.bloqueos.length) return "bloqueo";
    if (!f.vista.ficheros) return /*id*/"nada";
    if (S.claves || (nube(f.receta.destino) && !f.clave)) return "clave";
    if (!f.aprobada) return S.datos ? "datos" : f.cambio ? "cambio" : "revisar";
    // Ahora es privada y lo que está puesto salió fuera: su enlace de dentro aún no existe.
    const puesta = version(f, f.actual);
    if (privada(f.receta.destino) && puesta && !privada(puesta.destino)) return "listo";
    if (f.actual && !f.publicada) return "dudoso";
    if (f.publicada && f.fallo) return "nosalio";
    if (f.publicada) return f.actual === f.versiones[f.versiones.length - 1].id ? "publicado" : "vuelta";
    return f.fallo ? "fallo" : "listo";
  }

  // --- piezas -----------------------------------------------------------------------------------------

  const titulo = (texto, sub, punto) => [h("h1", {}, texto, punto === undefined ? null : h("b", { class: `pub-p ${punto}`, "aria-hidden": "true" })), sub ? h("p", { class: "pub-sub" }, sub) : null];
  const soloTu = (f) => [h("i", { class: "pub-p", "aria-hidden": "true" }), " Solo para ti · ", cuando(version(f, f.actual).at)];
  const caja = (...filas) => h("div", { class: "pub-caja" }, ...filas);
  const fila = (k, v, sub, accion) => h("div", { class: "pub-f" }, k ? h("span", { class: "pub-k" }, k) : null, h("span", { class: "pub-v" }, v, sub ? h("small", {}, sub) : null), accion || null);
  const pie = (...b) => h("div", { class: "pub-pie" }, ...b);
  const boton = (texto, fn, clase) => h("button", { class: `btn${clase || ""}`, type: "button", disabled: !!S.ocupado, onclick: fn }, texto);
  const pri = (texto, fn) => boton(texto, fn, " pri");
  const enlace = (texto, fn) => h("button", { class: "tlink pub-enlace", type: "button", onclick: fn }, texto);
  const dos = (...b) => h("div", { class: "pub-dos" }, ...b);
  const limite = (f) => h("p", { class: "pub-lim" }, f.receta && privada(f.receta.destino) ? APAGADO : f.limite);
  // La dirección de lo que está puesto, no la de la receta.
  const url = (f) => { const v = version(f, f.actual); if (v && privada(v.destino)) return suya(f); const u = v ? v.destino.url : ""; return /^https?:\/\//.test(u) ? u : ""; };
  const abrir = (f, clase) => (url(f) ? h("a", { class: clase, href: url(f), target: "_blank", rel: "noopener noreferrer" }, "Abrir mi web ↗") : null);
  const detalle = (f) => enlace("Ver detalle", () => abrirDetalle(f));
  // Abre un chat del proyecto con el encargo escrito; lo envía la persona.
  const arreglar = (f, motivo) => () => BandejaExt.borrador(esPrivada(f) ? `Mi web privada no se puede preparar: ${motivo} Arréglalo.` : `La publicación de mi web no sale: ${motivo} Arréglalo.`, f.id);
  const ARREGLAR = "Que lo arregle Claude";
  const logo = (d) => (nube(d) ? h("img", { class: "pub-logo", src: "/ext/publicar/cloudflare.svg", alt: "" }) : null);

  function copia(f) {
    const b = h("button", { class: "tlink pub-enlace pub-copiar", type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(paraCompartir(f)); b.textContent = "Copiado"; }
      catch (_) { b.textContent = "No se pudo"; } // el enlace está a la vista, al lado
    } }, "Copiar");
    return b;
  }

  // `conCopia`: solo donde el enlace ya abre algo.
  function destino(f, nuevo, conCopia) {
    const d = f.receta.destino;
    if (privada(d)) return fila("Enlace", [...`${corta(paraCompartir(f))}/`.split(/(?<=\/)/).flatMap((t) => [t, h("wbr")]), nuevo ? h("b", {}, " (nuevo)") : null], ESTE_EQUIPO && !f.fuera ? "Solo en este ordenador" : "Solo se abre si has entrado en tu Scroll Builder", conCopia ? copia(f) : null);
    return fila("A dónde", [corta(d.url), nuevo ? h("b", {}, " (nuevo)") : null], [logo(d), lugar(d)]);
  }
  function sale(f, c, entera) {
    const v = f.vista, nuevos = new Set(c ? c.tipos : []);
    const tipos = v.tipos.flatMap((t, i) => [i ? ", " : "", nuevos.has(t) ? h("b", {}, `${tipo(t)} (nuevo)`) : tipo(t)]);
    const n = v.ficheros === 1 ? "1 fichero" : `${v.ficheros} ficheros`;
    if (esPrivada(f) && !entera) return fila("Qué lleva", n, [`${peso(v.bytes)} · `, ...tipos]);
    return fila(esPrivada(f) ? "Qué lleva" : "Qué sale", [`La carpeta «${f.receta.carpeta}»`, c && c.que.includes("carpeta") ? h("b", {}, " (nueva)") : null],
      [`${v.ficheros === 1 ? "1 fichero" : `${v.ficheros} ficheros`} · ${peso(v.bytes)} · `, ...tipos]);
  }
  function hallazgos(f, c) {
    const nuevos = new Set(c ? c.hallazgos : []);
    // Lo nuevo, primero: es lo que hay que mirar.
    const orden = [...f.vista.hallazgos].sort((a, b) => nuevos.has(b.id) - nuevos.has(a.id));
    return caja(...orden.map((x) => fila(x.que[0].toUpperCase() + x.que.slice(1), [x.muestra, nuevos.has(x.id) ? h("b", {}, " (nuevo)") : null], x.fichero)));
  }

  // --- acciones ---------------------------------------------------------------------------------------

  const mandar = (f, accion, cuerpo, metodo) => api(`/api/publicar/${encodeURIComponent(f.id)}/${accion}`, { metodo: metodo || "POST", cuerpo: cuerpo || {} });
  async function hacer(que, fn) {
    if (S.ocupado) return false;
    S.ocupado = que; S.aviso = "";
    let bien = true;
    pintar();
    try { S.f = await fn(); }
    catch (e) {
      bien = false;
      // Un corte no para lo que ya se está publicando, y por qué no ha salido lo dice la lectura de después.
      if (e.status !== 0 && !saliendo()) S.aviso = e.message || "No se pudo.";
    }
    S.ocupado = "";
    await cargar(true);
    return bien;
  }
  const publicar = (f) => hacer("publicar", () => mandar(f, "publicar"));
  const volver = (f, id) => { if (hoja.open) hoja.close(); return hacer("volver", () => mandar(f, "volver", { version: id })); };
  async function aprobarYPublicar(f) {
    // Se aprueba lo que se está viendo (`firma`); si ha cambiado algo, no vale y se enseña otra vez.
    if (await hacer("aprobar", () => mandar(f, "aprobar", { firma: f.firma }))) { S.datos = false; await publicar(f); }
  }
  const ahoraNo = () => BandejaExt.irA("cartas");
  const cambiarClave = () => { if (hoja.open) hoja.close(); S.claves = true; pintar(); };

  // --- cada estado ------------------------------------------------------------------------------------

  // Lo que hay en la calle sigue ahí aunque esta pantalla hable de otra cosa.
  const sigue = (f) => (!f.actual ? "" : f.publicada ? "Tu web sigue como estaba." : "Lo último que envié está sin comprobar.");
  const abajo = (f, si_no) => (f.actual ? dos(abrir(f, "tlink pub-enlace"), detalle(f)) : si_no);
  const QUE = { destino: "Ahora saldría a otro sitio.", carpeta: "Ahora sale otra carpeta.", hallazgos: "Hay datos nuevos que parecen personales." };
  const queCambio = (c) => {
    if (c.que.length > 1) return "Han cambiado varias cosas.";
    return c.que[0] === "tipos" ? `Hay un tipo de fichero nuevo: ${c.tipos.map(tipo).join(", ")}.` : QUE[c.que[0]];
  };

  function mirar(f, cabecera, c) {
    const n = f.vista.hallazgos.length, muchos = n > 3;
    return [...cabecera, caja(destino(f, c && c.que.includes("destino")), sale(f, c)),
      n ? h("p", { class: "pub-sub" }, muchos ? `${n} datos parecen personales y se verán en tu web.` : "Parecen datos personales y se verán en tu web:") : null,
      n && !muchos ? hallazgos(f, c) : null,
      pie(limite(f), muchos ? pri(`Ver los ${n} datos`, () => { S.datos = true; pintar(); }) : pri("Aprobar y publicar", () => aprobarYPublicar(f)), abajo(f, enlace("Ahora no", ahoraNo)))];
  }

  const PASOS = [["copia", "Guardar una copia"], ["subiendo", "Subir tu web"], ["comprobando", "Comprobar que se abre"]];
  const VISTAS = {
    sin: (f) => [...titulo("Sin preparar", "Todavía no sé qué carpeta es tu web ni dónde va."),
      pie(pri("Que la prepare Claude", () => BandejaExt.borrador("Prepara la publicación de mi web con publicar_web.", f.id)))],
    publicando: (f) => {
      // Una privada solo guarda una copia: ni sube nada ni tarda.
      if (esPrivada(f)) return titulo("Preparando tu web…", "Guardando una copia en tu ordenador");
      const va = Math.max(0, PASOS.findIndex(([id]) => id === f.fase));
      return [...titulo("Publicando…", "Puede tardar unos minutos. Puedes salir: sigue solo."),
        h("div", { class: "pub-caja", role: "status" }, ...PASOS.map(([id, texto], i) => h("div", { class: `pub-f${i === va ? " va" : ""}`, "data-paso": id },
          h("span", { class: "pub-v" }, h("span", { class: "pub-m", "aria-hidden": "true" }, i < va ? "✓" : i === va ? "◌" : "○"), texto), h("span", { class: "pub-d" }, i < va ? "Hecho" : i === va ? "Ahora" : ""))))];
    },
    bloqueo: (f) => {
      const motivos = f.vista ? f.vista.bloqueos : [f.fallo];
      return [...titulo(esPrivada(f) ? "No se ha podido preparar" : "No se puede publicar", `No ha salido nada. ${sigue(f)}`.trim(), "r"), caja(...motivos.slice(0, 8).map((m) => fila("", m))),
        motivos.length > 8 ? h("p", { class: "pub-sub" }, `Y ${motivos.length - 8} más.`) : null,
        pie(pri(ARREGLAR, arreglar(f, `${motivos.slice(0, 5).join("; ")}.`)), abajo(f, detalle(f)))];
    },
    nada: (f) => {
      const falta = `La carpeta «${f.receta.carpeta}» no existe o está vacía.`;
      return [...titulo(esPrivada(f) ? "Tu web no tiene nada dentro" : "No hay nada que publicar", `${falta} ${sigue(f)}`.trim(), "r"), pie(pri(ARREGLAR, arreglar(f, falta)), abajo(f, null))];
    },
    clave: (f) => {
      const campo = h("input", { class: "pub-campo", type: "password", autocomplete: "off", placeholder: "Pegar la clave", "aria-label": "Clave de Cloudflare" });
      const guardar = async () => {
        const clave = campo.value.trim();
        if (!clave) { campo.focus(); return; }
        if (await hacer("clave", () => mandar(f, "clave", { clave }, "PUT"))) { S.claves = false; pintar(); }
      };
      campo.addEventListener("keydown", (e) => { if (e.key === "Enter") guardar(); });
      const paso = (n, ...x) => h("li", { class: "pub-f" }, h("span", { class: "pub-n" }, String(n)), ...x);
      return [...titulo(f.clave ? "Cambia la clave" : "Conecta tu Cloudflare", f.actual && !f.clave ? `${sigue(f)} La clave se queda en tu equipo.` : "Solo la primera vez. La clave se queda en tu equipo."),
        h("ol", { class: "pub-caja" },
          paso(1, h("span", { class: "pub-v" }, "Abre Cloudflare y crea una clave"), h("a", { class: "tlink pub-enlace", href: "https://dash.cloudflare.com/profile/api-tokens", target: "_blank", rel: "noopener noreferrer" }, logo({ tipo: "cloudflare" }), "Abrir ↗")),
          paso(2, h("span", { class: "pub-v" }, "Dale solo este permiso", h("small", {}, f.receta.destino.tipo === "workers" ? "Cuenta · Workers Scripts · Editar" : "Cuenta · Cloudflare Pages · Editar"))),
          paso(3, h("span", { class: "pub-v" }, "Cópiala y pégala aquí"))),
        campo, pie(pri(S.ocupado === "clave" ? "Guardando…" : "Guardar la clave", guardar), enlace("Ahora no", () => { if (S.claves) { S.claves = false; pintar(); } else ahoraNo(); }), f.actual ? abajo(f, null) : null)];
    },
    revisar: (f) => mirar(f, titulo("Antes de publicar", f.actual ? `${sigue(f)} Apruébala para publicar otra vez.` : "Lo miras una vez. Después es un toque."), null),
    cambio: (f) => mirar(f, titulo("Míralo otra vez", `${queCambio(f.cambio)} ${sigue(f)}`.trim()), f.cambio),
    datos: (f) => [...titulo("Antes de publicar", "Parecen datos personales y se verán en tu web."), hallazgos(f, f.cambio),
      pie(limite(f), pri("Aprobar y publicar", () => aprobarYPublicar(f)), enlace("Atrás", () => { S.datos = false; pintar(); }))],
    dudoso: (f) => [...titulo("Sin comprobar", f.fallo || (esPrivada(f) ? "La copia se quedó a medias." : `Se ha enviado, pero ${corta(url(f))} aún no enseña la versión nueva.`), "q"),
      pie(pri(esPrivada(f) ? "Poner los cambios" : "Publicar otra vez", () => publicar(f)), f.anterior ? boton(volverA(version(f, f.anterior).at, version(f, f.actual).at), () => volver(f, f.anterior)) : null, abajo(f, null))],
    nosalio: (f) => [...titulo(esPrivada(f) ? "No se ha podido preparar" : "No ha salido", `Tu web sigue con la versión de antes: ${cuando(version(f, f.actual).at)}.`, "r"), caja(fila("", f.fallo)),
      pie(pri("Probar otra vez", () => publicar(f)), abrir(f, "btn"), dos(enlace(ARREGLAR, arreglar(f, f.fallo)), nube(f.receta.destino) ? enlace("Cambiar la clave", cambiarClave) : null, detalle(f)))],
    vuelta: (f) => {
      const ultima = f.versiones[f.versiones.length - 1], p = esPrivada(f);
      return [...(p ? titulo("Tu web privada", [...soloTu(f), " · la última está guardada"]) : titulo("Publicado", `${cuando(version(f, f.actual).at)} · la última está guardada`, "")), caja(destino(f, false, true)),
        pie(p ? limite(f) : null, abrir(f, "btn pri"), ultima.puedeVolver ? boton("Volver a la última", () => volver(f, ultima.id)) : null, boton(p ? "Poner los cambios" : "Publicar los cambios", () => publicar(f)), detalle(f))];
    },
    publicado: (f) => {
      const p = esPrivada(f);
      return [...(p ? titulo("Tu web privada", soloTu(f)) : titulo("Publicado", `${cuando(version(f, f.actual).at)} · ${corta(url(f))}`, "")), caja(destino(f, false, true), sale(f)),
        pie(p ? limite(f) : null, abrir(f, "btn pri"), boton(p ? "Poner los cambios" : "Publicar los cambios", () => publicar(f)), f.anterior ? boton(volverA(version(f, f.anterior).at, version(f, f.actual).at), () => volver(f, f.anterior)) : null, detalle(f))];
    },
    fallo: (f) => [...titulo(esPrivada(f) ? "No se ha podido preparar" : "No se ha publicado", "No ha salido nada.", "r"), caja(fila("", f.fallo)),
      pie(pri("Probar otra vez", () => publicar(f)), dos(enlace(ARREGLAR, arreglar(f, f.fallo)), nube(f.receta.destino) ? enlace("Cambiar la clave", cambiarClave) : detalle(f)))],
    listo: (f) => (privada(f.receta.destino)
      ? [...titulo("Tu web privada", `Solo la verás tú. ${f.actual ? sigue(f) : f.versiones.length ? "La has retirado: su enlace no abre." : ""}`.trim()), caja(destino(f), sale(f)), pie(limite(f), pri("Crear mi enlace", () => publicar(f)), abajo(f, f.versiones.length ? detalle(f) : enlace("Ahora no", ahoraNo)))]
      : [...titulo("Listo para publicar", `Aprobada. Sale a ${corta(f.receta.destino.url)}.`), caja(destino(f), sale(f)), pie(pri("Publicar", () => publicar(f)), detalle(f))]),
  };

  // --- el detalle ---------------------------------------------------------------------------------------

  // Quitar la clave se confirma: después hay que ir a Cloudflare a por otra o tenerla apuntada.
  function filaClave(f, confirmando) {
    if (confirmando) {
      return fila("", "¿Quitar la clave de este equipo?", "Para publicar tendrás que pegarla otra vez.", h("span", { class: "pub-acc" },
        enlace("Sí, quitar", () => { hoja.close(); hacer("clave", () => mandar(f, "clave", { clave: "" }, "PUT")); }), enlace("Cancelar", () => abrirDetalle(f))));
    }
    return fila("Clave", f.clave || "Sin clave", "", h("span", { class: "pub-acc" },
      nube(f.receta.destino) ? enlace("Cambiar", cambiarClave) : null, f.clave ? enlace("Quitar", () => abrirDetalle(f, true)) : null));
  }

  function abrirDetalle(f, quitando) {
    const versiones = [...f.versiones].reverse().map((v) => fila("", f.versiones.some((o) => o !== v && cuando(o.at) === cuando(v.at)) ? cuando(v.at, true) : cuando(v.at), "",
      v.id === f.actual ? h("span", { class: "pub-d" }, f.publicada ? (privada(v.destino) ? "En uso" : "Publicada") : "Sin comprobar") : v.puedeVolver ? enlace("Volver a esta", () => volver(f, v.id)) : null));
    const puesta = version(f, f.actual);
    poner(hoja, h("div", { class: "pub-hoja-d" },
      h("header", {}, h("h2", {}, "Detalle"), h("button", { class: "btn pub-x", type: "button", "aria-label": "Cerrar", onclick: () => hoja.close() }, "✕")),
      caja(destino(f, false, !!(url(f) && esPrivada(f))), f.vista ? sale(f, null, true) : null, nube(f.receta.destino) || f.clave ? filaClave(f, quitando) : null),
      versiones.length ? h("p", { class: "pub-sub" }, "Versiones") : null, versiones.length ? caja(...versiones) : null,
      versiones.length > 1 && !f.versiones.some((v) => v.puedeVolver) ? h("p", { class: "pub-sub" }, "Para volver atrás, aprueba primero.") : null,
      f.aprobada && !privada(f.receta.destino) ? caja(fila("", "Retirar la aprobación", "Volverá a preguntarte.", enlace("Retirar", () => { hoja.close(); hacer("retirar", () => mandar(f, "retirar")); }))) : null,
      puesta && privada(puesta.destino) ? caja(fila("", "Retirar la web", "El enlace deja de abrirse. Las copias se guardan.", enlace("Retirarla", () => { hoja.close(); hacer("retirar", () => mandar(f, "retirar_web")); }))) : null,
      limite(f)));
    if (!hoja.isConnected) document.body.append(hoja);
    if (!hoja.open) hoja.showModal();
  }

  // --- la lista -----------------------------------------------------------------------------------------

  const ESTADO = { publicada: ["", "Publicada"], aprobar: ["q", "Falta tu sí"], lista: ["q", "Lista para publicar"], publicando: ["q", "Publicando…"], dudoso: ["q", "Sin comprobar"], fallo: ["r", "No ha salido"], sin: [null, "Sin preparar"] };
  const ESTADO_PRIVADA = { publicada: ["", "Privada"], lista: ["q", "Falta crear el enlace"], publicando: ["q", "Preparando tu web…"], fallo: ["r", "No se ha podido preparar"] };
  function filaDe(p) {
    const [punto, texto] = (p.privada && ESTADO_PRIVADA[p.estado]) || ESTADO[p.estado], l = BandejaExt.logoScope(p.id);
    return h("button", { class: "pub-f pub-ir", type: "button", "data-web": p.id, onclick: () => elegir(p.id) },
      l ? h("img", { class: "pub-logo g", src: l, alt: "" }) : null,
      h("span", { class: "pub-v" }, p.nombre, h("small", {}, punto === null ? null : h("i", { class: `pub-p ${punto}`, "aria-hidden": "true" }), p.estado === "publicada" && p.at ? `${texto} · ${cuando(p.at)}` : texto)),
      h("span", { class: "pub-d", "aria-hidden": "true" }, "›"));
  }
  function pintarLista() {
    // Primero los que más parte de la suscripción llevan.
    const parte = (p) => (window.SBN && window.SBN.asignadoDe ? window.SBN.asignadoDe(p.id) : 0);
    const todas = [...S.lista].sort((a, b) => parte(b) - parte(a)), con = todas.filter((p) => p.estado !== "sin"), sin = todas.filter((p) => p.estado === "sin");
    if (!todas.length) return titulo("Tus webs", "Añade un proyecto en Chat y aquí podrás publicar su web.");
    return [...titulo("Tus webs", con.length ? "Las webs de tus proyectos." : "¿La web de qué proyecto?"), con.length ? caja(...con.map(filaDe)) : null,
      con.length && sin.length && !S.otras ? enlace("Añadir otra web", () => { S.otras = true; pintar(); }) : null,
      sin.length && (S.otras || !con.length) ? caja(...sin.map(filaDe)) : null];
  }
  function elegir(id) { Object.assign(S, { pid: id, f: null, claves: false, datos: false, aviso: "" }); pintar(); cargar(true); }

  // --- pintar y leer ------------------------------------------------------------------------------------

  function pintar() {
    // Repintar rehace los botones: el foco del teclado vuelve al que decía lo mismo.
    const activo = nodo.contains(document.activeElement) ? document.activeElement.textContent : "";
    let dentro, estado = S.pid ? "cargando" : "webs";
    if (S.sinred) { estado = "sinred"; dentro = [...titulo("Tu ordenador no contesta", "No sé cómo está tu web ahora.", "q"), pie(pri("Reintentar", () => cargar(true)))]; }
    else if (!S.pid) dentro = S.lista ? pintarLista() : [h("div", { class: "loading" }, "Mirando tus webs…")];
    else if (!S.f) dentro = [h("div", { class: "loading" }, "Mirando tu web…")];
    else { estado = cual(S.f); dentro = VISTAS[estado](S.f); }
    nodo.dataset.estado = estado;
    const cabecera = S.pid && S.lista && S.lista.length > 1
      ? h("div", { class: "pub-cab" }, enlace(/*tr*/"‹ Todas", () => { S.pid = null; S.f = null; S.aviso = ""; pintar(); cargar(true); }), h("span", {}, (S.lista.find((p) => p.id === S.pid) || {}).nombre || "")) : null;
    poner(nodo, cabecera, S.aviso ? h("p", { class: "pub-aviso", role: "alert" }, S.aviso) : null, ...dentro);
    if (activo) { const n = [...nodo.querySelectorAll("button,a")].find((x) => x.textContent === activo && !x.disabled); if (n) n.focus({ preventScroll: true }); }
  }

  async function cargar(forzar) {
    const turno = ++S.turno;
    S.ultimo = Date.now();
    try {
      const lista = S.pid && S.lista && !forzar ? S.lista : (await api("/api/publicar")).proyectos;
      let pid = lista.some((p) => p.id === S.pid) ? S.pid : null;
      if (!pid && !S.lista) { // la primera vez, directa a la única que hay
        const con = lista.filter((p) => p.estado !== "sin"), unica = con.length === 1 ? con[0] : lista.length === 1 ? lista[0] : null;
        pid = unica && unica.id;
      }
      const f = pid ? await api(`/api/publicar/${encodeURIComponent(pid)}`) : null;
      if (turno !== S.turno) return; // entre medias se pidió otra cosa
      Object.assign(S, { lista, pid, f, sinred: false });
    } catch (e) {
      if (turno !== S.turno) return;
      if (e.status === 0 || e.status >= 502) S.sinred = true; else S.aviso = e.message || "No se pudo leer.";
    }
    const huella = JSON.stringify([S.lista, S.pid, S.f, S.sinred, S.aviso, S.ocupado]);
    if (forzar || huella !== S.huella) { S.huella = huella; pintar(); }
  }

  setInterval(() => {
    if (!nodo.isConnected || document.hidden || hoja.open) return;
    if (Date.now() - S.ultimo >= (saliendo() || (S.f && S.f.fase) ? 2000 : 15000)) cargar();
  }, 500);

  BandejaExt.vista("publicar", {
    montar(donde) {
      const vuelve = !nodo.isConnected, pedida = window.SBPUBLICAR; // la carta del Feed dice cuál
      if (donde) donde.replaceWith(nodo);
      window.SBPUBLICAR = null;
      if (pedida && pedida !== S.pid) elegir(pedida);
      else if (vuelve || pedida) { pintar(); cargar(true); }
    },
    // Claude la acaba de preparar, o se publicó desde otro aparato.
    cambios(lista) { if (nodo.isConnected && !S.ocupado && !hoja.open && lista.some(([c]) => c === "publicaciones")) cargar(); },
  });
})();
