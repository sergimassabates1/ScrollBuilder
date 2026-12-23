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

  // Primero la que se llama justo así, luego las que empiezan así, las que tienen una palabra que empieza así, las que lo contienen
  // y, con tres letras o más, las que lo dicen en su descripción. Dentro de cada grupo, el orden de Claude Code.
  function filtrar(lista, q) {
    const b = llano(q);
    if (!b) return [...lista];
    const nota = (s) => {
      const n = llano(s.nombre);
      if (n === b) return 0;
      if (n.startsWith(b)) return 1;
      if (n.split(/[:._-]/).some((x) => x.startsWith(b))) return 2;
      if (n.includes(b)) return 3;
      return b.length >= 3 && llano(s.descripcion).includes(b) ? 4 : -1;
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

  const puro = { consulta, filtrar, porNombre, partir };
  if (typeof module !== "undefined" && module.exports) { module.exports = puro; return; }

  const VACIO = {
    sin_proyecto: "Elige un proyecto para ver sus skills. Los plugins también pueden traer.",
    motor: "Las skills solo funcionan con los modelos de Claude.",
    error: "No se pudo leer la lista de skills. Si sabes el nombre, escríbelo igual.",
    cargando: "Buscando las skills del proyecto…",
  };
  // Al pie de las que sí hay (las de los plugins) cuando faltan las del proyecto.
  const FALTAN = { cargando: VACIO.cargando, error: "No se pudieron leer las del proyecto." };
  const FRESCO_MS = 60000;
  const listas = new Map(); // «sesion=…» o «scope=…» → {at, skills, motivo}
  const pidiendo = new Map();
  let serie = 0;

  function pedir(clave) {
    const hay = listas.get(clave);
    if (hay && Date.now() - hay.at < FRESCO_MS) return Promise.resolve(hay);
    if (!pidiendo.has(clave)) {
      pidiendo.set(clave, raiz.SBN.api(`/api/skills?${clave}`)
        .then((r) => { const x = { at: Date.now(), skills: r.skills || [], motivo: r.motivo }; if (x.motivo !== "error") listas.set(clave, x); return x; })
        .catch(() => hay || { skills: [], motivo: "error" })
        .finally(() => pidiendo.delete(clave)));
    }
    return hay ? Promise.resolve(hay) : pidiendo.get(clave);
  }

  // Lo que se sabe ya, sin esperar a que Claude Code diga las del proyecto (la primera vez tarda unos segundos).
  const pedirYa = (clave) => raiz.SBN.api(`/api/skills?${clave}&ya=1`).then((r) => ({ skills: r.skills || [], motivo: r.motivo })).catch(() => null);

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
    function cerrar() { menu.hidden = true; vistas = []; filas = []; pintada = null; ta.removeAttribute("aria-activedescendant"); }
    // Por encima también de lo que haya sobre el cuadro: en una conversación nueva, los proyectos se tienen que poder tocar.
    function abrir(...hijos) {
      const encima = form.previousElementSibling;
      const alto = encima ? form.getBoundingClientRect().top - encima.getBoundingClientRect().top : 0;
      menu.style.bottom = `calc(100% + ${Math.max(0, alto) + 6}px)`;
      poner(menu, ...hijos);
      menu.hidden = false;
    }
    function marcar(i, ver) {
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
      const falta = FALTAN[r.motivo];
      incompleta = Boolean(falta);
      vistas = filtrar(r.skills, q);
      // Las de los plugins y las del proyecto, cada grupo junto bajo su rótulo; manda el de la mejor coincidencia.
      const deArriba = Boolean(vistas[0] && vistas[0].de);
      const arriba = vistas.filter((s) => Boolean(s.de) === deArriba);
      vistas = [...arriba, ...vistas.filter((s) => Boolean(s.de) !== deArriba)];
      if (!vistas.length) {
        const nota = r.skills.length ? falta : VACIO[r.motivo] || "Este proyecto no tiene skills.";
        cerrar();
        if (nota) abrir(h("p", { class: "sk-nota" }, nota));
        return;
      }
      filas = vistas.map((s, i) => h("div", { class: s.de ? "sk-fila sk-plug" : "sk-fila", id: `${id}-${i}`, role: "option", title: s.descripcion || null, onclick: () => poner_(s) },
        h("b", {}, `/${s.de ? s.nombre.split(":").pop() : s.nombre}`), s.args ? h("span", { class: "sk-args" }, s.args) : null, h("span", { class: "sk-desc" }, s.descripcion), s.de ? h("span", { class: "sk-de" }, s.de) : null));
      // Sin ninguna de plugin no hay nada que distinguir: sin rótulos.
      const grupo = (rotulo, hijos) => (hijos.length ? h("div", { role: "group", "aria-label": rotulo }, h("div", { class: "sk-grupo", "aria-hidden": "true" }, rotulo), hijos) : null);
      const conPlugin = vistas.some((s) => s.de);
      const grupos = [grupo("De tus plugins", filas.filter((_, i) => vistas[i].de)), grupo("Del proyecto", filas.filter((_, i) => !vistas[i].de))];
      abrir(conPlugin ? (deArriba ? grupos : grupos.reverse()) : filas, falta ? h("p", { class: "sk-nota" }, falta) : null);
      pintada = q;
      const i = antes === null ? 0 : Math.max(0, vistas.findIndex((s) => s.nombre === antes));
      if (!i) menu.scrollTop = 0;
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
      if (r.motivo === "error" && !r.skills.length && parcial && parcial.clave === k) r = { skills: parcial.r.skills, motivo: parcial.r.motivo === "cargando" ? "error" : parcial.r.motivo };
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
      if (ev.key === "Enter" && consulta(ta.value) === vistas[elegida].nombre) { cerrar(); return; }
      // Quizá es una del proyecto que aún no sale: no se cambia por otra que solo la menciona en su descripción.
      if (ev.key === "Enter" && incompleta && !elegida && !porNombre(vistas[0], consulta(ta.value))) { cerrar(); return; }
      usar();
      poner_(vistas[elegida]);
    });
  }

  raiz.SBSK = { ...puro, montar };
})(typeof window !== "undefined" ? window : globalThis);
