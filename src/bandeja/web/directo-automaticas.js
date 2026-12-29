"use strict";
// «Tareas automáticas» (En directo, arriba del todo): encenderlas, elegir en qué proyectos y cuántas a la vez.
// Una línea, también con todas apagadas (la franja y el Automode se esconden entonces, y sin esto no habría desde
// dónde encenderlas); «Encender» o «Cambiar» abre lo demás. Nada se guarda hasta pulsar el botón: gastan la
// suscripción. Va todo en una petición (`PUT /api/automaticas/proyectos`), que no escribe nada si otra pantalla lo
// cambió. Lo demás (reparto, topes, foco) sigue en Ajustes. Con otro lanzador no sale. textContent siempre.
(function () {
  const { api, h } = window.BandejaExt;
  const S = { nodo: null, el: {}, d: null, sel: null, n: null, abierto: false, todos: false, guardando: false, error: "", foco: null, pide: null, reloj: null, vez: 0 };
  const LIMITE_MS = 20000; // una petición que no contesta no deja el bloque en «Guardando…» para siempre
  const RELECTURA_MS = 4000; // tras un guardado fallido el aviso espera a releer: con el PC colgado, 24 s en total
  const CAMBIADO = "Otra pantalla lo había cambiado: mira cómo queda y vuelve a elegir.";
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
        "aria-label": `Tareas automáticas en ${p.nombre}`, "aria-disabled": String(S.guardando),
        onclick: () => { if (S.guardando) return; const s = new Set(elegidos()); if (!s.delete(p.id)) s.add(p.id); S.sel = s; pintar(); },
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))));
  }

  function contador() {
    const n = cuantas(), tope = S.d.concurrencia.tope;
    if (S.el.n.textContent !== String(n)) S.el.n.textContent = String(n);
    const boton = (d, texto, rotulo) => {
      const no = S.guardando || n + d < 1 || n + d > tope;
      return h("button", { class: "btn", type: "button", "aria-label": rotulo, "data-foco": `n${d}`, "aria-disabled": String(no), onclick: () => { if (no) return; S.n = n + d; pintar(); } }, texto);
    };
    return h("div", { class: "aut-n" }, h("span", {}, "Como mucho a la vez"),
      h("span", { class: "aut-paso" }, boton(-1, "−", "Una menos a la vez"), S.el.n, boton(1, "+", "Una más a la vez")));
  }

  function panel(encendidas) {
    const sel = elegidos();
    const orden = [...S.d.proyectos].sort((a, b) => Number(b.activo) - Number(a.activo) || Number(parado(a)) - Number(parado(b)) || b.listas - a.listas);
    const vistos = S.todos ? orden : orden.filter((p, i) => i < VISIBLES || sel.has(p.id) || (p.listas && !parado(p)));
    const quedan = sel.size > 0, no = S.guardando;
    return h("div", { class: "aut-panel" },
      h("ul", { class: "au-lista" }, ...vistos.map((p) => fila(p, sel))),
      vistos.length < orden.length ? h("button", { class: "hilo-mas", type: "button", "data-foco": "mas", onclick: () => { const nueva = orden.find((p) => !vistos.includes(p)); S.todos = true; pintar(); enfocar(`p-${nueva.id}`); } }, "Ver más") : null,
      quedan ? contador() : null,
      quedan ? h("p", { class: "aut-nota" }, `Gastan tu suscripción: paran al llegar al ${techo()} % de tu semana.`) : null,
      // Apagadas y sin nada elegido no sale: apagado parecía un botón bloqueado, y la frase de arriba ya dice qué tocar
      encendidas || quedan ? h("button", {
        class: "btn pri aut-ok", type: "button", "data-foco": "ok", "aria-disabled": String(no), onclick: () => { if (!no) guardar(); },
      }, S.guardando ? "Guardando…" : !encendidas ? "Encender" : quedan ? "Guardar" : "Apagar") : null);
  }

  // El estado y el error son siempre los mismos nodos: un lector de pantalla solo los dice cuando cambian.
  function armar() {
    const e = S.el;
    e.estado = h("span", { class: "aut-estado", role: "status" });
    e.boton = h("button", { class: "dx-conf", type: "button", "data-foco": "abrir", onclick: () => {
      if (S.guardando) return;
      S.abierto = !S.abierto; S.sel = null; S.n = null; S.error = ""; pintar();
    } });
    e.frase = h("p", { class: "aut-nota" });
    e.panel = h("div", {});
    e.n = h("output", { "aria-live": "polite" });
    e.error = h("p", { class: "aut-nota aut-mal", role: "alert" });
    S.nodo = h("section", { class: "aut", "aria-label": "Tareas automáticas", hidden: true },
      h("header", { class: "aut-cab" }, h("h2", {}, "Tareas automáticas"), e.estado, e.boton), e.frase, e.panel, e.error);
    // La vista se rehace entera al repintarse: el foco vuelve a donde estaba, si no se fue a otro sitio.
    S.nodo.addEventListener("focusin", (ev) => { S.foco = ev.target.dataset.foco || null; });
    S.nodo.addEventListener("focusout", () => setTimeout(() => { if (!S.nodo.contains(document.activeElement)) S.foco = null; }, 0));
  }
  const decir = (el, texto) => { if (el.textContent !== texto) el.textContent = texto; el.hidden = !texto; };
  const enfocar = (cual) => { const el = S.nodo.querySelector(`[data-foco="${CSS.escape(cual)}"]`); if (el && !el.hidden) el.focus({ preventScroll: true }); };
  const conFoco = () => (S.nodo.contains(document.activeElement) ? document.activeElement.dataset.foco : null);

  function pintar() {
    if (!S.nodo) return;
    const d = S.d, e = S.el;
    S.nodo.hidden = !d || !d.proyectos.length;
    if (S.nodo.hidden) return;
    const foco = conFoco();
    const on = activos(), encendidas = on.length > 0, abierto = S.abierto;
    const nombres = on.length > 2 ? `${on.length} proyectos` : on.map((p) => p.nombre).join(", ");
    decir(e.estado, encendidas ? `${nombres} · hasta ${vigente()} a la vez` : "Apagadas");
    e.boton.textContent = abierto ? "Cerrar" : encendidas ? "Cambiar" : "Encender";
    e.boton.className = abierto || encendidas ? "dx-conf" : "btn pri aut-abrir";
    e.boton.setAttribute("aria-expanded", String(abierto));
    // Con un mínimo puesto, por qué no arrancan ya lo dice «Tu equipo», debajo
    const apagadas = elegidos().size ? "Falta pulsar «Encender»." : "Claude no empieza tareas solo. Elige un proyecto y pulsa «Encender».";
    decir(e.frase, !encendidas ? (abierto ? apagadas : "") : (!d.concurrencia.min && d.paradoFrase) || "");
    e.panel.replaceChildren(...(abierto ? [panel(encendidas)] : []));
    decir(e.error, S.error);
    if (!foco || conFoco() === foco) return;
    // Si el control ya no está (un choque vació lo elegido y «Encender» se fue), al primer interruptor, no a la nada
    const sigue = S.nodo.querySelector(`[data-foco="${CSS.escape(foco)}"]`);
    const otro = S.nodo.querySelector('[role="switch"]');
    enfocar(sigue || !otro ? foco : otro.dataset.foco);
  }

  const mismos = (d, ids) => d.proyectos.filter((p) => p.activo).map((p) => p.id).join() === ids.join();
  const soltar = () => { S.sel = null; S.n = null; };

  async function guardar() {
    if (S.guardando) return;
    const visto = S.d.concurrencia.max, n = cuantas(), sel = elegidos();
    const proyectos = S.d.proyectos.map((p) => p.id).filter((id) => sel.has(id));
    const cambia = proyectos.length > 0 && n !== (visto === null ? S.d.aLaVez : visto);
    S.guardando = true; S.error = ""; S.vez++;
    pintar();
    let dudoso = false;
    try {
      S.d = await api("/api/automaticas/proyectos", { metodo: "PUT", limiteMs: LIMITE_MS, cuerpo: { if_version: S.d.version, proyectos, maxVisto: visto, ...(cambia ? { max: n } : {}) } });
      soltar(); S.abierto = false;
    } catch (e) {
      const st = e ? e.status : 0;
      if (st === 409) { soltar(); S.error = CAMBIADO; } else if (!st || st >= 502) { dudoso = true; S.error = "Sin conexión con el PC: no se ha guardado"; } else S.error = e.message || "No se pudo guardar.";
    }
    if (S.error) {
      const d = await leer(RELECTURA_MS); // sin soltar los controles: lo que se tocara ahora sería sobre lo de antes
      // Se cortó la respuesta, no el guardado: lo que hay ya es lo que se pidió
      if (d && dudoso && mismos(d, proyectos) && (!cambia || d.concurrencia.max === n)) { soltar(); S.abierto = false; S.error = ""; }
      if (d !== undefined) adoptar(d);
    }
    S.guardando = false; S.vez++;
    const foco = conFoco();
    pintar();
    if (S.error) return;
    if (foco) enfocar("abrir");
    // «Tu equipo» y el Automode aparecen o se van con esto
    if (window.SBN && window.SBN.refrescarSecciones) window.SBN.refrescarSecciones("directo");
  }

  // Lo elegido a medias era sobre otra cosa: no se guarda encima de lo que cambió otra pantalla
  function adoptar(d) {
    if (d && S.d && (S.sel || S.n !== null) && (d.version !== S.d.version || d.concurrencia.max !== S.d.concurrencia.max)) { soltar(); S.error = CAMBIADO; }
    S.d = d;
  }

  const leer = (limiteMs = LIMITE_MS) => api("/api/automaticas", { limiteMs }).then((d) => (d.disponible ? d : null)).catch(() => undefined);
  async function recargar() {
    if (S.pide || S.guardando) return S.pide;
    const vez = S.vez;
    return (S.pide = (async () => {
      const d = await leer();
      S.pide = null;
      if (d === undefined || vez !== S.vez) return; // sin dato nuevo se queda lo que había; si se guardó mientras, esto es viejo
      adoptar(d);
      pintar();
    })());
  }

  window.BandejaExt.seccion("directo", {
    id: "automaticas",
    orden: 6, // encima del reparto: sin esto encendido, lo demás no hace nada
    montar(donde) {
      if (!donde) return;
      if (!S.nodo) armar();
      const foco = S.foco;
      donde.replaceChildren(S.nodo);
      pintar();
      if (foco && document.activeElement === document.body) enfocar(foco); // los datos pueden haber llegado antes que la caja (`refrescar` corre al entrar)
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
