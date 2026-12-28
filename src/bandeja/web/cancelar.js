"use strict";
// Cancelar una tarea: la confirmación en el sitio (sin modal), la llamada al servidor y el
// aviso «Deshacer». La usan las filas de «En directo» (`SBT.fila`) y la ficha de la tarea (`BandejaExt.tarea`, al final de este fichero). La primera mitad es
// pura (tests/test_cancelar_js.py con Node); la segunda, DOM. Los textos que escriben los agentes no pasan por aquí: solo
// el id (que se pinta con textContent) y el motivo que escribe la persona (se manda como texto, nunca como HTML).
(function (root) {
  const MOTIVO_MAX = 500;
  const num = (v) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? Math.floor(v) : 0);
  const plural = (n, a, b) => `${n} ${n === 1 ? a : b}`;

  const pregunta = (id) => `¿Cancelar ${id}?`;
  // Lo que pasa con las que esperan a esta: la frase que se lee antes de elegir.
  const efecto = (n) => {
    n = num(n);
    return n
      ? `${plural(n, "tarea espera", "tareas esperan")} a esta: elige si dejan de esperarla o seguirán bloqueadas.`
      : "Ninguna tarea la espera: no cambia nada más.";
  };
  const OPCIONES = (n, cascada) => {
    n = num(n);
    const c = Math.max(num(cascada), n);
    return [
      { v: "mantener", t: "Dejarlas bloqueadas", d: /*tr*/`${plural(n, "seguirá bloqueada", "seguirán bloqueadas")} hasta que decidas qué hacer` },
      { v: "quitar", t: "Quitarles el bloqueo", d: /*tr*/`${plural(n, "queda sin este bloqueo", "quedan sin este bloqueo")} (las que no esperen a nadie más pueden arrancar)` },
      { v: "cancelar", t: "Cancelarlas también", d: /*tr*/`${plural(c, "tarea se cancela", "tareas se cancelan")} con esta (también las que cuelgan de ellas) y se puede deshacer` },
    ];
  };
  // La línea bajo la pregunta en una fila: lo que arrastra cancelar, solo si arrastra algo.
  const efectoEnFila = (n, corre) => {
    n = num(n);
    return [corre ? "Se para lo que está haciendo." : "", n ? `${plural(n, "tarea la espera y queda bloqueada", "tareas la esperan y quedan bloqueadas")}.` : ""].filter(Boolean).join(" ");
  };
  const cuerpo = (version, motivo, dependientes) => {
    const c = { if_version: version, dependientes: ["mantener", "quitar", "cancelar"].includes(dependientes) ? dependientes : "mantener" };
    const m = String(motivo || "").replace(/\s+/g, " ").trim().slice(0, MOTIVO_MAX);
    if (m) c.motivo = m;
    return c;
  };
  // El aviso que sigue a cancelar, con lo que pasó con las dependientes.
  // Si no se pudo cerrar lo que Claude dejó en segundo plano, se dice: sigue en marcha aunque la tarea esté cancelada.
  const textoHecho = (id, r) => (r && r.sinParar ? `${textoCancelada(id, r)}. ${/*tr*/"Ojo: no se pudo cerrar lo que Claude dejó en segundo plano; puede seguir en marcha."}` : textoCancelada(id, r));
  const textoCancelada = (id, r) => {
    const d = (r && r.dependientes) || {};
    const n = Array.isArray(d.ids) ? d.ids.length : 0;
    if (!n) return /*tr*/`${id} cancelada`;
    if (d.accion === "cancelar") return `${id} cancelada, y ${plural(n, "tarea más", "tareas más")}`;
    if (d.accion === "quitar") return /*tr*/`${id} cancelada · ${plural(n, "tarea sin su bloqueo", "tareas sin su bloqueo")}`;
    return /*tr*/`${id} cancelada`;
  };
  // Lo que se ve en la ficha de una cancelada: quién, cuándo y por qué.
  // `persona`: cómo llamar a quien usa la bandeja, si la instalación lo dice; sin él, «ti».
  const textoMotivo = (c, persona) => {
    if (!c || typeof c !== "object") return "";
    const m = typeof c.motivo === "string" && c.motivo ? c.motivo : "sin motivo escrito";
    const quien = c.by === "yo" || !c.by ? persona || "" : c.by;
    const dia = c.at ? String(c.at).slice(0, 10) : "";
    if (quien) return dia ? `Cancelada por ${quien} el ${dia}: ${m}` : `Cancelada por ${quien}: ${m}`;
    return dia ? `Cancelada por ti el ${dia}: ${m}` : `Cancelada por ti: ${m}`;
  };

  const API = { MOTIVO_MAX, pregunta, efecto, efectoEnFila, OPCIONES, cuerpo, textoHecho, textoMotivo };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
  let UID = 0;

  // Un aviso con «Deshacer» durante unos segundos (el toast del tablero dura 5; aquí 8: hay que leer qué pasó con las demás).
  function toastDeshacer(msg, fn, ms = 8000) {
    const t = h("div", { class: "toast undo", role: "status" }, h("span", {}, msg));
    const b = h("button", { type: "button" }, "Deshacer");
    b.addEventListener("click", () => { t.remove(); fn(); });
    t.append(b);
    document.body.appendChild(t);
    setTimeout(() => t.remove(), ms);
  }

  // La confirmación: pregunta, qué hacer con las dependientes (solo si las hay), motivo opcional y los dos botones.
  // `estado` ({motivo, dependientes}) lo guarda quien la pinta, para no perder lo escrito si repinta.
  function formulario({ id, dependen, cascada, estado, enviando, cargando, error, onConfirmar, onVolver }) {
    const n = num(dependen), uid = `cnc${++UID}`;
    const motivo = h("input", { type: "text", id: `${uid}-m`, class: "cnc-motivo", maxlength: String(MOTIVO_MAX), placeholder: "Motivo (opcional)", value: estado.motivo || "", "aria-label": `Motivo para cancelar ${id} (opcional)` });
    motivo.addEventListener("input", () => { estado.motivo = motivo.value; });
    const hijos = [h("p", { class: "cnc-q", id: `${uid}-t` }, pregunta(id)), h("p", { class: "cnc-e" }, efecto(n))];
    if (n) {
      hijos.push(h("fieldset", { class: "cnc-op" }, h("legend", {}, "Las que la esperan"),
        ...OPCIONES(n, cascada).map((o) => {
          const r = h("input", { type: "radio", name: `${uid}-d`, value: o.v });
          if ((estado.dependientes || "mantener") === o.v) r.checked = true;
          r.addEventListener("change", () => { estado.dependientes = o.v; });
          return h("label", { class: "cnc-o" }, r, h("span", {}, h("b", {}, o.t), h("small", {}, o.d)));
        })));
    }
    hijos.push(motivo);
    if (error) hijos.push(h("p", { class: "cnc-err", role: "alert" }, error));
    const ok = h("button", { type: "button", class: "cnc-ok", disabled: !!(enviando || cargando) }, enviando ? "Cancelando…" : "Cancelar tarea");
    const no = h("button", { type: "button", class: "cnc-no", disabled: !!enviando }, "Volver");
    ok.addEventListener("click", () => onConfirmar({ motivo: motivo.value, dependientes: estado.dependientes || "mantener" }));
    no.addEventListener("click", onVolver);
    hijos.push(h("div", { class: "cnc-btns" }, ok, no));
    const f = h("div", { class: "cnc", role: "group", "aria-labelledby": `${uid}-t`, "data-cancelar": id }, ...hijos);
    f.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !enviando) { ev.stopPropagation(); onVolver(); } });
    return f;
  }

  // Cancela en el servidor y avisa con «Deshacer». Devuelve el resultado; quien llama repinta con `alCambiar`.
  async function cancelar(id, version, { motivo, dependientes }, alCambiar) {
    const r = await api(`/api/tareas/${encodeURIComponent(id)}/cancelar`, { metodo: "POST", cuerpo: cuerpo(version, motivo, dependientes) });
    toastDeshacer(textoHecho(id, r), async () => {
      try { await api(`/api/tareas/${encodeURIComponent(id)}/descancelar`, { metodo: "POST", cuerpo: {} }); } catch (e) { /* se repinta igual con lo que haya */ }
      alCambiar();
    }, r && r.sinParar ? 20000 : undefined);
    alCambiar();
    return r;
  }
  const reabrir = (id) => api(`/api/tareas/${encodeURIComponent(id)}/descancelar`, { metodo: "POST", cuerpo: {} });
  const mensajeError = (e) => (e && e.status === 409 ? "La tarea cambió mientras decidías: vuelve a abrir y repasa." : e && e.status === 400 ? (e.message || "No se puede cancelar.") : "No se ha cancelado: sin conexión o error del servidor.");

  root.SBN_CANCELAR = { formulario, cancelar, reabrir, toastDeshacer, mensajeError, _puro: API };

  // --- la ✕ de las filas de «En directo» ------------------------------------------------
  // Dos toques: ✕ y «Sí, cancelar», en la misma fila. Las que la esperan quedan bloqueadas (el resto de opciones, en la
  // ficha). El estado vive aquí, no en el DOM: las tres listas se repintan solas.
  let fila = null; // {k, id, corre, version, dependen, enviando, error}
  let foco = ""; // lo último enfocado de una fila ("k|x", "k|si", "k|no"): el repintado no lo pierde
  const escH = (v) => String(v).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const enDom = (marca) => {
    const [k, cual] = marca.split("|");
    return document.querySelector(`[data-cnc="${cual}"][data-cnc-k="${CSS.escape(k)}"]`);
  };
  const enfocar = (marca) => { foco = marca; const n = enDom(marca); if (n) n.focus({ preventScroll: true }); };
  root.SBN_CANCELAR.abierta = (k) => !!(fila && fila.k === k);
  root.SBN_CANCELAR.enFila = (k) => {
    if (!fila || fila.k !== k) return "";
    const nota = fila.error || efectoEnFila(fila.dependen, fila.corre);
    const b = (cual, texto, no) => `<button class="dx-${cual}" type="button" data-cnc="${cual}" data-cnc-k="${escH(k)}"${no ? " disabled" : ""}>${texto}</button>`;
    return `<div class="dx-cnc" role="group" aria-label="${escH(pregunta(fila.id))}"><p${fila.error ? ' class="mal" role="alert"' : ""}><b>${escH(pregunta(fila.id))}</b>${nota ? `<small>${escH(nota)}</small>` : ""}</p>${b("si", fila.enviando ? "Cancelando…" : "Sí, cancelar", fila.enviando || fila.version === undefined)}${b("no", "No", fila.enviando)}</div>`;
  };

  let recargando = null;
  const recargarTodo = () => {
    const uno = (f) => Promise.resolve(f).catch(() => null);
    recargando = Promise.all([root.SBN_HUMANO && uno(root.SBN_HUMANO.recargar()), root.SBN_RUNS && uno(root.SBN_RUNS.recargar()), uno(root.BandejaExt.recargarTareas())]).then(repintar);
    return recargando;
  };
  async function leer(f) {
    try { Object.assign(f, await dependientes(f.id)); } catch (e) { f.error = mensajeError(e); }
    if (fila === f) repintar();
  }
  function cerrar() { const k = fila && fila.k; fila = null; repintar(); if (k) enfocar(`${k}|x`); }
  async function confirmar() {
    const f = fila;
    if (!f || f.enviando || f.version === undefined) return;
    f.enviando = true; f.error = ""; repintar();
    try {
      await cancelar(f.id, f.version, { dependientes: "mantener" }, recargarTodo);
    } catch (e) {
      f.enviando = false; f.error = mensajeError(e);
      if (e && e.status === 409) await leer(f);
      repintar();
      return;
    }
    // El foco no cae al body: pasa a la ✕ de la fila de al lado en la misma lista.
    const lista = f.k.split(":")[0] + ":";
    const xs = [...document.querySelectorAll('[data-cnc="x"]')].filter((n) => n.dataset.cncK.startsWith(lista));
    const i = xs.findIndex((n) => n.dataset.cncK === f.k);
    const sig = xs[i + 1] || xs[i - 1];
    await recargando;
    if (fila === f) fila = null;
    repintar();
    if (sig) enfocar(`${sig.dataset.cncK}|x`);
  }
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest && ev.target.closest("[data-cnc]");
    if (!b) return;
    const k = b.dataset.cncK;
    if (fila && fila.enviando) return; // hasta que conteste el servidor no se cierra ni se abre otra: su error tiene que verse
    if (b.dataset.cnc === "si") confirmar();
    else if (b.dataset.cnc === "no" || (fila && fila.k === k)) cerrar();
    else {
      const f = (fila = { k, id: b.dataset.id, corre: "corre" in b.dataset, dependen: 0, enviando: false, error: "" });
      repintar();
      enfocar(`${k}|no`);
      leer(f);
    }
  });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && fila && !fila.enviando && ev.target.closest && ev.target.closest(".dx-fila")) { ev.stopPropagation(); cerrar(); } }, true);
  document.addEventListener("focusin", (ev) => { const d = ev.target.dataset || {}; foco = d.cnc ? `${d.cncK}|${d.cnc}` : ""; });
  document.addEventListener("pointerdown", (ev) => { if (!(ev.target.closest && ev.target.closest("[data-cnc]"))) foco = ""; });
  new MutationObserver(() => {
    if (!foco || (document.activeElement && document.activeElement !== document.body)) return;
    const n = enDom(foco);
    if (n && !n.disabled) n.focus({ preventScroll: true });
  }).observe(document.body, { childList: true, subtree: true });

  // --- la ficha de la tarea ------------------------------------------------------------------------
  // El paquete deja que una extensión añada a las tareas botones, etiquetas y paneles (`BandejaExt.tarea`): «Cancelar
  // tarea» (abre la confirmación dentro de la ficha, sin modal; no hay nada que cancelar en una hecha o cancelada) y, en
  // una cancelada, el motivo (etiqueta y banda) y «Reabrir».
  const estado = (t) => (t && (t.status || t.st)) || "";
  const motivoDe = (t) => textoMotivo(t.cancelada, root.BandejaExt.persona && root.BandejaExt.persona());
  const recargarTablero = () => {
    if (root.SBN_HUMANO) root.SBN_HUMANO.recargar(); // el panel «Te esperan a ti» también cambia
    try { return root.BandejaExt.recargarTareas(); } catch (_) { return root.BandejaExt.repintar && root.BandejaExt.repintar(); }
  };
  const repintar = () => { try { root.BandejaExt.repintar(); } catch (_) { /* nada */ } };
  // Las tareas abiertas que esperan a `t` (y, en cascada, las que cuelgan de ellas): sale de `/api/tareas`.
  async function dependientes(id) {
    const docs = await api("/api/tareas");
    const abiertas = docs.map((d) => ({ id: d.id, bloq: d.data.blockedBy || [], st: d.data.status, version: d.version }))
      .filter((x) => x.st !== "done" && x.st !== "cancelled");
    const directas = abiertas.filter((x) => x.id !== id && x.bloq.includes(id));
    const v = new Set(), pila = [id];
    while (pila.length) {
      const a = pila.pop();
      for (const x of abiertas) if (x.id !== id && !v.has(x.id) && x.bloq.includes(a)) { v.add(x.id); pila.push(x.id); }
    }
    return { dependen: directas.length, cascada: v.size, version: (docs.find((d) => d.id === id) || {}).version };
  }

  // La confirmación abierta en la ficha: {id, motivo, dependientes, enviando, error, enfocado, dependen, cascada, version}.
  // Vive aquí (no en el DOM) porque la ficha se repinta entera con cada refresco de datos.
  let abierta = null;
  const botonDeLaFicha = () => [...document.querySelectorAll(".sheet .sh-acts button")].find((b) => b.textContent === /*tr*/"Cancelar tarea");
  async function alternarConfirmacion(t) {
    if (abierta && abierta.id === t.id) { abierta = null; repintar(); return; }
    const c = (abierta = { id: t.id, motivo: "", dependientes: "mantener", enviando: false, error: "", enfocado: false, dependen: 0, cascada: 0, version: t.version });
    repintar();
    // La ficha no trae la versión de la tarea: hasta tenerla (y saber quién la espera) no se puede confirmar.
    try { Object.assign(c, await dependientes(t.id)); } catch (e) { c.error = mensajeError(e); }
    if (abierta === c) actualizar(t, c);
  }
  // La ficha no se repinta con el cursor en un campo de texto (y el motivo lo tiene): se cambia solo la confirmación.
  function actualizar(t, c) {
    const viejo = document.getElementById("cnc-host");
    if (!viejo) { repintar(); return; }
    const escribiendo = viejo.contains(document.activeElement) && document.activeElement.classList.contains("cnc-motivo");
    const nuevo = confirmacion(t, c);
    viejo.replaceWith(nuevo);
    if (!escribiendo) return;
    const m = nuevo.querySelector(".cnc-motivo");
    m.focus({ preventScroll: true });
    m.setSelectionRange(m.value.length, m.value.length);
  }
  function confirmacion(t, c) {
    const volver = () => {
      abierta = null; repintar();
      setTimeout(() => { const b = botonDeLaFicha(); if (b) b.focus(); }, 0);
    };
    const confirmar = async (v) => {
      c.enviando = true; c.error = ""; repintar();
      try { await cancelar(t.id, c.version, v, recargarTablero); abierta = null; }
      catch (e) {
        c.enviando = false; c.error = mensajeError(e);
        if (e && e.status === 409) { try { Object.assign(c, await dependientes(t.id)); } catch (_) { /* nada */ } }
      }
      repintar();
    };
    const caja = h("div", { id: "cnc-host" }, formulario({
      id: t.id, dependen: c.dependen, cascada: c.cascada, estado: c, enviando: c.enviando, cargando: c.version === undefined, error: c.error, onVolver: volver, onConfirmar: confirmar,
    }));
    if (!c.enfocado) { // el foco va al motivo (o a la primera opción) cuando la ficha ya tiene el panel puesto
      c.enfocado = true;
      setTimeout(() => { const f = document.querySelector("#cnc-host .cnc-motivo, #cnc-host .cnc-o input"); if (f) f.focus({ preventScroll: true }); }, 0);
    }
    return caja;
  }
  root.BandejaExt.tarea({
    etiqueta: (t) => (estado(t) === "cancelled" ? { texto: /*tr*/"cancelada", titulo: motivoDe(t) } : null),
    accion: (t, donde) => {
      if (donde !== "ficha") return null;
      const e = estado(t);
      if (e === "cancelled") {
        return { texto: "Reabrir", titulo: motivoDe(t), alPulsar: () => {
          reabrir(t.id).then(() => root.BandejaExt.avisoBreve && root.BandejaExt.avisoBreve(/*tr*/`${t.id} reabierta`))
            .catch((err) => root.BandejaExt.avisoBreve && root.BandejaExt.avisoBreve(`No se pudo reabrir ${t.id}: ${err && err.message ? err.message : "error"}`))
            .finally(recargarTablero);
        } };
      }
      if (e === "done") return null;
      return { texto: "Cancelar tarea", titulo: "Cancelar esta tarea y decidir qué pasa con las que la esperan", peligro: true, alPulsar: () => alternarConfirmacion(t) };
    },
    panel: (t) => {
      if (abierta && abierta.id !== t.id) abierta = null; // la confirmación es de la ficha que la abrió
      const nodos = [];
      if (abierta && abierta.id === t.id && estado(t) !== "cancelled") nodos.push(confirmacion(t, abierta));
      if (estado(t) === "cancelled") nodos.push(h("div", { class: "cnc-hecha" }, h("span", {}, motivoDe(t))));
      return nodos;
    },
  });
})(typeof window !== "undefined" ? window : globalThis);
