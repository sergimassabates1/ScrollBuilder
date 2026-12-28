"use strict";
// Las piezas que comparten todas las tarjetas (DESIGN.md §5, «Piezas de una tarjeta»): la lámina con su «Ver más», la tabla del
// detalle, la opción con su estrella, el anillo de avance y la foto de los objetivos. Las usan el Feed, la carta abierta, los grupos
// de preguntas y las preguntas del chat: un cambio de aspecto se hace aquí y en su bloque de `styles.css` (`.pz-*`), una sola vez.
// Todo texto se pinta con textContent. `nivel` y `ordenMetas` no tocan el DOM: los prueba tests/js/piezas.test.js.
(function (root) {
  const NS = "http://www.w3.org/2000/svg";
  const h = (...a) => root.BandejaExt.h(...a);
  const R = 18, VUELTA = 2 * Math.PI * R;
  const METAS_VISTA = 3; // las que se ven de cada proyecto antes de «Ver más»

  // --- lo que no toca el DOM ---------------------------------------------------------------------------------------------
  const pctDe = (m) => (m.estado === "logrado" ? 100 : m.total > 0 ? Math.max(0, Math.min(100, Math.round((m.hechas / m.total) * 100))) : 0);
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

  // --- la lámina y su «Ver más» ------------------------------------------------------------------------------------------
  // `clave` dice qué despliega (única en su tarjeta): por ella lo encuentra `recordar`, aunque cambie de sitio.
  function verMas(alAlternar, clave) {
    const b = h("button", { class: "pz-mas", "data-mas": clave, type: "button", "aria-expanded": "false" }, "Ver más");
    b.poner = (abierto) => { b.setAttribute("aria-expanded", String(abierto)); b.textContent = abierto ? "Ver menos" : "Ver más"; };
    b.addEventListener("click", () => { const abierto = b.getAttribute("aria-expanded") !== "true"; b.poner(abierto); alAlternar(abierto); });
    return b;
  }
  // El marco: `partes` y su «Ver más» al final. Tocar lo recortado también lo despliega (abierta, tocarla no la pliega).
  function marco(partes, btn, clase) {
    const el = h("div", { class: `pz-lamina${clase ? ` ${clase}` : ""}` }, ...partes, btn);
    el.addEventListener("click", (ev) => {
      if (ev.target.closest("a, button") || btn.hidden || btn.getAttribute("aria-expanded") === "true" || String(root.getSelection())) return;
      btn.click();
    });
    return el;
  }
  // Una lámina que se mide sola: enseña el principio, se funde si le falta algo y se despliega en el sitio. `compacta`: plegada,
  // solo el enlace (donde no sobra alto). `fija`: siempre entera, sin «Ver más» (lo que hay que leer para decidir). Quien ajusta su propio alto (el post suelto del Feed) usa `marco` y `verMas`.
  function lamina(partes, { compacta, fija, clase, clave = "detalle" } = {}) {
    const dentro = partes.filter(Boolean);
    if (!dentro.length) return null;
    if (fija) return h("div", { class: `pz-lamina abierta${clase ? ` ${clase}` : ""}` }, ...dentro);
    const btn = verMas((abierta) => { el.classList.toggle("abierta", abierta); if (!abierta) medir(); }, clave);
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
    const deClave = (raiz, clave) => raiz.querySelector(`button.pz-mas[data-mas="${CSS.escape(clave)}"]`);
    const abiertos = [...viejo.querySelectorAll('button.pz-mas[aria-expanded="true"]')].map((b) => b.dataset.mas);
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
    const hay = con.some((m) => m.estado === "logrado" || m.total > 0);
    const media = hay ? Math.round(con.reduce((a, m) => a + pctDe(m), 0) / con.length) : 0;
    return { estado: "activo", hechas: media, total: hay ? 100 : 0, vencido: metas.some(vencida) };
  }
  // Con un proyecto se ven sus primeros objetivos. Con varios, plegada, una línea por proyecto (su anillo y sus cambios en titulares)
  // para que la decisión quede a la vista; los objetivos salen con «Ver más».
  // `foto`: `{ titulo?, proyectos: [{ id, nombre, color, metas: [{ titulo, estado, hechas, total, due, vencido, cambio }] }] }`.
  // `fecha(iso)` la escribe corta y `color(id)` da el del proyecto que no trae uno.
  function metas(foto, { fecha = String, color = () => "" } = {}) {
    const proyectos = ((foto && foto.proyectos) || []).filter((p) => p && (p.metas || []).length);
    if (!proyectos.length) return null;
    const varios = proyectos.length > 1;
    const anilloDe = (m) => {
      const pct = pctDe(m), sinDato = m.estado !== "logrado" && !(m.total > 0);
      return anillo(pct, nivel(m), m.estado === "logrado" ? "✓" : sinDato ? "–" : pct === 100 ? "100" : `${pct}%`);
    };
    const fila = (m, k) => {
      const cambio = cambioDe(m, fecha);
      return h("li", { class: `pz-meta${!varios && k >= METAS_VISTA ? " pz-extra" : ""}`, "data-estado": m.estado },
        anilloDe(m),
        h("span", { class: "pz-meta-t" }, m.titulo),
        cambio ? h("span", { class: `pz-cambio ${vencida(m) ? "vencido" : m.cambio}` }, cambio) : null);
    };
    const titulares = (ms) => {
      const con = ordenMetas(ms).filter((m) => cambioDe(m, fecha));
      return con.length ? con.flatMap((m, i) => [i ? " · " : null, h("b", {}, cambioDe(m, fecha)), ` ${m.titulo}`]).filter(Boolean) : [resumen(ms)];
    };
    const linea = (p) => h("div", { class: "pz-linea" }, anilloDe(conjunto(p.metas)), h("span", {}, h("b", {}, p.nombre), h("small", {}, ...titulares(p.metas))));
    const bloque = (p) => h("section", { class: "pz-proy", style: /^#[0-9a-f]{3,8}$/i.test(p.color || color(p.id) || "") ? `--pz-c:${p.color || color(p.id)}` : "" },
      varios ? linea(p) : null,
      h("header", { class: varios ? "pz-extra" : "" }, h("i", { "aria-hidden": "true" }), h("b", {}, p.nombre), h("small", {}, resumen(p.metas))),
      h("ul", { class: varios ? "pz-extra" : "" }, ...ordenMetas(p.metas).map(fila)));
    return lamina([foto.titulo ? h("h3", { class: "pz-metas-t" }, foto.titulo) : null, ...proyectos.map(bloque)], { clase: "pz-metas", clave: "metas" });
  }

  const API = { pctDe, nivel, ordenMetas, conjunto, verMas, marco, lamina, recordar, tabla, estrella, opcion, anillo, metas };
  root.SBPIEZAS = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
