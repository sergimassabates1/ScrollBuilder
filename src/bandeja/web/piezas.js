"use strict";
// Las piezas que comparten todas las tarjetas (DESIGN.md §5, «Piezas de una tarjeta»): la lámina con su «Ver más», la tabla del
// detalle, la opción con su estrella, el anillo de avance y la foto de los objetivos. Las usan el Feed, la carta abierta, los grupos
// de preguntas y las preguntas del chat: un cambio de aspecto se hace aquí y en su bloque de `styles.css` (`.pz-*`), una sola vez.
// Todo texto se pinta con textContent. `nivel` y `ordenMetas` no tocan el DOM: los prueba tests/js/piezas.test.js.
(function (root) {
  const NS = "http://www.w3.org/2000/svg";
  const h = (...a) => root.BandejaExt.h(...a);
  const R = 18, VUELTA = 2 * Math.PI * R;
  const METAS_VISTA = 3; // los objetivos de un proyecto, o los proyectos, que se ven antes de «Ver más»

  // --- lo que no toca el DOM ---------------------------------------------------------------------------------------------
  // `pct`: el de su cifra, si se mide con una; si no, el de sus tareas.
  const pctDe = (m) => (m.estado === "logrado" ? 100 : typeof m.pct === "number" ? m.pct : m.total > 0 ? Math.max(0, Math.min(100, Math.round((m.hechas / m.total) * 100))) : 0);
  const conDato = (m) => typeof m.pct === "number" || m.total > 0;
  const vencida = (m) => m.estado === "activo" && !!m.vencido && pctDe(m) < 100;
  // El color dice el estado, como en «En directo»: bien, a medias, vencido o sin empezar.
  function nivel(m) {
    if (m.estado === "logrado") return "ok";
    if (m.estado === "fuera" || m.estado === "propuesto") return "";
    const v = pctDe(m);
    if (vencida(m)) return "fuera";
    return v >= 80 ? "ok" : v > 0 ? "casi" : "";
  }
  // Lo vencido va primero, después lo que cambió; dentro de cada parte se respeta el orden del servidor (lo más importante, antes).
  const ordenMetas = (metas) => {
    const parte = (m) => (vencida(m) ? 0 : m.cambio ? 1 : 2);
    return [0, 1, 2].flatMap((n) => metas.filter((m) => parte(m) === n));
  };

  // --- lo que la persona comenta de cada objetivo ------------------------------------------------------------------------
  // `clave` es la pregunta. Vive aquí, fuera de la tarjeta: aguanta un repintado y es lo mismo en el Feed y a pantalla completa.
  const NOTAS = new Map(); // clave → Map(id del objetivo → { nombre, texto })
  const VISTAS = new Map(); // clave → las fotos pintadas, para ponerlas al día: [{ el, alDia }]
  const VOCES = new Map(); // clave → los dictados de sus cuadros
  const escritas = (clave) => [...(NOTAS.get(clave) || new Map()).values()].filter((n) => n.texto.trim());
  function anotar(clave, id, nombre, texto) {
    if (!NOTAS.has(clave)) NOTAS.set(clave, new Map());
    NOTAS.get(clave).set(id, { nombre, texto });
    const vivas = (VISTAS.get(clave) || []).filter((v) => v.el.isConnected);
    VISTAS.set(clave, vivas);
    for (const v of vivas) v.alDia();
  }
  // Los comentarios como los recibe Claude, uno por línea; "" si no hay ninguno.
  const notasDe = (clave) => { const l = escritas(clave); return l.length ? [/*tr*/"Sobre los objetivos:", ...l.map((n) => `· «${n.nombre}»: ${n.texto.trim().replace(/\s*\n\s*/g, " ")}`)].join("\n  ") : ""; };
  const olvidarNotas = (clave) => { for (const m of [NOTAS, VISTAS, VOCES]) m.delete(clave); };
  // ¿Falta por escribirse algo dictado? Quien contesta espera: saldría a medias.
  const dictandoNotas = (clave) => (VOCES.get(clave) || []).some((v) => v.activo() || v.vivo());

  // --- la lámina y su «Ver más» ------------------------------------------------------------------------------------------
  // `clave` dice qué despliega (única en su tarjeta): por ella lo encuentra `recordar`, aunque cambie de sitio.
  function verMas(alAlternar, clave, mas = "Ver más") {
    const b = h("button", { class: "pz-mas", "data-mas": clave, type: "button", "aria-expanded": "false" }, mas);
    b.poner = (abierto) => { b.setAttribute("aria-expanded", String(abierto)); b.textContent = abierto ? "Ver menos" : mas; };
    b.addEventListener("click", () => { const abierto = b.getAttribute("aria-expanded") !== "true"; b.poner(abierto); alAlternar(abierto); });
    return b;
  }
  // El texto de una publicación con su «Ver más» al final, en la misma línea: lo que despliega no ocupa nada hasta que se pide.
  // Tocar el texto plegado también lo despliega.
  function texto(p, btn, clase) {
    const el = h("div", { class: `pz-texto${clase ? ` ${clase}` : ""}` }, p, " ", btn);
    tocar(el, btn);
    return el;
  }
  function tocar(el, btn) {
    el.addEventListener("click", (ev) => {
      if (ev.target.closest("a, button, textarea, .pz-meta-d") || btn.hidden || btn.getAttribute("aria-expanded") === "true" || String(root.getSelection())) return;
      btn.click();
    });
  }
  // El marco: `partes` y su «Ver más» al final. Tocar lo recortado también lo despliega (abierta, tocarla no la pliega).
  function marco(partes, btn, clase) {
    const el = h("div", { class: `pz-lamina${clase ? ` ${clase}` : ""}` }, ...partes, btn);
    tocar(el, btn);
    return el;
  }
  // Una lámina que se mide sola: enseña el principio, se funde si le falta algo y se despliega en el sitio. `compacta`: plegada,
  // solo el enlace (donde no sobra alto). `fija`: siempre entera, sin «Ver más» (lo que hay que leer para decidir).
  function lamina(partes, { compacta, fija, clase, clave = "detalle", mas } = {}) {
    const dentro = partes.filter(Boolean);
    if (!dentro.length) return null;
    if (fija) return h("div", { class: `pz-lamina abierta${clase ? ` ${clase}` : ""}` }, ...dentro);
    const btn = verMas((abierta) => { el.classList.toggle("abierta", abierta); if (!abierta) medir(); }, clave, mas);
    const el = marco(dentro, btn, `propia${compacta ? " compacta" : ""}${clase ? ` ${clase}` : ""}`);
    function medir() {
      if (compacta || el.classList.contains("abierta") || !el.clientWidth) return;
      btn.hidden = false;
      el.classList.remove("corta");
      const boton = btn.offsetHeight + (parseFloat(getComputedStyle(el).rowGap) || 0);
      const corta = el.scrollHeight - boton > el.clientHeight + 1;
      el.classList.toggle("corta", corta);
      btn.hidden = !corta && !el.querySelector(".pz-extra");
    }
    if (typeof ResizeObserver === "function") {
      let ancho = 0;
      new ResizeObserver(() => { if (el.clientWidth !== ancho) { ancho = el.clientWidth; requestAnimationFrame(medir); } }).observe(el);
    }
    return el;
  }

  // Al rehacer una tarjeta porque cambió un dato, lo desplegado y el foco siguen donde estaban: `const poner = recordar(viejo)`
  // antes de quitarla y `poner(nuevo)` con la nueva ya en su sitio.
  function recordar(viejo) {
    const deClave = (raiz, clave) => raiz.querySelector(`button[data-mas="${CSS.escape(clave)}"]`);
    const abiertos = [...viejo.querySelectorAll('button[data-mas][aria-expanded="true"]')].map((b) => b.dataset.mas);
    const foco = viejo.contains(document.activeElement) ? document.activeElement : null;
    const dato = foco && ["mas", "resp"].find((d) => foco.dataset[d]);
    const marca = dato ? `[data-${dato}="${CSS.escape(foco.dataset[dato])}"]` : "";
    const lugar = marca ? [...viejo.querySelectorAll(marca)].indexOf(foco) : -1;
    return (nuevo) => {
      for (const clave of abiertos) { const b = deClave(nuevo, clave); if (b && b.getAttribute("aria-expanded") !== "true") b.click(); }
      const e = lugar >= 0 ? nuevo.querySelectorAll(marca)[lugar] : null;
      if (e) e.focus({ preventScroll: true });
    };
  }

  // El detalle: etiqueta en gris y su texto debajo. `filas`: `[{ k, v, vacio? }]`, con `v` texto o nodos.
  const tabla = (filas) => (filas.length ? h("dl", { class: "pz-tabla" }, ...filas.flatMap((f) => [h("dt", {}, f.k), h("dd", { class: f.vacio ? "vacio" : "" }, ...[].concat(f.v))])) : null);

  // --- la opción ---------------------------------------------------------------------------------------------------------
  const estrella = () => h("span", { class: "pz-rec" }, "Recomendada"); // se ve ★; el lector de pantalla dice la palabra
  function opcion({ letra, label, efecto, rec, marcada, clase, attrs }) {
    return h("button", { class: `cj-op${rec ? " rec" : ""}${marcada ? " on" : ""}${clase ? ` ${clase}` : ""}`, type: "button", ...attrs },
      letra ? h("span", { class: "cj-letra", "aria-hidden": "true" }, letra) : null,
      h("span", { class: "cj-op-t" }, h("b", {}, label), rec ? estrella() : null, efecto ? h("small", {}, efecto) : null));
  }

  // --- el anillo y la foto de los objetivos ------------------------------------------------------------------------------
  function circulo(clase, attrs) {
    const c = document.createElementNS(NS, "circle");
    for (const [k, v] of Object.entries({ class: clase, cx: "20", cy: "20", r: String(R), ...attrs })) c.setAttribute(k, v);
    return c;
  }
  // `pct` de 0 a 100, `clase` el nivel (`ok`, `casi`, `fuera` o ninguno) y `texto` lo que se lee dentro.
  function anillo(pct, clase, texto) {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 40 40");
    s.setAttribute("aria-hidden", "true");
    s.append(circulo("riel"));
    if (pct > 0) s.append(circulo("arco", { "stroke-dasharray": `${(VUELTA * Math.min(100, pct)) / 100} ${VUELTA}`, transform: "rotate(-90 20 20)" }));
    return h("span", { class: `pz-anillo${clase ? ` ${clase}` : ""}` }, s, h("b", {}, texto));
  }

  function cambioDe(m, fecha) {
    if (vencida(m)) return "Vencido";
    switch (m.cambio) {
      case "nuevo": return "Nuevo";
      case "propuesto": return "Por decidir";
      case "logrado": return "Logrado";
      case "fuera": return "Fuera";
      case "fecha": return m.due ? /*tr*/`Hasta el ${fecha(m.due)}` : "";
      default: return "";
    }
  }
  function resumen(metas) {
    const n = (f) => metas.filter(f).length;
    const vivos = n((m) => m.estado === "activo"), nuevos = n((m) => m.cambio === "nuevo"), logrados = n((m) => m.cambio === "logrado"), fuera = n((m) => m.cambio === "fuera");
    return [
      vivos ? /*tr*/`${vivos} en marcha` : "",
      nuevos ? (nuevos === 1 ? /*tr*/"1 nuevo" : /*tr*/`${nuevos} nuevos`) : "",
      logrados ? (logrados === 1 ? /*tr*/"1 logrado" : /*tr*/`${logrados} logrados`) : "",
      fuera ? /*tr*/`${fuera} fuera` : "",
    ].filter(Boolean).join(" · ");
  }
  // Un proyecto entero como si fuera un objetivo: la media de los suyos. Uno sin dato cuenta como 0 si otro lo tiene: un 100 es que está todo.
  function conjunto(metas) {
    const con = metas.filter((m) => m.estado === "logrado" || m.estado === "activo");
    const hay = con.some((m) => m.estado === "logrado" || conDato(m));
    const media = hay ? Math.round(con.reduce((a, m) => a + pctDe(m), 0) / con.length) : 0;
    return { estado: "activo", hechas: media, total: hay ? 100 : 0, vencido: metas.some(vencida) };
  }
  // Con un proyecto se ven sus primeros objetivos. Con varios, una fila por proyecto (su anillo y sus cambios en titulares) que se
  // abre por su cuenta; se ven los primeros y «Ver N proyectos más» añade los demás, también plegados.
  // `foto`: `{ titulo?, sinCabecera?, proyectos: [{ id, nombre, color, metas: [{ titulo, estado, hechas, total, due, vencido, cambio }] }] }`.
  // Con `detalle`, cada objetivo se despliega en su sitio. `notas`: `{ clave, dictado?, enviar?, sola }` pone ahí un cuadro para
  // comentarlo; lo escrito viaja con la respuesta (`notasDe`) o, con `enviar`, solo. `sola` es la frase de al lado del botón.
  // `fecha(iso)` la escribe corta y `color(id)` da el del proyecto que no trae uno.
  function metas(foto, { fecha = String, color = () => "", notas = null } = {}) {
    const proyectos = ((foto && foto.proyectos) || []).filter((p) => p && (p.metas || []).length);
    if (!proyectos.length) return null;
    const varios = proyectos.length > 1;
    const anilloDe = (m) => {
      const pct = pctDe(m), sinDato = m.estado !== "logrado" && !conDato(m);
      return anillo(pct, nivel(m), m.estado === "logrado" ? "✓" : sinDato ? "–" : pct === 100 ? "100" : `${pct}%`);
    };
    const alDia = []; // lo que cambia al escribir un comentario
    function comentario(m, p) {
      const nombre = varios ? `${p.nombre} · ${m.titulo}` : m.titulo;
      const dicho = () => { const n = (NOTAS.get(notas.clave) || new Map()).get(m.id); return n ? n.texto : ""; };
      const ta = h("textarea", { class: "pz-nota", rows: "1", placeholder: "Comentar", "aria-label": /*tr*/`Comentario sobre «${m.titulo}»` });
      ta.value = dicho();
      const crecer = () => { if (!ta.clientWidth) return; ta.style.height = "auto"; ta.style.height = `${ta.scrollHeight + 2}px`; };
      ta.addEventListener("input", () => { anotar(notas.clave, m.id, nombre, ta.value); crecer(); });
      const voz = notas.dictado ? notas.dictado(ta) : null;
      if (voz) VOCES.set(notas.clave, [...(VOCES.get(notas.clave) || []).filter((v) => v.caja.isConnected || v.activo() || v.vivo()), voz]);
      alDia.push(() => { if (ta.value !== dicho()) { ta.value = dicho(); crecer(); } });
      return { el: h("div", { class: "pz-nota-caja" }, voz ? voz.caja : ta), dicho, crecer };
    }
    const fila = (p) => (m, k) => {
      const cambio = cambioDe(m, fecha), d = m.detalle;
      const clase = `pz-meta${!varios && k >= METAS_VISTA ? " pz-extra" : ""}`;
      const nombre = h("span", { class: "pz-meta-t" }, m.titulo);
      const cara = [anilloDe(m), nombre, cambio ? h("span", { class: `pz-cambio ${vencida(m) ? "vencido" : m.cambio}` }, cambio) : null];
      if (!d) return h("li", { class: clase, "data-estado": m.estado }, h("div", { class: "pz-meta-b" }, ...cara));
      const nota = notas ? comentario(m, p) : null;
      const filas = [
        d.entero ? { k: "Objetivo", v: d.entero } : null,
        m.due ? { k: "Para el", v: fecha(m.due) } : null,
        d.medida ? { k: "Medida", v: d.medida } : null,
        m.total > 0 ? { k: "Tareas", v: /*tr*/`${m.hechas} de ${m.total} hechas` } : null,
        d.tareas ? { k: "Lo siguiente", v: d.tareas.map((t) => h("span", { class: "pz-linea-t" }, t)) } : null,
        d.sirve ? { k: "Sirve a", v: d.sirve } : null,
      ].filter(Boolean);
      const caja = h("div", { class: "pz-meta-d", hidden: true }, tabla(filas.length ? filas : [{ k: "Detalle", v: "Aún no tiene fecha, medida ni tareas.", vacio: true }]), nota ? nota.el : null);
      const btn = h("button", { class: "pz-meta-b", type: "button", "data-mas": `meta:${m.id}`, "aria-expanded": "false" }, ...cara, h("span", { class: "pz-flecha", "aria-hidden": "true" }));
      btn.addEventListener("click", () => {
        caja.hidden = !caja.hidden;
        btn.setAttribute("aria-expanded", String(!caja.hidden));
        if (nota && !caja.hidden) nota.crecer();
      });
      if (nota) {
        const marca = h("small", { class: "pz-comentado" });
        nombre.append(marca);
        const poner = () => { marca.textContent = nota.dicho().trim() ? "Comentado" : ""; };
        alDia.push(poner);
        poner();
      }
      return h("li", { class: clase, "data-estado": m.estado }, btn, caja);
    };
    // El pie: cuántos comentarios hay y cómo salen
    function pieNotas() {
      if (!notas) return null;
      const btn = notas.enviar ? h("button", { class: "btn pri pz-enviar", type: "button", onclick: () => notas.enviar() }) : null;
      const pie = h("div", { class: "pz-notas-pie" }, btn, h("small", {}, notas.sola));
      const poner = () => {
        const n = escritas(notas.clave).length;
        pie.hidden = !n;
        if (btn) btn.textContent = n === 1 ? /*tr*/"Enviar 1 comentario" : /*tr*/`Enviar ${n} comentarios`;
      };
      alDia.push(poner);
      poner();
      return pie;
    }
    const titulares = (ms) => {
      const con = ordenMetas(ms).filter((m) => cambioDe(m, fecha));
      return con.length ? con.flatMap((m, i) => [i ? " · " : null, h("b", {}, cambioDe(m, fecha)), ` ${m.titulo}`]).filter(Boolean) : [resumen(ms)];
    };
    const colorDe = (p) => (/^#[0-9a-f]{3,8}$/i.test(p.color || color(p.id) || "") ? `--pz-c:${p.color || color(p.id)}` : "");
    const lista = (p, attrs) => h("ul", attrs || {}, ...ordenMetas(p.metas).map(fila(p)));
    function proyecto(p, k) {
      const ul = lista(p, { hidden: true });
      const marca = h("small", { class: "pz-comentado" });
      const btn = h("button", { class: "pz-linea", type: "button", "data-mas": `proy:${p.id}`, "aria-expanded": "false" },
        anilloDe(conjunto(p.metas)), h("span", {}, h("b", {}, p.nombre), h("small", { class: "pz-titulares" }, ...titulares(p.metas)), marca), h("span", { class: "pz-flecha", "aria-hidden": "true" }));
      btn.addEventListener("click", () => { ul.hidden = !ul.hidden; btn.setAttribute("aria-expanded", String(!ul.hidden)); });
      if (notas) { // plegado, dice que dentro hay algo comentado
        const poner = () => { const n = NOTAS.get(notas.clave); marca.textContent = n && p.metas.some((m) => n.has(m.id) && n.get(m.id).texto.trim()) ? "Comentado" : ""; };
        alDia.push(poner);
        poner();
      }
      return h("section", { class: `pz-proy${k >= METAS_VISTA ? " pz-extra" : ""}`, style: colorDe(p) }, btn, ul);
    }
    const solo = (p) => h("section", { class: "pz-proy", style: colorDe(p) },
      foto.sinCabecera ? null : h("header", {}, h("i", { "aria-hidden": "true" }), h("b", {}, p.nombre), h("small", {}, resumen(p.metas))), lista(p));
    const quedan = varios ? proyectos.length - METAS_VISTA : 0;
    const el = lamina([foto.titulo ? h("h3", { class: "pz-metas-t" }, foto.titulo) : null, ...proyectos.map(varios ? proyecto : solo)],
      { clase: "pz-metas", clave: "metas", mas: quedan === 1 ? "Ver 1 proyecto más" : quedan > 1 ? /*tr*/`Ver ${quedan} proyectos más` : undefined });
    if (notas) {
      el.append(pieNotas());
      VISTAS.set(notas.clave, [...(VISTAS.get(notas.clave) || []).filter((v) => v.el.isConnected), { el, alDia: () => alDia.forEach((f) => f()) }]);
    }
    return el;
  }

  const API = { pctDe, nivel, ordenMetas, conjunto, verMas, texto, lamina, recordar, tabla, estrella, opcion, anillo, metas, anotar, notasDe, olvidarNotas, dictandoNotas };
  root.SBPIEZAS = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
