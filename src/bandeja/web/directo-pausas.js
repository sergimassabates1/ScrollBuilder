"use strict";
// Pausar y reanudar: se puede parar lo que corre (para liberar memoria) desde «En directo» o desde la
// ficha de la tarea, y «En pausa (n)» lista lo parado con «Reanudar». Datos de `GET /api/directo/mandos` (`pausadas`);
// `POST /api/directo/tareas/<id>/pausar|reanudar`. Los textos que escriben los agentes se pintan con textContent.
// Va por tres ganchos del paquete: `BandejaExt.tarea` (el botón y la etiqueta «en pausa») y una sección de «En directo».
(function () {
  const { api, h, hace, avisoBreve } = BandejaExt;
  const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro();
  const S = { ficha: false, lista: [], ids: new Set(), nodo: null, abierto: true, pide: null };

  // Tras pausar o reanudar: el tablero, lo de «En directo» (lista, círculo, «Te esperan a ti») y la franja de
  // concurrencia piden lo suyo otra vez, sin esperar al refresco de cada 30 s.
  const recargarTablero = () => {
    if (window.SBN && window.SBN.refrescarSecciones) window.SBN.refrescarSecciones("directo");
    if (window.SBN && window.SBN.recargarBandeja) window.SBN.recargarBandeja();
    try { return BandejaExt.recargarTareas(); } catch (_) { return BandejaExt.repintar && BandejaExt.repintar(); }
  };
  const recargarFranja = () => { if (window.SBN_CONC && window.SBN_CONC.recargar) window.SBN_CONC.recargar(); };

  async function cargar() {
    if (S.pide) return S.pide;
    return (S.pide = (async () => {
      try {
        const d = await api("/api/directo/mandos");
        S.lista = Array.isArray(d.pausadas) ? d.pausadas : [];
        S.ids = new Set(S.lista.map((p) => p.task));
        if (d.ficha && !S.ficha) { S.ficha = true; enFicha(); }
        pintar();
      } catch (_) { /* sin dato nuevo: se queda lo que había */ } finally { S.pide = null; }
    })());
  }

  function fila(p) {
    const abrir = h("div", { class: "dx-pt", "data-open": p.task, role: "button", tabindex: "0", "aria-label": `${p.task} ${p.title || ""}` },
      h("span", { class: "id" }, p.task), h("span", { class: "tt" }, p.title || p.task),
      h("span", { class: "dx-pm" }, [p.at ? hace(p.at) : "", p.motivo || ""].filter(Boolean).join(" · ")));
    const b = h("button", { class: "btn sm", type: "button", "data-act": "dxreanudar", "data-id": p.task }, "Reanudar");
    b.addEventListener("click", () => reanudar(p.task));
    return h("div", { class: "dx-pz" }, abrir, b);
  }
  function pintar() {
    if (!S.nodo) return;
    if (!S.lista.length) { S.nodo.replaceChildren(); S.nodo.hidden = true; return; }
    S.nodo.hidden = false;
    const d = h("details", { class: "dx-pausa", "aria-label": "Tareas en pausa" },
      h("summary", {}, h("h4", {}, "En pausa ", h("span", {}, String(S.lista.length)))), ...S.lista.map(fila));
    d.open = S.abierto;
    d.addEventListener("toggle", () => { S.abierto = d.open; });
    S.nodo.replaceChildren(d);
  }

  async function pausar(id) {
    if (!window.confirm(`¿Pausar ${id}? Se para lo que está corriendo y la tarea queda a medias hasta que la reanudes`)) return;
    try {
      const r = await api(`/api/directo/tareas/${encodeURIComponent(id)}/pausar`, { metodo: "POST", cuerpo: {} });
      avisoBreve(`${id} en pausa${r && r.parados ? "" : " (no había nada corriendo)"}`);
    } catch (e) { avisoBreve(`No se pudo pausar ${id}: ${e && e.message ? e.message : "error"}`); }
    recargarFranja(); await cargar(); recargarTablero();
  }
  async function reanudar(id) {
    try {
      const r = await api(`/api/directo/tareas/${encodeURIComponent(id)}/reanudar`, { metodo: "POST", cuerpo: {} });
      avisoBreve(r && r.reanudada ? /*tr*/`${id} reanudada` : `${id}: quitada de la pausa`);
    } catch (e) { avisoBreve(`No se pudo reanudar ${id}: ${e && e.message ? e.message : "error"}`); }
    recargarFranja(); await cargar(); recargarTablero();
  }

  // Se puede pausar lo que corre y aún no entregó (una entregada está en revisión).
  const pausable = (t) => t && t.status === "running" && !(t.lane && t.lane.entregada) && !S.ids.has(t.id);
  // «Pausar» en la ficha y la etiqueta «en pausa», solo si la web del paquete no los pone ya (`ficha`)
  const enFicha = () => BandejaExt.tarea({
    etiqueta: (t) => (S.ids.has(t.id) ? { texto: "en pausa", titulo: "La pausaste; se reanuda desde «En directo»" } : null),
    accion: (t) => (pausable(t)
      ? { texto: "Pausar", titulo: "Parar lo que corre y dejarla a medias", alPulsar: () => pausar(t.id) }
      : null),
  });

  BandejaExt.seccion("directo", {
    id: "pausas",
    orden: 35, // tras los runs vivos, antes de «Te esperan a ti»
    montar(donde) {
      if (!donde) return;
      if (!S.nodo) S.nodo = h("div", { class: "dx-pausas" });
      donde.replaceChildren(S.nodo);
      pintar();
      if (dentro()) cargar();
    },
    cambios(lista) { if (Array.isArray(lista) && lista.some(([c]) => c === "pausas")) cargar(); },
    refrescar: () => cargar(),
  });
  // La etiqueta «en pausa» de las filas necesita saber las pausadas aunque «En directo» no esté abierto.
  setTimeout(() => { if (dentro()) cargar(); }, 1500);
})();
