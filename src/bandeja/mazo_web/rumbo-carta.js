// El «Rumbo» (`rumbo.py`): su carta del Feed, con cómo va cada proyecto y qué irá primero, y su sección de
// Ajustes (cada cuánto llega, apagada de serie, y deshacer su último cambio de prioridad). Lo carga `cartas.js`;
// los datos de la carta son `rumbo` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    // Por partes: en inglés, el formato de serie pone el número delante («31 Thursday»)
    const partes = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric" });
    const dia = (iso) => ["weekday", "day"].map((t) => partes.formatToParts(new Date(iso)).find((x) => x.type === t).value).join(" ");

    const corto = (t, n) => (String(t).length > n ? `${String(t).slice(0, n - 1).trimEnd()}…` : String(t));

    // Lo que espera respuesta, de todos los proyectos: es lo primero que se lee
    function esperando(it) {
      const con = it.proyectos.filter((p) => p.esperan.length);
      const n = con.reduce((a, p) => a + p.esperan.length, 0);
      if (!n) return "";
      return n === 1 ? `Espera tu respuesta: ${corto(con[0].espera, 40)}.` : `${n} esperan tu respuesta; la primera: ${corto(con[0].espera, 40)}.`;
    }

    function frase(it) {
      const p = it.primero;
      if (!p) return "No hay ninguna tarea lista para Claude.";
      return it.encendidas ? `Irá primero: ${p.titulo} (${p.proyecto}).` : `Lo primero en la cola de Claude: ${p.titulo} (${p.proyecto}).`;
    }

    function suscripcion(it) {
      if (it.queda === null) return "No tengo todavía el dato de uso de tu suscripción.";
      if (it.queda === 0) return it.renueva ? `No queda nada de tu suscripción esta semana; se renueva el ${dia(it.renueva)}.` : "No queda nada de tu suscripción esta semana.";
      return it.renueva ? `De tu suscripción queda un ${it.queda} % de la semana; se renueva el ${dia(it.renueva)}.` : `De tu suscripción queda un ${it.queda} % de la semana.`;
    }

    function fila(p) {
      const esperan = p.esperan.length;
      const espera = esperan === 0 ? "" : esperan === 1 ? `Espera tu respuesta: ${p.espera}` : `${esperan} esperan tu respuesta; la primera: ${p.espera}`;
      return { k: p.nombre, v: [p.objetivos.length ? "" : "Sin objetivos", espera].filter(Boolean).join(". ") };
    }
    // Los objetivos van en la foto común a todas las tarjetas (`metas`), no en frases
    const metas = (it) => ({ proyectos: it.proyectos.map((p) => ({ id: p.id, nombre: p.nombre, metas: p.objetivos.map((o) => ({ ...o, estado: "activo" })) })) });

    const lista = (tareas, desde) => tareas.map((t, i) => `${desde + i}. ${corto(t.titulo, 60)} (${t.proyecto})`).join("\n"); // una por línea

    // Lo que va a hacer el lanzador, en orden: solo con las tareas automáticas encendidas
    function plan(p) {
      if (!p) return [];
      const despues = p.despues.length ? lista(p.despues, p.entran.length + 1) : "";
      const mas = p.enCola - p.despues.length;
      return [
        { k: "Ahora", v: `${p.enMarcha} en marcha de ${p.pedidas} a la vez.` },
        p.parado ? { k: "Parado", v: p.parado } : null,
        p.revisiones ? { k: "Primero, revisar", v: p.revisiones === 1 ? "1 tarea terminada: otra conversación la revisa antes de empezar más." : `${p.revisiones} tareas terminadas: se revisan antes de empezar más.` } : null,
        p.entran.length ? { k: "Entran, en orden", v: lista(p.entran, 1) } : null,
        despues ? { k: "Después", v: despues } : null,
        despues && mas > 0 ? { k: "", v: `y ${mas} más` } : null,
        p.libres > 0 ? { k: "Falta trabajo", v: p.libres === 1 ? "Podría empezar 1 tarea más a la vez, pero no hay ninguna lista." : `Podrían empezar ${p.libres} tareas más a la vez, pero no hay ninguna lista.` } : null,
        p.sinCuota ? { k: "Sin cuota de su modelo", v: p.sinCuota === 1 ? "1 tarea" : `${p.sinCuota} tareas` } : null,
        p.noArrancan ? { k: "No pueden arrancar", v: p.noArrancan } : null,
      ].filter(Boolean);
    }

    const contestar = (ctx, c, primero, texto) => ({ texto, commit: (s) => ctx.apiSeguro("/api/rumbo/carta", { metodo: "PUT", cuerpo: { periodo: c.dato.id, ...(primero ? { primero } : {}) }, etiqueta: "Respuesta", seguir: s }) });

    api.tipo({
      id: "rumbo", nombre: "Rumbo", sello: "#3d5a80", detalle: "Cómo va cada proyecto y qué irá primero", respuestas: ["Visto", "Primero otra"],
      fuentes: [{ clave: "rumbo", fuente: "rumbo" }],
      carta: (it) => ({
        titulo: "Cómo van tus proyectos",
        // Plegada se ven dos líneas: lo que espera respuesta, después la cola y el dato de uso al final
        texto: [esperando(it), frase(it), it.otras.length ? "Si pones otra antes, las demás urgentes de ese proyecto bajan a alta." : "", suscripcion(it)].filter(Boolean).join(" "),
        filas: [...plan(it.plan), ...it.proyectos.map(fila).filter((f) => f.v)],
        metas: metas(it),
        detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null,
      }),
      respuestasDe: (c) => [{ id: "visto", label: "Visto", primaria: true }, ...c.dato.otras.map((t) => ({ id: `primero:${t.id}`, label: `Poner antes «${corto(t.titulo, 24)}»` }))],
      ui: {
        pulgares: true,
        sinAcciones: true,
        alMenu: (r) => r.id.startsWith("primero:"),
        izquierda: "Se da por vista.",
        accion: (ctx, J, c, r) => (r.id.startsWith("primero:")
          // Ya enviada, el ↶ la deshace igual que Ajustes y la carta vuelve
          ? { ...contestar(ctx, c, r.id.slice("primero:".length), "Prioridad cambiada"), inverso: () => ctx.apiSeguro("/api/rumbo/deshacer", { metodo: "POST", cuerpo: { carta: true }, etiqueta: "Deshacer" }) }
          : contestar(ctx, c, null, "Vista")),
        descartar: (ctx, J, c) => contestar(ctx, c, null, "Vista"),
        masTarde: () => true,
      },
    });
  });
})();

