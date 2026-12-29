"use strict";
// «Tareas automáticas» (En directo, arriba del todo): encenderlas, elegir en qué proyectos y cuántas a la vez.
// Apagadas sale abierta: la franja y el Automode se esconden sin ningún proyecto encendido, y sin esto no habría
// desde dónde encenderlas. Encendidas es una línea con «Cambiar». Nada se guarda hasta pulsar el botón: gastan la
// suscripción. Lo demás (reparto, topes, foco) sigue en Ajustes, con las mismas rutas (`/api/automaticas`). Con
// otro lanzador no sale. textContent siempre.
(function () {
  const { api, h } = window.BandejaExt;
  const S = { nodo: null, d: null, sel: null, n: null, abierto: false, todos: false, guardando: false, error: "", pide: null, reloj: null, vez: 0 };
  const VISIBLES = 3; // de entrada; los encendidos y los que tienen algo listo salen siempre

  const activos = () => S.d.proyectos.filter((p) => p.activo);
  const elegidos = () => S.sel || new Set(activos().map((p) => p.id));
  // Cuántas a la vez valen ahora; apagadas, se propone la media que la persona ya tuviera puesta.
  const vigente = () => {
    const c = S.d.concurrencia;
    if (c.max !== null) return c.max;
    return activos().length ? S.d.aLaVez : Math.max(S.d.aLaVez, c.media || 0);
  };
  const cuantas = () => Math.max(1, S.n === null ? vigente() : S.n);
  const techo = () => (S.d.concurrencia.techo === null ? S.d.limite : S.d.concurrencia.techo);
  const parado = (p) => S.d.pausa.todo || (S.d.pausa.scopes || []).includes(p.id);

  function situacion(p) {
    if (parado(p)) return "En pausa";
    if (!p.listas) return "Ninguna lista";
    return p.listas === 1 ? "1 tarea lista" : `${p.listas} tareas listas`;
  }

  function fila(p, sel) {
    const on = sel.has(p.id);
    return h("li", { class: "au-fila" },
      h("span", { class: "au-punto", style: /^#[0-9a-f]{3,8}$/i.test(p.color || "") ? `background:${p.color}` : "" }),
      h("span", { class: "au-txt" }, h("b", {}, p.nombre), h("small", {}, situacion(p))),
      h("button", {
        type: "button", role: "switch", class: `au-sw${on ? " on" : ""}`, "aria-checked": String(on), "data-foco": `p-${p.id}`,
        "aria-label": `Tareas automáticas en ${p.nombre}`, disabled: S.guardando || null,
        onclick: () => { const s = new Set(elegidos()); if (!s.delete(p.id)) s.add(p.id); S.sel = s; pintar(); },
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))));
  }

  function contador() {
    const n = cuantas(), tope = S.d.concurrencia.tope;
    const boton = (d, texto, rotulo) => h("button", {
      class: "btn", type: "button", "aria-label": rotulo, "data-foco": `n${d}`, disabled: S.guardando || n + d < 1 || n + d > tope || null,
      onclick: () => { S.n = n + d; pintar(); },
    }, texto);
    return h("div", { class: "aut-n" }, h("span", {}, "Como mucho a la vez"),
      h("span", { class: "aut-paso" }, boton(-1, "−", "Una menos a la vez"), h("output", { "aria-live": "polite" }, String(n)), boton(1, "+", "Una más a la vez")));
  }

  function panel(encendidas) {
    const sel = elegidos();
    const orden = [...S.d.proyectos].sort((a, b) => Number(b.activo) - Number(a.activo) || Number(parado(a)) - Number(parado(b)) || b.listas - a.listas);
    const vistos = S.todos ? orden : orden.filter((p, i) => i < VISIBLES || sel.has(p.id) || (p.listas && !parado(p)));
    const quedan = sel.size > 0;
    return h("div", { class: "aut-panel" },
      h("ul", { class: "au-lista" }, ...vistos.map((p) => fila(p, sel))),
      vistos.length < orden.length ? h("button", { class: "hilo-mas", type: "button", "data-foco": "mas", onclick: () => { S.todos = true; pintar(); } }, "Ver más") : null,
      quedan ? contador() : null,
      quedan ? h("p", { class: "aut-nota" }, `Gastan tu suscripción: paran al llegar al ${techo()} % de tu semana.`) : null,
      h("button", {
        class: "btn pri aut-ok", type: "button", "data-foco": "ok", disabled: S.guardando || (!encendidas && !quedan) || null, onclick: guardar,
      }, S.guardando ? "Guardando…" : !encendidas ? "Encender" : quedan ? "Guardar" : "Apagar"));
  }

  function pintar() {
    if (!S.nodo) return;
    const d = S.d;
    S.nodo.hidden = !d || !d.proyectos.length;
    if (S.nodo.hidden) return;
    const a = document.activeElement, foco = S.nodo.contains(a) ? a.dataset.foco : null;
    const on = activos(), encendidas = on.length > 0, abierto = !encendidas || S.abierto;
    const nombres = on.length > 2 ? `${on.length} proyectos` : on.map((p) => p.nombre).join(", ");
    // Con un mínimo puesto, por qué no arrancan ya lo dice «Tu equipo», debajo
    const frase = !encendidas ? "Claude no empieza tareas solo. Elige en qué proyectos." : (!d.concurrencia.min && d.paradoFrase) || "";
    S.nodo.replaceChildren(
      h("header", { class: "aut-cab" },
        h("h2", {}, "Tareas automáticas"),
        h("span", { class: "aut-estado", role: "status" }, encendidas ? `${nombres} · hasta ${vigente()} a la vez` : "Apagadas"),
        encendidas ? h("button", {
          class: "dx-conf", type: "button", "data-foco": "abrir", "aria-expanded": String(abierto),
          onclick: () => { S.abierto = !S.abierto; S.sel = null; S.n = null; S.error = ""; pintar(); },
        }, abierto ? "Cerrar" : "Cambiar") : null),
      ...(frase ? [h("p", { class: "aut-nota" }, frase)] : []),
      ...(abierto ? [panel(encendidas)] : []),
      ...(S.error ? [h("p", { class: "aut-nota aut-mal", role: "alert" }, S.error)] : []));
    if (foco) { const el = S.nodo.querySelector(`[data-foco="${CSS.escape(foco)}"]`); if (el) el.focus({ preventScroll: true }); }
  }

  // Primero cuántas y después dónde: al revés, arrancarían con el número de antes.
  async function guardar() {
    if (S.guardando) return;
    const proyectos = S.d.proyectos.map((p) => p.id).filter((id) => elegidos().has(id)), n = cuantas();
    S.guardando = true; S.error = ""; S.vez++;
    pintar();
    try {
      let d = S.d;
      const version = d.version;
      if (proyectos.length && n !== (d.concurrencia.max === null ? d.aLaVez : d.concurrencia.max)) {
        d = await api("/api/automaticas/concurrencia", { metodo: "PUT", cuerpo: { max: n } });
      }
      S.d = await api("/api/automaticas", { metodo: "PUT", cuerpo: { if_version: version, proyectos, aLaVez: d.aLaVez, limite: d.limite, repartir: d.repartir } });
      S.sel = null; S.n = null; S.abierto = false;
    } catch (e) {
      if (e && e.status === 409) { S.sel = null; S.n = null; }
      S.error = e && e.status === 409 ? "Otra pantalla lo había cambiado: mira cómo queda y vuelve a elegir." : `No se pudo guardar: ${e && e.message ? e.message : "sin conexión"}`;
    }
    S.guardando = false; S.vez++;
    pintar();
    if (S.error) recargar();
    // «Tu equipo» y el Automode aparecen o se van con esto
    else if (window.SBN && window.SBN.refrescarSecciones) window.SBN.refrescarSecciones("directo");
  }

  async function recargar() {
    if (S.pide || S.guardando) return S.pide;
    const vez = S.vez;
    return (S.pide = (async () => {
      const d = await api("/api/automaticas").catch(() => null); // sin dato nuevo se queda lo que había
      S.pide = null;
      if (!d || vez !== S.vez) return; // se guardó algo mientras: esto ya es viejo
      S.d = d.disponible ? d : null;
      pintar();
    })());
  }

  window.BandejaExt.seccion("directo", {
    id: "automaticas",
    orden: 6, // encima del reparto: sin esto encendido, lo demás no hace nada
    montar(donde) {
      if (!donde) return;
      if (!S.nodo) S.nodo = h("section", { class: "aut", "aria-label": "Tareas automáticas", hidden: true });
      const a = document.activeElement, foco = S.nodo.contains(a) ? a : null;
      donde.replaceChildren(S.nodo);
      if (foco) foco.focus({ preventScroll: true });
      pintar(); // los datos pueden haber llegado antes que la caja (`refrescar` corre al entrar)
      if (!S.d) recargar();
    },
    refrescar: () => recargar(),
    cambios(lista) {
      const suyo = lista.some(([c, id]) => c === "config" && /^(automaticas|concurrencia|bloqueos|apagado)$/.test(String(id)));
      if (!suyo || S.reloj || !S.nodo || !S.nodo.isConnected) return;
      S.reloj = setTimeout(() => { S.reloj = null; recargar(); }, 1000);
    },
  });
})();
