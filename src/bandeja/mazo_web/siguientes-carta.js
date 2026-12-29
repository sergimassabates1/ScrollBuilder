// Los siguientes objetivos (`siguientes.py`): cuando un proyecto casi ha cumplido los suyos, una carta con hasta tres para elegir
// con un toque, «Otro objetivo…» (con tu voz o escrito) y «Ahora no»; y su interruptor en Ajustes. Lo carga `cartas.js`; los datos
// son `siguientes` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const PZ = window.SBPIEZAS;
    const contestar = (ctx, c, cuerpo, texto) => ({
      texto,
      commit: (s) => ctx.apiSeguro("/api/siguientes/responder", { metodo: "POST", cuerpo: { id: c.dato.id, ...cuerpo }, etiqueta: "Respuesta", texto: cuerpo.texto, seguir: s }),
      inverso: () => ctx.apiSeguro("/api/siguientes/deshacer", { metodo: "POST", cuerpo: { id: c.dato.id }, etiqueta: "Deshacer" }),
    });

    function otro(ctx, J, c, st, v) {
      ctx.abrirCuadro(J, v, {
        titulo: "Otro objetivo", ayuda: "¿Qué quieres conseguir ahora?", etiqueta: `Otro objetivo para ${c.dato.nombre}`, enviar: "Enviar",
        leer: () => st.nota, clave: c.key, sesion: null, guardar: (t) => { st.nota = t; },
        alEnviar: (t) => {
          if (!t) return "Escribe o di el objetivo.";
          ctx.cerrarHoja(J);
          const r = contestar(ctx, c, { texto: t }, "Objetivo en marcha");
          ctx.decidir(J, c, r.texto, r.commit, "respuesta", r.inverso);
          return "";
        },
      });
    }

    // Lo que se acepta (el objetivo y por dónde empieza) se lee entero en su opción
    function dom(ctx, J, c, st, v, rs) {
      const { h } = ctx;
      const filas = rs.filter((r) => r.id !== "no").map((r, k) => {
        const b = PZ.opcion({ letra: String.fromCharCode(65 + k), label: r.label, efecto: r.efecto, rec: r.rec, attrs: { "data-resp": r.id, "data-n": String(k + 1) } });
        b.addEventListener("click", () => ctx.responder(J, c, r, b));
        return b;
      });
      const suyo = h("button", { class: "cj-r", type: "button" }, "Otro objetivo…");
      suyo.addEventListener("click", () => { if (!J.hoja && !J.ocupada) otro(ctx, J, c, st, v); });
      const no = h("button", { class: "cj-r", type: "button", "data-resp": "no" }, "Ahora no");
      no.addEventListener("click", () => ctx.responder(J, c, { id: "no" }, no));
      return [h("div", { class: "sig-ops" }, ...filas), h("div", { class: "sig-pie" }, suyo, no)];
    }

    api.tipo({
      id: "siguiente", nombre: "Siguiente objetivo", sello: "#1f9d6b", detalle: "Un proyecto casi ha cumplido sus objetivos", respuestas: ["Elegir uno", "Otro objetivo…", "Ahora no"],
      fuentes: [{ clave: "siguientes", fuente: "siguiente" }],
      carta: (it) => ({
        titulo: it.vacio ? /*tr*/`${it.nombre} no tiene ningún objetivo en marcha. ¿Qué sigue?` : it.pct >= 100 ? /*tr*/`${it.nombre} ha cumplido sus objetivos. ¿Qué sigue?` : /*tr*/`${it.nombre} va por el ${it.pct} % de sus objetivos. ¿Qué sigue?`,
        texto: "", detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null,
      }),
      respuestasDe: (c) => [
        ...c.dato.opciones.map((o, k) => ({ id: `op${o.i}`, i: o.i, label: String(o.titulo), efecto: /*tr*/`Primero: ${o.primer_paso}`, rec: k === 0, primaria: k === 0 })),
        { id: "no", label: "Ahora no" },
      ],
      ui: {
        sinComentar: true,
        sinAcciones: true,
        izquierda: "Ahora no.",
        dom,
        accion: (ctx, J, c, r) => (r.id === "no" ? contestar(ctx, c, {}, "Lo dejamos por ahora") : contestar(ctx, c, { opcion: r.i }, "Objetivo en marcha")),
        descartar: (ctx, J, c) => contestar(ctx, c, {}, "Lo dejamos por ahora"),
        masTarde: () => true,
      },
    });
  });
})();

// Ajustes › «Siguientes objetivos»
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, guardando: false, aviso: "" };
  const nodo = h("section", { class: "pm sig", "aria-label": "Siguientes objetivos", hidden: true });

  async function cambiar() {
    if (S.guardando) return;
    S.guardando = true; S.aviso = ""; pintar();
    try { S.datos = await api("/api/siguientes", { metodo: "PUT", cuerpo: { activo: !S.datos.activo } }); }
    catch (e) { S.aviso = e.status === 0 ? "Sin conexión con el PC: no se ha guardado" : e.message || "No se pudo guardar."; }
    S.guardando = false; pintar();
  }

  function pintar() {
    const d = S.datos;
    nodo.hidden = !d || !d.disponible;
    if (nodo.hidden) return;
    poner(nodo, ...[h("h2", {}, "Siguientes objetivos"),
      h("ul", { class: "au-lista" }, h("li", { class: "au-fila" },
        h("span", { class: "au-txt" }, h("b", {}, "Proponer qué sigue"), h("small", {}, "Cuando un proyecto casi ha cumplido sus objetivos, te llegan los siguientes al Feed. Como mucho, una vez cada 14 días por proyecto.")),
        h("button", { type: "button", role: "switch", class: "au-sw" + (d.activo ? " on" : ""), "aria-checked": String(d.activo), "aria-label": "Proponer qué sigue", "aria-disabled": String(S.guardando), onclick: cambiar },
          h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))))),
      S.aviso ? h("p", { class: "pm-aviso mal", role: "alert" }, S.aviso) : null,
    ].filter(Boolean));
  }

  async function cargar() {
    try { S.datos = await api("/api/siguientes"); }
    catch (_) { /* un núcleo sin esta ruta o sin conexión: queda lo que hubiera */ }
    pintar();
  }

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      const junto = SBAJ.nodo.querySelector(".op") || SBAJ.nodo.querySelector(".au");
      if (!nodo.isConnected) { if (junto) junto.after(nodo); else SBAJ.nodo.append(nodo); }
      cargar();
    };
  }
})();