// Ajustes › «Rumbo»
(function () {
  const { api, h, poner } = window.SBN;
  const CADA = [["nunca", "Nunca"], ["dia", "Cada día"], [/*id*/"semana", "Cada semana"]];
  const S = { datos: null, guardando: false, aviso: "" };
  const nodo = h("section", { class: "pm ru", "aria-label": "Rumbo", hidden: true });

  async function mandar(ruta, metodo, cuerpo) {
    if (S.guardando) return;
    S.guardando = true; S.aviso = ""; pintar();
    try { S.datos = await api(ruta, { metodo, ...(cuerpo ? { cuerpo } : {}) }); }
    catch (e) { S.aviso = e.status === 0 ? "Sin conexión con el PC: no se ha guardado" : e.message || "No se pudo guardar."; }
    S.guardando = false; pintar();
  }

  function pintar() {
    const d = S.datos;
    nodo.hidden = !d || !d.disponible;
    if (nodo.hidden) return;
    poner(nodo, h("h2", {}, "Rumbo"),
      h("p", { class: "pm-sub" }, "Una carta en el Feed con cómo va cada proyecto, qué espera tu respuesta y qué irá primero. No gasta tu suscripción."),
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Cada cuánto llega la carta" },
        ...CADA.map(([v, rotulo]) => h("button", {
          type: "button", role: "radio", class: v === d.frecuencia ? "on" : "", "aria-checked": String(v === d.frecuencia),
          "aria-disabled": String(S.guardando), onclick: () => { if (v !== d.frecuencia) mandar("/api/rumbo", "PUT", { frecuencia: v }); },
        }, rotulo))),
      d.deshacer ? h("button", { type: "button", class: "btn sm", "aria-disabled": String(S.guardando), onclick: () => mandar("/api/rumbo/deshacer", "POST") }, "Deshacer el último cambio de prioridad") : null,
      S.aviso ? h("p", { class: "pm-aviso mal", role: "alert" }, S.aviso) : null);
  }

  async function cargar() {
    try { S.datos = await api("/api/rumbo"); S.aviso = ""; }
    catch (_) { /* un núcleo sin esta ruta o sin conexión: queda lo que hubiera */ }
    pintar();
  }

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      // Detrás de «Tareas automáticas», que es de lo que habla
      const au = SBAJ.nodo.querySelector(".au");
      if (!nodo.isConnected) { if (au) au.after(nodo); else SBAJ.nodo.append(nodo); }
      cargar();
    };
  }
})();
