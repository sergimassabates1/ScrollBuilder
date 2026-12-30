"use strict";
// «El hilo» (En directo, arriba del todo): la semana de la suscripción en una línea fina por proyecto. A la
// izquierda, lo usado; encima de la línea, el nombre y lo asignado, que se cambia arrastrando el punto y se
// guarda al soltar (`PUT /api/directo/semana/{id}`). Tocar el número o el nombre abre su detalle. Todas las
// líneas van de 0 al techo de la semana, así que se comparan entre sí; con el punto al final no hay límite.
// Datos: `GET /api/directo/semana`. Lo usado en total no se repite: está en la barra de arriba (móvil) o en la franja (PC).
// Sin dato de uso no sale y quedan los controles de siempre.
// La primera mitad es pura (tests/test_directo_hilo_js.py, con Node); la segunda, DOM con textContent.
(function (root) {
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  // De entrada, solo los dos con más asignado (el servidor los da en orden); los demás, tras «Ver los N proyectos».
  const VISIBLES = 2;

  // Hasta dónde llegan las líneas: el techo o, si ya se ha pasado, lo usado.
  const escala = (d) => Math.max(1, Math.ceil(Math.max(num(d.techo) || 100, num(d.u) || 0)));
  const cifra = (v) => (v > 0 && v < 1 ? "<1" : String(Math.round(v)));
  const ancho = (v, max) => Math.max(0, Math.min(100, (v / max) * 100));
  // El % de una posición X; en el final de la línea, null: sin límite (si se puede quitar).
  function limiteDeX(x, izq, w, max, quitable) {
    const v = Math.round((w > 0 ? Math.max(0, Math.min(1, (x - izq) / w)) : 0) * max);
    return v >= max && quitable ? null : v;
  }
  // Flechas ±1, página ±10, Inicio y Fin; undefined si la tecla no es suya.
  function limiteDeTecla(tecla, v, max, quitable) {
    const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 10, PageDown: -10 }[tecla];
    if (d === undefined && tecla !== "Home" && tecla !== "End") return undefined;
    const n = tecla === "Home" ? 0 : tecla === "End" ? max : Math.max(0, Math.min(max, Math.round(v === null ? max : v) + d));
    return n >= max && quitable ? null : n;
  }
  const alTope = (p) => p.limite !== null && p.limite !== undefined && p.pct >= p.limite;

  // En un reparto las partes suman el techo: al redondear, el sobrante va a los mayores restos y lo siguen
  // sumando. Si no suman el techo (uno a medio mover) o alguno es menor de 1, se quedan como están.
  function enteros(vs, total) {
    const suma = vs.reduce((a, v) => a + v, 0);
    if (Math.abs(suma - total) > 0.05 * vs.length + 1e-9 || vs.some((v) => v > 0 && v < 1)) return vs;
    const r = vs.map(Math.floor);
    const sobra = Math.round(total) - r.reduce((a, v) => a + v, 0);
    vs.map((v, i) => [v - r[i], i]).sort((a, b) => b[0] - a[0] || a[1] - b[1]).slice(0, Math.max(0, sobra)).forEach(([, i]) => { r[i] += 1; });
    return r;
  }

  // `ps` en el orden de `ids`; los que no estaban, al final.
  function enSuSitio(ps, ids) {
    const sitio = (p) => { const i = ids.indexOf(p.id); return i < 0 ? ids.length : i; };
    return [...ps].sort((a, b) => sitio(a) - sitio(b));
  }

  const API = { enSuSitio, enteros, escala, cifra, ancho, limiteDeX, limiteDeTecla, alTope };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h, avisoBreve } = root.BandejaExt;
  const S = { nodo: null, d: null, abierto: null, tareas: null, todos: false, local: {}, mano: null, sucios: new Set(), enviando: null, pide: null, reloj: null, espera: {}, vez: 0, foco: null };
  const color = (c) => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c || "")) ? c : "var(--muted)");
  const hay = () => !!(S.d && num(S.d.u) !== null && Array.isArray(S.d.proyectos));
  // `partes`: el punto es lo que le toca del reparto, que no frena; los demás se reajustan al moverlo.
  const partes = () => !!(S.d && S.d.partes);
  const libre = (v) => v === null || (partes() && v === 0);
  const dicho = (v) => (v === null ? "sin límite" : !partes() ? /*tr*/`hasta ${cifra(v)} %` : v === 0 ? "fuera del reparto" : /*tr*/`su parte, ${cifra(v)} %`);
  const limite = (p) => (p.id in S.local ? S.local[p.id] : num(p.limite));

  const asignado = (lim, oculto) => (oculto ? "–" : lim === null ? "sin límite" : `${cifra(lim)} %`);
  const conAsignado = () => S.d.limitable || S.d.proyectos.some((p) => limite(p) !== null || p.conLimite);
  const usado = (v) => [cifra(v), h("small", {}, " %")];

  // Las tareas automáticas (directo-automaticas.js): sin ellas (otro lanzador), el hilo es el de siempre.
  const auto = () => root.SBN_AUTO || null;
  const autos = () => (auto() ? auto().proyectos() : []);
  // Sin dato de uso todavía no hay líneas, pero los interruptores tienen que estar
  const falla = () => !!(auto() && auto().fallo());
  const visible = () => hay() || autos().length > 0 || falla();
  const enPausaDe = (id) => {
    const pausa = auto() && auto().proyecto(id) ? auto().pausa() : null;
    if (pausa) return pausa.todo || pausa.scopes.includes(id);
    return !!(root.SBN_BLOQUEOS && root.SBN_BLOQUEOS.bloqueado(id));
  };
  function ayudaDe() {
    const punto = !hay() || !S.d.limitable ? "" : partes() ? (num(S.d.techo) !== null && S.d.techo < 100 ? /*tr*/`Punto: se reparte el ${cifra(S.d.techo)} %, tu techo.` : "Punto: cuánto le toca.") : "Punto: hasta dónde gasta.";
    if (!autos().length) return !S.d.limitable ? "Lo que ha usado cada uno esta semana." : partes() ? (num(S.d.techo) !== null && S.d.techo < 100 ? /*tr*/`Arrastra el punto: se reparte el ${cifra(S.d.techo)} %, tu techo.` : "Arrastra el punto: cuánto le toca a cada proyecto.") : "Arrastra el punto: hasta dónde puede gastar cada proyecto.";
    const encendidos = autos().filter((p) => p.activo);
    if (!encendidos.length) return "Enciende un proyecto y Claude hará solo sus tareas. Gasta tu suscripción.";
    // Sin líneas las filas van plegadas: se dice cuáles están encendidos
    if (!hay()) return encendidos.map((p) => p.nombre).join(", ");
    return h("span", {}, h("span", {}, "Interruptor: Claude trabaja solo."), punto ? " " : null, punto ? h("span", {}, punto) : null);
  }

  function cabecera() {
    if (!hay()) {
      return h("header", { class: "hilo-cab" },
        h("div", { class: "hilo-tit" }, h("h2", {}, "Tareas automáticas"), S.modo || null,
          h("button", { class: "dx-conf", type: "button", "data-mas": "1", "aria-expanded": String(S.todos), onclick: () => { S.todos = !S.todos; pintar(); } }, S.todos ? "Cerrar" : "Elegir proyectos")),
        h("p", {}, ayudaDe()), frase());
    }
    const titulo = !conAsignado() ? "Uso por proyecto" : partes() ? "Reparto de la suscripción" : "Límite por proyecto";
    return h("header", { class: "hilo-cab" },
      h("div", { class: "hilo-tit" }, h("h2", {}, titulo), S.modo || null),
      h("p", {}, ayudaDe()),
      frase(),
      h("div", { class: "hilo-cols", "aria-hidden": "true" }, h("span", {}, "Usado"), conAsignado() ? h("span", {}, partes() ? "Asignado" : "Límite") : null));
  }

  const frase = () => (auto() && auto().frase() ? h("p", { class: "hilo-parado" }, auto().frase()) : null);
  const abrirFila = (id) => { S.abierto = S.abierto === id ? null : id; pintar(); foco(`[data-ver="${CSS.escape(id)}"]`); };

  // Un proyecto sin línea: aún no hay dato de uso, o el reparto de la instalación no lo cuenta
  function filaSinUso(p) {
    const abierta = S.abierto === p.id, dentro = `hilo-d-${p.id}`;
    return h("li", { class: `hilo-f sin-uso${abierta ? " abierta" : ""}`, style: `--c:${color(p.color)}` },
      h("div", { class: "hilo-c" }, h("div", { class: "hilo-nom" },
        h("button", { class: "hilo-pro", type: "button", "data-ver": p.id, "aria-expanded": String(abierta), "aria-controls": abierta ? dentro : null, onclick: () => abrirFila(p.id) }, p.nombre),
        enPausaDe(p.id) ? h("small", {}, "en pausa") : null, auto().interruptor(p.id))),
      abierta ? h("div", { class: "hilo-d", id: dentro }, auto().mandos(p.id), h("span", {}, auto().listas(p.id))) : null);
  }

  function fila(p, max, parte) {
    const lim = limite(p), dice = lim === null || parte === undefined ? lim : parte, abierta = S.abierto === p.id, fin = lim === null ? max : Math.min(lim, max);
    const mueve = S.d.limitable && !p.fijo, dentro = `hilo-d-${p.id}`;
    const oculto = lim === null && p.conLimite && !(p.id in S.local);
    const texto = oculto ? "con límite, aún sin %" : dicho(dice);
    const enPausa = enPausaDe(p.id), sw = auto() ? auto().interruptor(p.id) : null;
    const abrir = () => abrirFila(p.id);
    const n = h("button", { class: "hilo-n", type: "button", "data-ver": p.id, "aria-expanded": String(abierta), "aria-controls": abierta ? dentro : null, "aria-label": `${p.name}: ${cifra(p.pct)} % de la semana, ${texto}`, "aria-description": enPausa ? "en pausa" : null, onclick: abrir }, ...usado(p.pct));
    const punto = !mueve && lim === null ? null : h("span", {
      class: `hilo-punto${libre(lim) ? " libre" : ""}${mueve ? "" : " fijo"}`, style: `left:${ancho(fin, max)}%`,
      ...(mueve ? { role: "slider", tabindex: "0", "data-punto": p.id, "aria-label": partes() ? /*tr*/`Parte de ${p.name}` : `Límite de ${p.name}`, "aria-valuemin": "0", "aria-valuemax": String(max), "aria-valuenow": String(Math.round(fin)), "aria-valuetext": texto } : {}),
    });
    const linea = h("div", { class: `hilo-l${mueve ? " mueve" : ""}`, "data-linea": p.id },
      h("i", { class: "hilo-cupo", style: `width:${lim === null ? 0 : ancho(fin, max)}%` }),
      h("i", { class: "hilo-gasto", style: `width:${ancho(p.pct, max)}%` }), punto);
    // El nombre abre lo mismo que el número: con teclado y lector ya está el número.
    return h("li", { class: `hilo-f${abierta ? " abierta" : ""}${!partes() && alTope({ ...p, limite: lim }) ? " tope" : ""}`, style: `--c:${color(p.color)}` },
      n, h("div", { class: "hilo-c" }, h("div", { class: "hilo-nom", onclick: abrir }, h("span", { "aria-hidden": "true" }, p.name, enPausa ? h("small", {}, " · ", h("span", {}, "en pausa")) : null), botonTareas(p), conAsignado() ? h("b", { "aria-hidden": "true" }, asignado(dice, oculto)) : null, sw ? h("span", { class: "hilo-sw", onclick: (ev) => ev.stopPropagation() }, sw) : null), linea), abierta ? detalle(p, lim, dentro) : null, S.tareas === p.id ? lista(p) : null);
  }

  // Lo que le queda por hacer a un proyecto, en lista: primero lo prioritario (urgente o alta).
  function botonTareas(p) {
    if (!root.SBT || !root.SBT.pendientesDe || !root.SBT.pendientesDe(p.id).length) return null;
    const abierta = S.tareas === p.id;
    return h("button", { class: "hilo-ver", type: "button", "data-tareas": p.id, "aria-expanded": String(abierta), "aria-label": /*tr*/`Tareas pendientes de ${p.name}`,
      onclick: (ev) => { ev.stopPropagation(); S.tareas = abierta ? null : p.id; pintar(); foco(`[data-tareas="${CSS.escape(p.id)}"]`); } }, "Tareas");
  }
  function lista(p) {
    const ts = root.SBT.pendientesDe(p.id), estrella = root.SBN_PRIORIDAD;
    const fila = (t) => {
      const alta = t.priority === 1 || t.priority === 2;
      return h("li", {},
        estrella ? h("button", { class: "hilo-star", type: "button", "data-estrella": t.id, "aria-pressed": String(alta), "aria-label": /*tr*/`${t.id}: prioritaria`, onclick: () => estrella(t.id, !alta).then(pintar) }, alta ? "★" : "☆") : null,
        h("button", { class: "hilo-t", type: "button", "data-t": t.id, onclick: () => root.BandejaExt.abrirTarea(t.id) }, h("span", {}, t.title), h("small", {}, t.status === "running" ? "en marcha" : t.id)));
    };
    const grupo = (titulo, g) => (g.length ? [h("h3", {}, `${titulo} · ${g.length}`), h("ul", {}, ...g.map(fila))] : []);
    const alta = (t) => t.priority === 1 || t.priority === 2;
    return h("div", { class: "hilo-tareas" }, ...grupo(/*id*/"Prioritarias", ts.filter(alta)), ...grupo(/*id*/"Secundarias", ts.filter((t) => !alta(t))));
  }

  function detalle(p, lim, id) {
    // Con las automáticas, «Pausar» va con sus mandos; sin ellas (otro lanzador), el de los bloqueos
    const suyo = auto() && auto().proyecto(p.id);
    const mandos = suyo ? null : root.SBN_BLOQUEOS, parado = mandos && mandos.bloqueado ? mandos.bloqueado(p.id) : null;
    // El nombre, lo usado y lo asignado ya están en la fila: aquí, solo lo que no se ve.
    const datos = [...(lim === null && p.conLimite && !(p.id in S.local) ? ["Con límite, aún sin %"] : partes() && !lim ? ["Fuera del reparto"] : !partes() && alTope({ ...p, limite: lim }) ? [/*tr*/`Al tope de su ${cifra(lim)} %`] : []),
      ...(p.sinCarpeta ? ["Sin carpeta: aún no se lanza nada aquí"] : []),
      p.enMarcha === 1 ? "1 tarea ahora" : /*tr*/`${p.enMarcha || 0} tareas ahora`,
      ...(num(p.dia) === null ? [] : [/*tr*/`${cifra(p.dia)} % en 24 h`])];
    return h("div", { class: "hilo-d", id },
      suyo ? auto().mandos(p.id) : null,
      ...(suyo ? [h("span", {}, auto().listas(p.id))] : []),
      ...datos.map((t) => h("span", {}, t)),
      h("span", { class: "hilo-acc" },
        p.sinCarpeta && root.SBN && root.SBN.sinCarpeta().some((s) => s.id === p.id) ? h("button", { class: "btn sm", type: "button", "data-carpeta": p.id, onclick: () => root.SBN.ponerCarpeta(p.id, () => recargar().then(() => foco(`[data-ver="${CSS.escape(p.id)}"]`))) }, "Ponerle carpeta") : null,
        parado === null ? null : h("button", { class: "btn sm", type: "button", "data-pausar": p.id, onclick: () => mandos.alternar(p.id) }, parado ? "Reanudar" : "Pausar"),
        lim !== null && S.d.quitable && S.d.limitable && !p.fijo ? h("button", { class: "btn sm", type: "button", onclick: () => { S.local[p.id] = null; pintar(); guardar(p.id); } }, "Quitar límite") : null));
  }

  function cuerpo() {
    const conUso = hay() ? S.d.proyectos : [];
    const ps = [...conUso, ...autos().filter((a) => !conUso.some((p) => p.id === a.id)).map((a) => ({ ...a, sinUso: true }))];
    // Sin líneas ni números no hay nada que mirar: las filas salen al pedirlas, y lo de debajo se ve entero
    const max = hay() ? escala(S.d) : 100, caben = hay() ? VISIBLES : 0, corta = !S.todos && ps.length > caben;
    const vistos = corta ? ps.slice(0, caben) : ps;
    const redondas = partes() ? enteros(conUso.map((p) => limite(p) || 0), num(S.d.techo) || 100) : [];
    return h("ul", { class: `hilo-ls${S.abierto && vistos.some((p) => p.id === S.abierto) ? " con-abierta" : ""}` },
      ...vistos.map((p, i) => (p.sinUso ? filaSinUso(p) : fila(p, max, redondas[i]))),
      !corta && hay() && num(S.d.resto) >= 1 ? h("li", { class: "hilo-f resto", style: "--c:var(--faint)" }, h("span", { class: "hilo-n" }, ...usado(S.d.resto)),
        h("div", { class: "hilo-c" }, h("div", { class: "hilo-nom" }, h("span", {}, "Fuera de tus proyectos")), h("div", { class: "hilo-l" }, h("i", { class: "hilo-gasto", style: `width:${ancho(S.d.resto, max)}%` })))) : null,
      hay() && ps.length > VISIBLES ? h("li", {}, h("button", { class: "hilo-mas", type: "button", "data-mas": "1", "aria-expanded": String(S.todos), onclick: () => { S.todos = !S.todos; pintar(); } }, corta ? /*tr*/`Ver los ${ps.length} proyectos` : "Ver menos")) : null);
  }

  const foco = (sel) => { const el = S.nodo.querySelector(sel); if (el) el.focus({ preventScroll: true }); };
  const MARCAS = ["punto", "ver", "mas", "pausar", /*id*/"carpeta", /*id*/"tareas", "t", "estrella", "sw", "prio", "orden"];
  const marca = (el) => { const k = MARCAS.find((x) => el.dataset[x]); return k ? `[data-${k}="${CSS.escape(el.dataset[k])}"]` : null; };
  function pintar() {
    if (!S.nodo) return;
    S.nodo.hidden = !visible();
    // Con el hilo a la vista, el Automode va plegado junto al título y, en el móvil, la franja no repite la semana.
    document.documentElement.classList.toggle("con-hilo", hay());
    if (!visible() || S.mano) return;
    const a = S.nodo.contains(document.activeElement) ? document.activeElement : null;
    const vuelve = a && marca(a);
    S.nodo.classList.toggle("cerrado", !hay() && !S.todos && !falla());
    S.filas.replaceChildren(cabecera(), cuerpo());
    if (vuelve) foco(vuelve);
  }

  // Lo que llega de fuera (una lectura, un guardado): con el desplegable de foco o veto abierto, o un toque a medias, no
  // se rehace debajo, sino al soltar. Lo que pide la persona se pinta al momento.
  const pintarDeFuera = () => { if (!S.nodo || !(root.SBN && root.SBN.aplazar && root.SBN.aplazar(S.nodo, pintarDeFuera))) pintar(); };

  // --- el límite: arrastrar, teclado y guardar -----------------------------------------------------
  function mover(id, v) {
    S.local[id] = v;
    const max = escala(S.d), punto = S.nodo.querySelector(`[data-punto="${CSS.escape(id)}"]`);
    if (!punto) return;
    punto.style.left = `${ancho(v === null ? max : v, max)}%`;
    punto.classList.toggle("libre", libre(v));
    punto.setAttribute("aria-valuenow", String(v === null ? max : v));
    punto.setAttribute("aria-valuetext", dicho(v));
    const f = punto.closest(".hilo-f");
    const p = S.d.proyectos.find((x) => x.id === id);
    f.classList.toggle("tope", !partes() && !!p && alTope({ ...p, limite: v }));
    f.querySelector(".hilo-nom b").textContent = asignado(v);
    f.querySelector(".hilo-cupo").style.width = `${v === null ? 0 : ancho(v, max)}%`;
  }
  function alBajar(ev) {
    const linea = ev.target.closest && ev.target.closest(".hilo-l.mueve");
    // Solo desde el punto: tocar la línea al desplazar la página no puede cambiar un límite.
    if (!linea || !ev.target.closest(".hilo-punto") || ev.button) return;
    ev.preventDefault();
    const id = linea.dataset.linea, punto = linea.querySelector(".hilo-punto"), caja = linea.getBoundingClientRect();
    const guardado = () => num((S.d.proyectos.find((p) => p.id === id) || {}).limite);
    const antes = guardado(), max = escala(S.d);
    // Se coge por donde esté el dedo, sin saltos; un toque sin mover no cambia nada.
    const x0 = ev.clientX, centro = caja.left + (ancho(S.local[id] !== undefined ? S.local[id] ?? max : antes ?? max, max) / 100) * caja.width;
    const previo = S.local[id]; // lo ya soltado que aún espera su envío
    let movido = false;
    clearTimeout(S.espera[id]);
    S.mano = id;
    punto.classList.add("mano"); punto.focus({ preventScroll: true });
    const sigue = (e) => {
      movido = movido || Math.abs(e.clientX - x0) >= 3;
      if (movido) mover(id, limiteDeX(centro + e.clientX - x0, caja.left, caja.width, max, S.d.quitable));
    };
    const suelta = (e) => {
      punto.removeEventListener("pointermove", sigue);
      for (const t of ["pointerup", "pointercancel", "lostpointercapture"]) punto.removeEventListener(t, suelta);
      S.mano = null;
      // Solo soltar guarda: si el navegador se lleva el gesto (desplazar) o se repinta debajo, queda como estaba.
      if (e.type !== "pointerup" && previo !== undefined) { S.local[id] = previo; pintar(); guardar(id); } else if (e.type !== "pointerup" || S.local[id] === undefined || (S.enviando !== id && S.local[id] === guardado())) { delete S.local[id]; pintar(); } else guardar(id);
    };
    punto.setPointerCapture(ev.pointerId);
    punto.addEventListener("pointermove", sigue);
    for (const t of ["pointerup", "pointercancel", "lostpointercapture"]) punto.addEventListener(t, suelta);
  }
  function alTeclado(ev) {
    const id = ev.target.dataset && ev.target.dataset.punto;
    if (ev.key === "Escape" && S.abierto) { const era = S.abierto; S.abierto = null; pintar(); foco(`[data-ver="${CSS.escape(era)}"]`); return; }
    const p = id && S.d.proyectos.find((x) => x.id === id);
    if (!p) return;
    const v = limiteDeTecla(ev.key, limite(p), escala(S.d), S.d.quitable);
    if (v === undefined) return;
    ev.preventDefault();
    mover(id, v);
    clearTimeout(S.espera[id]);
    S.espera[id] = setTimeout(() => guardar(id), 450);
  }
  // Con un punto en la mano o enfocado, o un detalle abierto, las filas siguen donde estaban: mover un punto no se las lleva de debajo del dedo.
  function quietas(d) {
    const enUso = S.abierto || S.tareas || S.mano || (S.nodo && S.nodo.contains(document.activeElement) && document.activeElement.dataset.punto);
    return enUso && hay() && Array.isArray(d.proyectos) ? { ...d, proyectos: enSuSitio(d.proyectos, S.d.proyectos.map((p) => p.id)) } : d;
  }
  // Un solo envío a la vez: dos seguidos podrían acabar en otro orden y dejar guardado el primero.
  async function guardar(id) {
    S.sucios.add(id);
    if (S.enviando !== null) return;
    while (S.sucios.size) {
      const k = [...S.sucios].find((x) => x !== S.mano); // el que está en la mano, al soltarlo
      if (k === undefined) break;
      const v = S.local[k];
      S.sucios.delete(k);
      if (v === undefined) continue;
      S.enviando = k;
      S.vez++;
      try {
        const d = await api(`/api/directo/semana/${encodeURIComponent(k)}`, { metodo: "PUT", cuerpo: { limite: v } });
        if (num(d.u) !== null) S.d = quietas(d);
      } catch (e) { avisoBreve(`No se pudo guardar: ${e && e.message ? e.message : "sin conexión"}`); }
      S.vez++;
      S.enviando = null;
      if (S.local[k] === v && !S.sucios.has(k) && S.mano !== k) delete S.local[k]; // si se movió otra vez, manda lo nuevo
      pintarDeFuera(); // la respuesta no se lleva un desplegable abierto ni un toque a medias
    }
    if (root.SBN && root.SBN.refrescarSecciones) root.SBN.refrescarSecciones("directo");
  }

  async function recargar() {
    if (S.pide) return S.pide;
    const vez = S.vez;
    return (S.pide = (async () => {
      const d = await api("/api/directo/semana").catch(() => null);
      S.pide = null;
      if (vez !== S.vez) return recargar(); // se guardó algo mientras: esto ya es viejo
      if (d && d.calculando) { clearTimeout(S.reloj); S.reloj = setTimeout(recargar, 3000); } else if (d) S.d = quietas(d);
      pintarDeFuera();
    })());
  }

  root.SBN_HILO = {
    // El botón del Automode (directo-bloqueos.js) va en la esquina de la cabecera.
    ponerModo(el) { S.modo = el; pintar(); },
    pintar: pintarDeFuera,
  };
  root.BandejaExt.seccion("directo", {
    id: "hilo",
    orden: 7, // encima del Automode
    montar(donde) {
      if (!donde) return;
      if (!S.nodo) {
        S.filas = h("div", {});
        S.nodo = h("section", { class: "hilo", "aria-label": "La suscripción por proyecto", "data-sin-repintar": "", hidden: true }, S.filas);
        S.nodo.addEventListener("pointerdown", alBajar);
        S.nodo.addEventListener("keydown", alTeclado);
        // La vista se rehace entera al repintarse: el foco vuelve a donde estaba, si no se fue a otro sitio.
        S.nodo.addEventListener("focusin", (ev) => { S.foco = marca(ev.target); });
        S.nodo.addEventListener("focusout", () => setTimeout(() => { if (!S.nodo.contains(document.activeElement)) S.foco = null; }, 0));
      }
      const vuelve = S.foco;
      donde.replaceChildren(S.nodo);
      if (auto()) { if (auto().nodo.parentNode !== S.nodo) S.nodo.append(auto().nodo); auto().montar(); }
      pintar();
      if (vuelve && document.activeElement === document.body) foco(vuelve);
      if (!S.d) recargar();
    },
    ocupado: () => S.mano !== null,
    refrescar: () => { if (auto()) auto().refrescar(); return recargar(); },
    cambios: (lista) => { if (auto()) auto().cambios(lista); },
  });
})(typeof window !== "undefined" ? window : globalThis);
