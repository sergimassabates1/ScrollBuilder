"use strict";
// Ajustes › «Tareas automáticas»: Claude trabaja solo las tareas listas de los proyectos que se
// enciendan y otra conversación revisa cada entrega. Apagado de serie. Un toque guarda. Cuelga debajo
// de «Respuestas más cortas» y no sale si la instalación ya tiene su propio lanzador. textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, error: "", guardando: false, aviso: "", sinRuta: false, pendiente: null, abiertas: new Set() };
  // Con otro lanzador, /api/yo no lo dice: ni se pide ni sale, falle o no la red
  const toca = () => !S.sinRuta && window.SBN.tareasDeClaude();
  const nodo = h("section", { class: "pm au", "aria-label": "Tareas automáticas", hidden: true });

  function listas(p) {
    if (p.listas) return p.listas === 1 ? "1 tarea lista" : `${p.listas} tareas listas`;
    if (p.tuyas) return p.tuyas === 1 ? "Ninguna para Claude · 1 tuya" : `Ninguna para Claude · ${p.tuyas} tuyas`;
    return "Ninguna lista";
  }

  const hora = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function estado(d) {
    const encendido = d.proyectos.some((p) => p.activo);
    const vivo = d.trabajando || d.revisando ? `Ahora mismo: ${d.trabajando} en marcha · ${d.revisando} en revisión` : "";
    let parado = "";
    if (d.parado === "limite") parado = `Has llegado al ${d.limite} %: no arranco nada más hasta que se renueve tu semana.`;
    else if (d.parado === "ritmo") parado = `Reparto tu límite en la semana: a estas alturas toca hasta el ${d.toca} % y ya está gastado. Arranco cuando pase más semana.`;
    else if (d.parado === "agotada") parado = "Tu suscripción está agotada por ahora: espero a que se renueve.";
    else if (d.parado === "sin_sesion") parado = "Parado: Claude no tiene la sesión iniciada";
    else if (d.parado === "fallando") parado = `Parado: Claude está fallando, lo reintento a las ${hora(d.reintento)}`;
    else if (d.parado === "sin_fecha") parado = "No sé cuándo se renueva tu semana: con «Repartir el límite en la semana» encendido no arranco nada hasta saberlo.";
    else if (d.parado === "sin_dato") parado = "Sin dato de uso: no arranco nada hasta tener uno reciente.";
    else if (!encendido) parado = "Apagadas: enciende un proyecto.";
    if (d.pausa.todo) parado = "Todo en pausa: no empiezo tareas nuevas.";
    return [parado, vivo || (encendido && !parado ? "Nada en marcha." : "")].filter(Boolean);
  }

  function segmento(nombre, opciones, vigente, rotulo, campo) {
    return h("div", { class: "seg", role: "radiogroup", "aria-label": nombre },
      ...opciones.map((v) => h("button", {
        type: "button", role: "radio", class: v === vigente ? "on" : "", "aria-checked": String(v === vigente),
        "aria-disabled": String(S.guardando), onclick: () => { if (v !== vigente) guardar({ [campo]: v }); },
      }, rotulo(v))));
  }

  function fila(p) {
    return h("li", { class: "au-fila" },
      h("span", { class: "au-punto", style: p.color ? `background:${p.color}` : "" }),
      h("span", { class: "au-txt" }, h("b", {}, p.nombre), h("small", {}, listas(p))),
      h("button", {
        type: "button", role: "switch", class: "au-sw" + (p.activo ? " on" : ""), "aria-checked": String(p.activo),
        "aria-label": `Tareas automáticas en ${p.nombre}`, "aria-disabled": String(S.guardando), onclick: () => alternar(p.id),
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))));
  }

  function filaRepartir(d) {
    return h("div", { class: "au-opcion" },
      h("span", { class: "au-txt" }, h("b", {}, "Repartir el límite en la semana"),
        h("small", {}, "Para que no se gaste todo de golpe: cada día puede gastar su parte.")),
      h("button", {
        type: "button", role: "switch", class: "au-sw" + (d.repartir ? " on" : ""), "aria-checked": String(d.repartir),
        "aria-label": "Repartir el límite en la semana", "aria-disabled": String(S.guardando),
        onclick: () => guardar({ repartir: !d.repartir }),
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))));
  }

  // --- pausa, foco y veto ---

  const TIPO_DE = { foco: "Solo esto", pausa: "Parado", veto: "No tocar" };

  function selector(d, p) {
    const metas = d.objetivos.filter((o) => o.proyecto === p.id);
    const grupo = (tipo, rotulo, opciones) => opciones.length
      ? h("optgroup", { label: rotulo }, ...opciones.map(([id, texto]) => h("option", { value: `${tipo}:${id}` }, texto))) : null;
    const s = h("select", { class: "au-sel", "aria-label": `Añadir foco o veto en ${p.nombre}` },
      h("option", { value: "" }, "Añadir foco o veto…"),
      grupo("foco", "Trabajar solo en", metas.map((o) => [o.id, o.titulo])),
      grupo("pausa", "Dejar parado", metas.map((o) => [o.id, o.titulo])),
      grupo("veto", "No tocar el área", d.areas.map((a) => [a.id, a.nombre])));
    s.addEventListener("change", () => {
      const corte = s.value.indexOf(":");
      if (corte < 0) return;
      const tipo = s.value.slice(0, corte), id = s.value.slice(corte + 1);
      mandar("/api/automaticas/directivas", "POST", { scope: p.id, tipo, [tipo === "veto" ? "areas" : "objetivos"]: [id] });
    });
    return s;
  }

  function mando(d, p) {
    const parado = d.pausa.scopes.includes(p.id);
    const suyas = d.directivas.filter((x) => x.proyecto === p.id);
    const frenadas = d.frenadas.filter((x) => x.proyecto === p.id);
    const otros = d.pausa.scopes.filter((x) => x !== p.id);
    return h("li", { class: "au-mando" },
      h("div", { class: "au-cab" },
        h("span", { class: "au-punto", style: p.color ? `background:${p.color}` : "" }),
        h("span", { class: "au-txt" }, h("b", {}, p.nombre), parado ? h("small", {}, "En pausa") : null),
        h("button", { type: "button", class: "btn sm", "aria-disabled": String(S.guardando),
          onclick: () => mandar("/api/automaticas/pausa", "PUT", { scopes: parado ? otros : [...otros, p.id] }),
        }, parado ? "Reanudar" : "Pausar")),
      ...suyas.map((x) => h("div", { class: "au-orden" },
        h("span", { class: "au-txt" }, h("small", {}, TIPO_DE[x.tipo]), h("span", {}, x.que.join(", ") || x.id)),
        quitar(x.id))),
      selector(d, p),
      frenadas.length ? detalle(p.id, frenadas) : null);
  }

  function detalle(id, frenadas) {
    const nodoDet = h("details", { class: "au-frenadas", ...(S.abiertas.has(id) ? { open: "" } : {}) },
      h("summary", {}, frenadas.length === 1 ? "1 tarea no arranca" : `${frenadas.length} tareas no arrancan`),
      h("ul", {}, ...frenadas.map((t) => h("li", {}, h("b", {}, t.id), ` ${t.titulo}`, h("small", {}, t.motivo.charAt(0).toUpperCase() + t.motivo.slice(1))))));
    nodoDet.addEventListener("toggle", () => { if (nodoDet.open) S.abiertas.add(id); else S.abiertas.delete(id); });
    return nodoDet;
  }

  // Lo que está guardado y no se entiende: no se aplica, se dice y se puede quitar
  function ilegible(d, x) {
    const donde = (d.proyectos.find((p) => p.id === x.proyecto) || {}).nombre || x.proyecto;
    const que = [TIPO_DE[x.tipo] || x.tipo, donde, x.cita ? `«${x.cita}»` : ""].filter(Boolean).join(" · ");
    return h("div", { class: "au-orden" },
      h("span", { class: "au-txt" }, h("span", {}, que || x.id), h("small", { class: "au-mal" }, "No se entiende: no se está aplicando.")),
      quitar(x.id));
  }

  function quitar(id) {
    return h("button", { type: "button", class: "btn sm", "aria-disabled": String(S.guardando),
      onclick: () => mandar(`/api/automaticas/directivas/${encodeURIComponent(id)}`, "DELETE"),
    }, "Quitar");
  }

  function mandos(d) {
    const vistos = d.proyectos.filter((p) => p.activo || d.pausa.scopes.includes(p.id));
    if (!vistos.length && !d.pausa.todo && !d.ilegibles.length) return null;
    return h("div", { class: "au-mandos" },
      h("div", { class: "au-cab" },
        h("span", { class: "au-txt" }, h("b", {}, "Pausa y foco"),
          h("small", {}, "En pausa no empieza tareas nuevas; lo que está en marcha termina y se revisa.")),
        h("button", { type: "button", class: "btn sm", "aria-disabled": String(S.guardando),
          onclick: () => mandar("/api/automaticas/pausa", "PUT", { todo: !d.pausa.todo }),
        }, d.pausa.todo ? "Reanudar todo" : "Pausar todo")),
      ...d.ilegibles.map((x) => ilegible(d, x)),
      vistos.length ? h("ul", { class: "au-lista" }, ...vistos.map((p) => mando(d, p))) : null);
  }

  function pintar() {
    nodo.hidden = !toca() || (!S.datos && !S.error);
    const cabeza = [h("h2", {}, "Tareas automáticas"),
      h("p", { class: "pm-sub" }, "Claude trabaja solo las tareas que estén listas y otra conversación revisa cada entrega. Gasta tu suscripción.")];
    const d = S.datos;
    if (!d) {
      poner(nodo, ...cabeza, h("div", { class: "aj-error" }, h("p", {}, S.error),
        h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; cargar(); } }, "Reintentar")));
      return;
    }
    if (!d.proyectos.length) {
      poner(nodo, ...cabeza, h("p", { class: "au-vacio" }, "Todavía no tienes proyectos. Añade uno para poder encenderlas."));
      return;
    }
    poner(nodo, ...cabeza,
      h("ul", { class: "au-lista" }, ...d.proyectos.map(fila)),
      h("p", { class: "au-nota" }, "Solo hace las tareas cuyo responsable es Claude: abre una y pulsa «Que la haga Claude»."),
      h("div", { class: "au-opcion" }, h("span", {}, "A la vez"),
        segmento("A la vez", d.opciones.aLaVez, d.aLaVez, (v) => String(v), "aLaVez")),
      h("div", { class: "au-opcion" }, h("span", {}, "Parar al llegar a"),
        segmento("Parar al llegar a", d.opciones.limite, d.limite, (v) => `${v} %`, "limite"),
        h("small", {}, "de tu límite semanal")),
      filaRepartir(d),
      h("p", { class: "au-estado", role: "status" }, ...estado(d).map((t) => h("span", {}, t))),
      S.aviso ? h("p", { class: "pm-aviso mal", role: "alert" }, S.aviso) : null,
      mandos(d));
  }

  function alternar(id) {
    if (!S.datos) return;
    guardar({ proyectos: S.datos.proyectos.filter((p) => (p.id === id ? !p.activo : p.activo)).map((p) => p.id) });
  }

  async function guardar(cambio) {
    const d = S.datos;
    if (S.guardando || !d) return;
    S.guardando = true; S.aviso = ""; pintar();
    try {
      S.datos = await api("/api/automaticas", { metodo: "PUT", cuerpo: {
        if_version: d.version, proyectos: d.proyectos.filter((p) => p.activo).map((p) => p.id), aLaVez: d.aLaVez, limite: d.limite, repartir: d.repartir, ...cambio,
      } });
    } catch (e) {
      if (e.status === 409) { await cargarUna(); S.aviso = "Otra pestaña lo había cambiado: mira cómo queda y vuelve a elegir."; }
      else S.aviso = e.message || "No se pudo guardar.";
    }
    S.guardando = false;
    pintar();
  }

  async function mandar(ruta, metodo, cuerpo) {
    if (S.guardando) return;
    S.guardando = true; S.aviso = ""; pintar();
    try { S.datos = await api(ruta, { metodo, ...(cuerpo ? { cuerpo } : {}) }); }
    catch (e) { S.aviso = e.message || "No se pudo guardar."; }
    S.guardando = false;
    pintar();
  }

  async function cargarUna() {
    try {
      const d = await api("/api/automaticas");
      S.sinRuta = !d.disponible;
      S.datos = d.disponible ? d : null;
      S.error = "";
    } catch (e) {
      if (e.status === 404) S.sinRuta = true; // un núcleo sin esta ruta: no sale
      else if (!S.datos) S.error = e.status === 0 ? "Sin conexión con el PC." : "No se pudieron leer las tareas automáticas.";
    }
  }
  async function cargar() { await cargarUna(); pintar(); }

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar, cambiosAj = SBAJ.cambios;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      if (!nodo.isConnected) SBAJ.nodo.append(nodo);
      pintar();
      if (toca()) cargar();
    };
    SBAJ.cambios = (lista) => {
      cambiosAj.call(SBAJ, lista);
      const suyo = lista.some(([c, id]) => (c === "config" && /^(automaticas|bloqueos|relleno)/.test(String(id))) || c === "directivas" || c === "goals" || c === "tasks" || c === "runs" || c === "uso");
      if (!suyo || !toca() || S.guardando || S.pendiente || !nodo.isConnected) return;
      S.pendiente = setTimeout(() => { S.pendiente = null; cargar(); }, 2000); // un run escribe a cada paso
    };
  }
})();
