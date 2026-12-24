"use strict";
// Las skills en el chat. Al empezar el mensaje con «/» sale el menú con las del proyecto, como en Claude
// Code: se filtra al escribir, ↑ ↓ para moverse, Enter o Tab para ponerla y Esc para cerrarlo. app.js lo
// monta en cada cuadro; la lista la da skills.py. Lo de arriba no toca el DOM (tests/js/skills.test.js).
(function (raiz) {
  const llano = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  // Lo escrito tras la «/» si el mensaje aún es solo eso; null si no toca menú («/home/ana», «/skill algo»).
  function consulta(texto) {
    const m = /^\s*\/([\p{L}\p{N}_:.-]*)$/u.exec(texto || "");
    return m ? m[1] : null;
  }

  const corto = (s) => s.nombre.split(":").pop();
  const llanos = new WeakMap(); // skill → [nombre, descripción] sin tildes: no se rehace en cada tecla
  function llanoDe(s) {
    if (!llanos.has(s)) llanos.set(s, [llano(s.nombre), llano(s.descripcion), llano(corto(s))]);
    return llanos.get(s);
  }

  // Primero la que se llama justo así, luego las que empiezan así, las que tienen una palabra que empieza así, las que lo contienen
  // y, con tres letras o más, las que lo dicen en su descripción. Dentro de cada grupo, el orden de Claude Code.
  function filtrar(lista, q) {
    const b = llano(q);
    if (!b) return [...lista];
    const nota = (s) => {
      const [n, d, c] = llanoDe(s); // `c`: lo que enseña la fila de «plugin:skill»
      if (n === b) return 0;
      if (c === b) return 0.5; // la que se llama justo así gana a la de un plugin
      if (n.startsWith(b) || c.startsWith(b)) return 1;
      if (n.split(/[:._-]/).some((x) => x.startsWith(b))) return 2;
      if (n.includes(b)) return 3;
      return b.length >= 3 && d.includes(b) ? 4 : -1;
    };
    return lista.map((s, i) => [nota(s), i, s]).filter((x) => x[0] >= 0).sort((x, y) => x[0] - y[0] || x[1] - y[1]).map((x) => x[2]);
  }

  // ¿Sale por cómo se llama (el nombre o una de sus palabras empieza así) y no por su descripción?
  function porNombre(s, q) {
    const n = llano(s.nombre), b = llano(q);
    return n.startsWith(b) || [":", ".", "_", "-"].some((x) => n.includes(x + b));
  }

  // «/skill resto» → ["/skill", " resto"]; null si el mensaje no empieza por una.
  function partir(texto) {
    const m = /^(\/\p{L}[\p{L}\p{N}_:.-]*)(?=\s|$)([\s\S]*)$/u.exec(texto || "");
    return m ? [m[1], m[2]] : null;
  }


  // Sin nada escrito, un grupo por origen: tus plugins juntos, Scroll Builder, el `plugin_dir` y otros plugins de
  // Claude Code, las sueltas y al final las de Claude. Buscando, una sola lista por parecido.
  function agrupar(lista) {
    const orden = { bandeja: 1, tuyas: 3, proyecto: 4, claude: 5 }, grupos = new Map();
    for (const s of lista) {
      const id = s.de ? "plugins" : s.origen || /*id*/"proyecto";
      if (!grupos.has(id)) grupos.set(id, []);
      grupos.get(id).push(s);
    }
    const puesto = (id) => (id === "plugins" ? 0 : orden[id] || 2);
    return [...grupos].sort((a, b) => puesto(a[0]) - puesto(b[0]));
  }

  // «frontend-design» → «Frontend Design», para un plugin de Claude Code del que solo se sabe su id.
  const titulo = (id) => String(id).split(/[-_]/).filter(Boolean).map((x) => x[0].toUpperCase() + x.slice(1)).join(" ");

  const puro = { consulta, filtrar, porNombre, partir, corto, agrupar, titulo };
  if (typeof module !== "undefined" && module.exports) { module.exports = puro; return; }

  const VACIO = {
    sin_proyecto: "Elige un proyecto para ver también las suyas.",
    motor: "Las skills solo funcionan con los modelos de Claude.",
    error: "No se pudo leer la lista de skills. Si sabes el nombre, escríbelo igual.",
    cargando: "Buscando las skills del proyecto…",
  };
  // Al pie de las que sí hay (las de los plugins) cuando faltan las del proyecto.
  const FALTAN = { sin_proyecto: VACIO.sin_proyecto, cargando: VACIO.cargando, error: "No se pudieron leer las del proyecto." };
  const FRESCO_MS = 60000;
  const listas = new Map(); // «sesion=…» o «scope=…» → {at, skills, motivo}
  const pidiendo = new Map();
  let serie = 0;

  function pedir(clave) {
    const hay = listas.get(clave);
    if (hay && Date.now() - hay.at < FRESCO_MS) return Promise.resolve(hay);
    if (!pidiendo.has(clave)) {
      pidiendo.set(clave, raiz.SBN.api(`/api/skills?${clave}`)
        .then((r) => { const x = { at: Date.now(), skills: r.skills || [], motivo: r.motivo, origenes: r.origenes || {} }; if (x.motivo !== "error") listas.set(clave, x); return x; })
        .catch(() => hay || { skills: [], motivo: "error" })
        .finally(() => pidiendo.delete(clave)));
    }
    return hay ? Promise.resolve(hay) : pidiendo.get(clave);
  }

  // Lo que se sabe ya, sin esperar a que Claude Code diga las del proyecto (la primera vez tarda unos segundos).
  const pedirYa = (clave) => raiz.SBN.api(`/api/skills?${clave}&ya=1`).then((r) => ({ skills: r.skills || [], motivo: r.motivo, origenes: r.origenes || {} })).catch(() => null);

  // `donde()`: {sesion} o {scope} del cuadro en este momento (en una conversación nueva, el proyecto cambia).
  function montar({ ta, form, donde }) {
    const { h, poner } = raiz.SBN;
    const id = `sk-${++serie}`;
    const menu = h("div", { class: "sk-menu", id, role: "listbox", "aria-label": "Skills", hidden: true });
    form.append(menu);
    ta.setAttribute("aria-autocomplete", "list");
    ta.setAttribute("aria-controls", id);
    let vistas = [], filas = [], elegida = 0, cerrado = false, envios = 0;
    let parcial = null; // {clave, r}: lo que se enseña mientras no hay lista entera, o si no se pudo leer
    let incompleta = false; // faltan las del proyecto
    let pintada = null; // lo buscado la última vez: si la lista crece sin que se escriba, no se mueve la elegida

    const clave = () => { const d = donde(); return d.sesion ? `sesion=${encodeURIComponent(d.sesion)}` : `scope=${encodeURIComponent(d.scope || "")}`; };
    function cerrar() { clearTimeout(espera); resto = null; menu.hidden = true; vistas = []; filas = []; pintada = null; ta.removeAttribute("aria-activedescendant"); }
    // Las filas de una lista se hacen una vez y se reutilizan al filtrar: rehacerlas en cada tecla iba con retraso.
    const DE_ENTRADA = 14, RESTO_MS = 90; // las que se ven sin bajar; las demás, al dejar de escribir
    let resto = null, espera = 0, bajado = false;
    menu.addEventListener("scroll", () => { bajado = true; }, { passive: true });
    function ponerResto() {
      clearTimeout(espera);
      if (resto) { const r = resto; resto = null; r(); }
    }
    let hechas = { r: null, filas: new Map() };
    function logo(o) {
      if (o.logo === "/static/logos/claude.svg") return h("span", { class: "sk-logo sk-claude", "aria-hidden": "true" });
      const inicial = h("span", { class: "sk-logo sk-inicial", "aria-hidden": "true" }, o.sueltas ? "/" : o.nombre.slice(0, 1).toUpperCase());
      if (!o.logo) return inicial;
      return h("img", { class: "sk-logo", src: o.logo, alt: "", width: "18", height: "18", onerror: (ev) => ev.currentTarget.replaceWith(inicial) });
    }
    function origenDe(r, s) {
      if (s.origen === "tuyas") return { nombre: "Tus skills", sueltas: true };
      if (!s.origen || s.origen === "proyecto") return { nombre: "Del proyecto", sueltas: true };
      return (r.origenes || {})[s.origen] || { nombre: s.de || titulo(s.origen) };
    }
    function filaDe(r, s) {
      if (hechas.r !== r) hechas = { r, filas: new Map() };
      let f = hechas.filas.get(s);
      if (!f) {
        const o = origenDe(r, s);
        f = h("div", { class: s.de ? "sk-fila sk-plug" : "sk-fila", id: `${id}-${hechas.filas.size}`, role: "option", title: s.descripcion || null, onclick: () => poner_(s) },
          logo(o), h("b", {}, `/${s.de || s.origen === "bandeja" ? corto(s) : s.nombre}`), s.args ? h("span", { class: "sk-args" }, s.args) : null, h("span", { class: "sk-desc" }, s.descripcion), h("span", { class: "sk-de" }, o.nombre));
        hechas.filas.set(s, f);
      }
      return f;
    }
    // Por encima también de lo que haya sobre el cuadro: en una conversación nueva, los proyectos se tienen que poder tocar.
    function abrir(...hijos) {
      if (menu.hidden) { // medir obliga a recolocar la página: solo al abrirlo
        const hermanos = [...form.parentElement.children];
        const encima = hermanos.slice(0, hermanos.indexOf(form)).find((x) => x.offsetHeight); // lo más alto que se ve
        const alto = encima ? form.getBoundingClientRect().top - encima.getBoundingClientRect().top : 0;
        menu.style.bottom = `calc(100% + ${Math.max(0, alto) + 6}px)`;
      }
      poner(menu, ...hijos);
      menu.hidden = false;
    }
    function marcar(i, ver) {
      if (i >= DE_ENTRADA) ponerResto();
      elegida = i;
      filas.forEach((f, k) => { f.classList.toggle("on", k === i); f.setAttribute("aria-selected", String(k === i)); });
      ta.setAttribute("aria-activedescendant", filas[i].id);
      if (ver) filas[i].scrollIntoView({ block: "nearest" });
    }
    function poner_(s) {
      ta.value = `/${s.nombre} `;
      cerrar();
      ta.focus();
      ta.setSelectionRange(ta.value.length, ta.value.length);
      ta.dispatchEvent(new Event("input", { bubbles: true })); // borrador y alto del cuadro
    }
    function pintar(r, q) {
      const antes = q === pintada && elegida > 0 && vistas[elegida] ? vistas[elegida].nombre : null;
      const sinProyecto = r.motivo === "sin_proyecto";
      const falta = sinProyecto && donde().sesion ? null : FALTAN[r.motivo]; // en una ya abierta no se elige proyecto
      incompleta = Boolean(falta) && !sinProyecto; // sin proyecto no hay nada por llegar
      vistas = filtrar(r.skills, q);
      const grupos = q ? null : agrupar(vistas);
      if (grupos) vistas = grupos.flatMap((g) => g[1]);
      menu.classList.toggle("buscando", !grupos);
      if (!vistas.length) {
        const nota = r.skills.length ? falta : VACIO[r.motivo] || "Este proyecto no tiene skills.";
        cerrar();
        if (nota) abrir(h("p", { class: "sk-nota" }, nota));
        return;
      }
      filas = vistas.map((s) => filaDe(r, s));
      const rotulo = ([g, suyas]) => (g === "plugins" ? "De tus plugins" : origenDe(r, suyas[0]).nombre);
      const bloque = (g) => h("div", { role: "group", "aria-label": rotulo(g) }, h("div", { class: "sk-grupo", "aria-hidden": "true" }, rotulo(g), h("span", {}, String(g[1].length))), g[1].map((s) => filaDe(r, s)));
      // Con un solo origen no hay nada que distinguir: sin rótulos.
      const nodos = grupos && grupos.length > 1 ? grupos.map(bloque) : filas;
      let caben = 0;
      for (let n = 0; caben < nodos.length && n < DE_ENTRADA; caben += 1) n += nodos === filas ? 1 : grupos[caben][1].length;
      const pie = falta ? h("p", { class: "sk-nota" }, falta) : null;
      clearTimeout(espera);
      abrir(nodos.slice(0, caben), pie);
      resto = caben < nodos.length ? () => { if (pie) pie.before(...nodos.slice(caben)); else menu.append(...nodos.slice(caben)); } : null;
      if (resto) espera = setTimeout(ponerResto, RESTO_MS);
      pintada = q;
      const i = antes === null ? 0 : Math.max(0, vistas.findIndex((s) => s.nombre === antes));
      if (!i && bajado) { menu.scrollTop = 0; bajado = false; } // solo si se bajó: tocar el scroll recoloca la página entera
      marcar(i, i > 0);
    }
    async function mirar() {
      const q = consulta(ta.value);
      if (q === null) { cerrado = false; cerrar(); return; }
      if (cerrado) return; // Esc: no vuelve hasta que se empiece otro mensaje
      const k = clave(), lista = listas.get(k), envio = envios;
      const sigue = () => consulta(ta.value) !== null && !cerrado && envio === envios && document.activeElement === ta && k === clave();
      const hay = lista || (parcial && parcial.clave === k ? parcial.r : null);
      if (hay) pintar(hay, q);
      else {
        if (menu.hidden) abrir(h("p", { class: "sk-nota" }, VACIO.cargando));
        pedirYa(k).then((r) => {
          const previa = parcial && parcial.clave === k ? parcial.r : null;
          if (!r || listas.has(k) || (previa && previa.skills.length)) return;
          const fallo = previa && previa.motivo === "error"; // la entera ya falló
          parcial = { clave: k, r: fallo && r.motivo === "cargando" ? { ...r, motivo: "error" } : r };
          if (sigue()) pintar(parcial.r, consulta(ta.value));
        });
      }
      let r = await pedir(k);
      if (r === lista) return;
      // Sin red no llega ni lo de los plugins: se queda lo que ya se veía (y si era la lista entera, sin aviso).
      if (r.motivo === "error" && !r.skills.length && parcial && parcial.clave === k) r = { ...parcial.r, motivo: parcial.r.motivo === "cargando" ? "error" : parcial.r.motivo };
      parcial = listas.has(k) ? null : { clave: k, r };
      if (sigue()) pintar(r, consulta(ta.value));
    }
    // La lista se pide al entrar en el cuadro: al escribir «/» suele estar ya.
    ta.addEventListener("focus", () => { pedir(clave()); if (consulta(ta.value) !== null) mirar(); });
    ta.addEventListener("input", mirar);
    ta.addEventListener("blur", () => { if (!menu.hidden) cerrar(); });
    form.addEventListener("submit", () => { envios += 1; cerrado = false; cerrar(); }); // enviar vacía el cuadro sin `input`
    menu.addEventListener("pointerdown", (ev) => { if (ev.pointerType === "mouse") ev.preventDefault(); });
    menu.addEventListener("mousedown", (ev) => ev.preventDefault()); // el foco (y el teclado del móvil) sigue en el cuadro
    // Antes que el Enter que envía (app.js escucha después en el mismo cuadro) y que el Esc que para a Claude.
    ta.addEventListener("keydown", (ev) => {
      if (menu.hidden || ev.isComposing || ev.keyCode === 229) return;
      const usar = () => { ev.preventDefault(); ev.stopImmediatePropagation(); };
      if (ev.key === "Escape") { usar(); cerrado = true; cerrar(); return; }
      if (!vistas.length || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { usar(); marcar((elegida + (ev.key === "ArrowDown" ? 1 : vistas.length - 1)) % vistas.length, true); return; }
      if (ev.key !== "Enter" && ev.key !== "Tab") return;
      // Ya está escrita entera: Enter la envía, como en Claude Code.
      if (ev.key === "Enter" && [vistas[elegida].nombre, vistas[elegida].origen === "bandeja" ? corto(vistas[elegida]) : null].includes(consulta(ta.value))) { cerrar(); return; }
      // Quizá es una del proyecto que aún no sale: no se cambia por otra que solo la menciona en su descripción.
      if (ev.key === "Enter" && incompleta && !elegida && !porNombre(vistas[0], consulta(ta.value))) { cerrar(); return; }
      usar();
      poner_(vistas[elegida]);
    });
  }

  raiz.SBSK = { ...puro, montar };
})(typeof window !== "undefined" ? window : globalThis);
