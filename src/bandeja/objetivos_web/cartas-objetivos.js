"use strict";
// Lo que los objetivos añaden al Feed: la carta «Nuevo objetivo» (uno propuesto que se acepta o se cambia), la de los objetivos
// cumplidos de un proyecto, que se da por vista, y «Aún no toca» (apartar
// una carta porque antes va otra cosa). Entra por los ganchos del Feed (`window.SBCARTAS_EXT`, ver `mazo_web/cartas.js`).
(function (root) {
  // --- la parte pura: qué tarjetas hay, cómo se ordenan y cómo se pinta la carta --------------------------------------------
  const tarjetas = (b, filtro, { fil }) => ((b && b.objetivos_por_validar) || []).filter((it) => fil(it))
    .map((it) => ({ key: it.key, tipo: "objetivo", scope: it.scope, since: it.since, due: it.due || null, concepto: false, dias: 0, horizonte: it.horizon || "", dato: it }));
  const tipoCarta = (t) => (t.tipo === "objetivo" ? { id: "objetivo", texto: "Objetivo (Sí/No)" } : null);
  const respuestas = () => [{ id: "vale", label: "Vale", primaria: true }, { id: "cambiar", label: "Cambiar" }];

  function definicion(P) {
    const { juntar, fechaCorta } = P;
    function carta(it) {
      const cifras = [];
      if (it.due) cifras.push({ k: "Vence", v: fechaCorta(it.due) || String(it.due) });
      if (it.kpi) cifras.push({ k: "Medida", v: String(it.kpi) });
      const hz = { dia: "Hoy", semana: "Esta semana", mes: "Este mes", destino: "Destino" }[it.horizon];
      if (hz) cifras.push({ k: "Horizonte", v: hz });
      const sirve = (it.sirveA || [])[0];
      const exp = it.experiment && it.experiment.hipotesis;
      return {
        titulo: String(it.title || ""), texto: String(it.short && it.short !== it.title ? it.short : exp || ""),
        detalle: juntar(exp && it.short && it.short !== it.title ? `Hipótesis: ${exp}` : "", sirve && `Sirve a: ${sirve.short || sirve.title}`),
        medios: [], pasos: [], cifras: cifras.slice(0, 3), sesion: null, tarea: null,
      };
    }
    return { id: "objetivo", despues: "resultado", nombre: "Nuevo objetivo", sello: "#e0a919", detalle: "Un objetivo nuevo o que cambia", respuestas: ["Vale", "Cambiar"], acepta: true,
      fuentes: [{ clave: "objetivos_por_validar", fuente: "objetivo" }], carta, respuestasDe: respuestas };
  }

  // Lo cumplido de un proyecto: se lee y se da por visto. No decide nada ni vuelve a ninguna conversación.
  const CUMPLIDO = { id: "cumplido", despues: "objetivo", nombre: "Objetivo cumplido", sello: "#2f9d6a", detalle: "Lo que ya está conseguido", respuestas: ["Visto"],
    fuentes: [{ clave: "objetivos_cumplidos", fuente: "cumplido" }],
    carta: (it) => ({
      titulo: it.metas.length === 1 ? "Objetivo cumplido" : /*tr*/`${it.metas.length} objetivos cumplidos`, texto: "", detalle: "",
      medios: [], pasos: [], cifras: [], sesion: null, tarea: null, metas: { sinCabecera: true, proyectos: [{ id: it.scope, nombre: "", metas: it.metas }] },
    }),
    respuestasDe: () => [{ id: "visto", label: "Visto", primaria: true }] };

  function registrarPuro(P, Z) {
    Z.registrar({ tarjetas, tipoCarta });
    const def = definicion(P);
    P.registrarTipo(def);
    P.registrarTipo(CUMPLIDO);
    return def;
  }

  // --- la parte de pantalla ----------------------------------------------------------------------------------------------
  function registrarUi(ext, def) {
    const { ctx, Z } = ext;
    const { h, api, apiSeguro, E, decidir, resolver, cerrarHoja } = ctx;
    const BandejaExt = root.BandejaExt;
    const post = (ruta, cuerpo, seguir) => apiSeguro(ruta, { cuerpo, etiqueta: "Respuesta", texto: cuerpo && (cuerpo.texto || cuerpo.opinion), seguir });
    const decidirRuta = (id) => `/api/objetivos/${encodeURIComponent(id)}/decidir`;

    // «Cambiar» un objetivo: dice qué cambiaría; queda como motivo al descartar el que se propuso. Quien monta la app sobre esta y
    // lo lee (`soloVista`) lo cuenta como enviado; aquí nadie lo recibe, y se dice así.
    const loLeen = () => !!(root.SBOBJ_EXT && root.SBOBJ_EXT.soloVista);
    function abrirCambiar(J, c, v) {
      cerrarHoja();
      const ta = h("textarea", { class: "cj-ta", rows: "3", placeholder: "Qué cambiarías de este objetivo", "aria-label": "Qué cambiarías de este objetivo" });
      const aviso = h("p", { class: "cj-ta-aviso", role: "status" });
      const enviar = h("button", { class: "cj-r pri", type: "button" }, loLeen() ? "Enviar el cambio" : "Descartar con este motivo");
      const nota = loLeen() ? null : h("p", { class: "obj-nota-cambio" }, "Se descarta esta propuesta y el motivo queda en su historial. Para tener otra, pídesela a Claude en el chat.");
      const atras = h("button", { class: "cj-r sec", type: "button", onclick: () => cerrarHoja() }, "Atrás");
      enviar.addEventListener("click", () => {
        const t = ta.value.trim();
        if (!t) { aviso.textContent = "Escribe qué cambiarías."; ta.focus(); return; }
        cerrarHoja();
        resolver(J, c, { id: "cambiar" }, null, t);
      });
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "Cambiar el objetivo" }, ta, nota, aviso, h("div", { class: "cj-hoja-acts" }, atras, enviar));
      v.el.append(hoja);
      J.hoja = hoja; J.hojaDe = null;
      ta.focus();
    }

    const accion = (c, r, nota, st) => {
      const it = c.dato;
      return r.id === "vale"
        ? { texto: "Objetivo aceptado", commit: (s) => post(decidirRuta(it.id), { if_version: it.version, accion: "aceptar", ...(st.nota ? { motivo: st.nota } : {}) }, s) }
        : { texto: loLeen() ? "Cambio enviado" : "Propuesta descartada", commit: (s) => post(decidirRuta(it.id), { if_version: it.version, accion: "descartar", motivo: `Cambiar: ${nota}` }, s) };
    };

    ext.tipo({ ...def, ui: {
      notaViaja: true,
      elegir: (_ctx, J, c, r) => { if (r.id !== "cambiar") return false; abrirCambiar(J, c, J.vista); return true; },
      accion: (_ctx, J, c, r, nota, st) => accion(c, r, nota, st),
      descartar: (_ctx, J, c) => ({ texto: "Objetivo descartado", commit: (s) => post(decidirRuta(c.dato.id), { if_version: c.dato.version, accion: "descartar", motivo: "El usuario lo descarta" }, s) }),
      descartarPospuesta: (_ctx, x, postear) => postear(decidirRuta(x.id), { if_version: x.version, accion: "descartar" }),
    } });
    const visto = (c, texto) => ({
      texto,
      commit: (s) => Promise.all(c.dato.vistos.map((key) => post("/api/mazo/descartar", { key }, s))),
      inverso: () => Promise.all(c.dato.vistos.map((key) => api("/api/mazo/restaurar", { metodo: "POST", cuerpo: { key } }))),
    });
    ext.tipo({ ...CUMPLIDO, ui: {
      sinComentar: true,
      accion: (_ctx, J, c) => visto(c, "Visto"),
      descartar: (_ctx, J, c) => visto(c, "Apartada"),
    } });
    Object.assign(ext.tipoMazo, { objetivo: "objetivo" });

    // «Aún no toca»: la persona dice (a voz o escrito) qué va antes; la carta sale del Feed (con unos segundos para deshacer) y
    // vuelve sola a su plazo o con «Verla ya».
    function abrirAunNo(J, c) {
      cerrarHoja();
      const ta = h("textarea", { class: "cj-ta", rows: "3", placeholder: "¿Qué va antes? (opcional)", "aria-label": `Qué va antes que: ${c.titulo}` });
      const voz = E.c.dictado ? E.c.dictado(ta, c.sesion) : null;
      const aviso = h("p", { class: "cj-ta-aviso", role: "status" });
      const enviar = h("button", { class: "cj-r pri", type: "button" }, "Apartarla");
      const atras = h("button", { class: "cj-r sec", type: "button", onclick: () => cerrarHoja() }, "Atrás");
      enviar.addEventListener("click", async () => {
        enviar.disabled = true;
        try {
          if (voz && voz.activo()) {
            let completo = true;
            try { completo = await voz.acabar(); } catch (_) { /* sin micro */ }
            if (!completo) { aviso.textContent = "Tu dictado se está guardando: se escribirá al volver la conexión. Envía entonces."; return; }
          }
          const nota = ta.value.trim();
          cerrarHoja();
          decidir(J, c, "Apartada: aún no toca", (s) => apiSeguro("/api/mazo/aun-no", { cuerpo: { key: c.key, nota }, etiqueta: "Aún no", texto: nota, seguir: s })
            .catch((e) => { throw e && e.status === 409 ? new Error("esta carta no se puede apartar (es legal o tiene fecha límite cerca)") : e; }), "mas-tarde",
          (p) => api("/api/mazo/aun-no/deshacer", { metodo: "POST", cuerpo: { key: c.key, tarea: (p.resultado && p.resultado.tarea) || null } }));
        } finally { enviar.disabled = false; }
      });
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "Aún no toca" }, h("p", { class: "cj-hoja-t" }, "Aún no toca"), ta, voz ? voz.caja : null, aviso, h("div", { class: "cj-hoja-acts" }, atras, enviar));
      J.vista.el.append(hoja);
      J.hoja = hoja; J.hojaDe = { voz, guardar: null };
      ta.focus();
    }
    ext.gancho("aunNo", (_ctx, J, c) => abrirAunNo(J, c));
    ext.gancho("verYa", (key) => apiSeguro("/api/mazo/ya", { cuerpo: { key }, etiqueta: "Feed" }));

    // En la Bandeja: los propuestos cuentan como pendientes y una línea lleva al Feed.
    const { vivas, enEmpresa, empresasDe, irAlMazo } = ctx;
    BandejaExt.itemBandeja("objetivos_por_validar", { contar: vivas, contarEn: enEmpresa, scopes: empresasDe, tarjeta: (lista) => {
      const n = vivas(lista);
      if (!n) return null;
      return h("article", { class: "dcard", style: "--sc:var(--accent)" },
        h("div", { class: "dc-meta" }, "Objetivos", h("span", { class: "spacer" })),
        h("h3", { class: "dc-q" }, `${n} ${n === 1 ? "objetivo" : "objetivos"} por validar`),
        h("p", { class: "dc-t" }, "Se deciden en el Feed."),
        h("button", { class: "btn sm", type: "button", onclick: irAlMazo }, "Abrir el Feed"));
    } });
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { registrarPuro };
  if (typeof window !== "undefined") {
    (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((ext) => registrarUi(ext, registrarPuro(ext.P, ext.Z)));
  }
})(typeof window !== "undefined" ? window : globalThis);
