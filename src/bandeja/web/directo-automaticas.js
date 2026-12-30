"use strict";
// Las tareas automáticas, en «En directo»: cada fila de «El hilo» (directo-hilo.js) lleva su interruptor y, al abrirla,
// qué empieza sola, «Pausar» y «Foco o veto»; lo que se toca poco va detrás de «Más ajustes», bajo las filas. Un toque
// guarda; lo que se escribe, con su botón. El freno de todo es el Automode (directo-bloqueos.js). No sale si la
// instalación ya tiene su propio lanzador. textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, error: "", guardando: false, cola: Promise.resolve(), pendientes: 0, avisos: new Map(), borrador: {}, enviando: {}, sinRuta: false, pendiente: null, vez: 0, abierto: false, abiertas: new Set() };
  // Con otro lanzador, /api/yo no lo dice: ni se pide ni sale, falle o no la red
  const toca = () => !S.sinRuta && window.SBN.tareasDeClaude();
  const panelNodo = h("div", { class: "aut-panel", id: "aut-panel" });
  // Aparte del resto: un fallo al guardar se ve aunque «Más ajustes» esté cerrado
  const avisoNodo = h("div", { class: "au-aviso", role: "alert" });
  const nodo = h("div", { class: "aut", "data-sin-repintar": "", hidden: true });

  function listas(p) {
    if (p.listas) return p.listas === 1 ? "1 tarea lista" : `${p.listas} tareas listas`;
    if (p.tuyas) return p.tuyas === 1 ? "Ninguna para Claude · 1 tuya" : `Ninguna para Claude · ${p.tuyas} tuyas`;
    return "Ninguna lista";
  }

  const hora = (iso) => new Date(iso).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });

  function estado(d) {
    const encendido = d.proyectos.some((p) => p.activo);
    const vivo = d.trabajando || d.revisando ? `Ahora mismo: ${d.trabajando} en marcha · ${d.revisando} en revisión` : "";
    // La frase de cada freno la da el servidor (la misma que «En directo»); aquí solo la hora local
    let parado = d.paradoFrase || "";
    if (d.parado === "fallando") parado = `Parado: Claude está fallando, lo reintento a las ${hora(d.reintento)}`;
    else if (!encendido && d.parado !== "solo_carpeta") parado = "Apagadas: enciende un proyecto.";
    if (d.pausa.todo) {
      parado = "Todo en pausa: no empiezo tareas nuevas.";
      if (d.apagado === "total") parado = vivo ? "Todo en pausa, pero queda algo en marcha." : "Todo parado: lo que estaba a medias sigue cuando reanudes.";
    }
    return [parado, vivo || (encendido && !parado ? "Nada en marcha." : "")].filter(Boolean);
  }

  const proyecto = (id) => (S.datos && toca() ? S.datos.proyectos.find((p) => p.id === id) : null) || null;

  // Solo en los encendidos: en uno apagado no arranca nada, ni prioritario ni no
  function segmentoPrioritario(p) {
    return h("div", { class: "seg", role: "radiogroup", "aria-label": `Qué tareas empiezan solas en ${p.nombre}` },
      ...[[false, "Todas las tareas"], [true, "Solo lo prioritario"]].map(([v, rotulo]) => h("button", {
        type: "button", role: "radio", class: v === p.soloPrioritario ? "on" : "", "aria-checked": String(v === p.soloPrioritario),
        "data-prio": `${p.id}:${v ? 1 : 0}`, "aria-disabled": String(S.guardando), onclick: () => {
          if (v !== p.soloPrioritario) mandar("/api/automaticas/prioritario", "PUT", { scope: p.id, activo: v }, { clave: `prioritario:${p.id}`, nombre: p.nombre });
        },
      }, rotulo)));
  }

  function interruptor(id) {
    const p = proyecto(id);
    return !p ? null : h("button", {
      type: "button", role: "switch", class: "au-sw" + (p.activo ? " on" : ""), "aria-checked": String(p.activo), "data-sw": p.id,
      "aria-label": `Tareas automáticas en ${p.nombre}`, "aria-disabled": String(S.guardando), onclick: () => alternar(p.id),
    }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {})));
  }

  function filaInterruptor(rotulo, explica, puesto, alPulsar) {
    return h("div", { class: "au-opcion" },
      h("span", { class: "au-txt" }, h("b", {}, rotulo), h("small", {}, explica)),
      h("button", {
        type: "button", role: "switch", class: "au-sw" + (puesto ? " on" : ""), "aria-checked": String(puesto),
        "aria-label": rotulo, "aria-disabled": String(S.guardando), onclick: alPulsar,
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))));
  }

  function filaRepartir(d) {
    return filaInterruptor("Repartir el límite en la semana", "Para que no se gaste todo de golpe: cada día puede gastar su parte.",
      d.repartir, () => guardar({ repartir: !d.repartir }));
  }

  // Apagados de serie: el reparto por horas y lo que para algo que ya está en marcha.
  function filasDeGasto(d) {
    return [
      d.repartir ? filaInterruptor("Repartir por horas, no por días", "Mira lo deprisa que vas y no arranca más si así no llegas a la renovación.",
        d.porHora, () => guardar({ porHora: !d.porHora })) : null,
      filaInterruptor("Parar lo que está en marcha al llegar al límite", "Para 2 puntos antes de tu límite, también las revisiones. La tarea queda en pausa sin perder lo hecho y sigue sola cuando vuelve a haber semana.",
        d.cortar, () => guardar({ cortar: !d.cortar })),
      filaTope(d),
    ];
  }

  // Como los topes de abajo: lo escrito queda «sin guardar», aguanta los repintados y se manda con su botón o Intro.
  function filaTope(d) {
    const guardado = d.topeTarea ? String(d.topeTarea) : "";
    const rotulo = "Tope por tarea (millones de tokens)";
    const campo = h("input", { class: "au-num", type: "number", inputmode: "decimal", "aria-label": rotulo, min: 0, max: 500, step: 1, placeholder: /*tr*/"sin tope" });
    campo.value = S.tope === undefined ? guardado : S.tope || "";
    const sinGuardar = h("span", { class: "au-suma au-mal", role: "status" });
    const boton = h("button", { type: "button", class: "btn sm au-guardar-tope", onclick: () => guardarTope() }, "Guardar tope");
    const refrescar = () => {
      sinGuardar.textContent = S.tope === undefined || S.tope === guardado ? "" : "Sin guardar";
      boton.disabled = S.tope === undefined || S.tope === null || S.tope === guardado;
    };
    const guardarTope = () => {
      if (boton.disabled) return;
      const texto = S.tope;
      // Vacío o 0 es «sin tope»: lo que pide un freno de menos de medio millón se sube a 1, no lo quita
      const n = Number(texto);
      guardar({ topeTarea: n > 0 ? Math.max(1, Math.round(n)) : Math.floor(n) }, undefined, undefined,
        () => { if (S.tope === texto) S.tope = undefined; }); // lo tecleado mientras viajaba sigue sin guardar
    };
    // Con algo que no es un número el campo da "": sería quitar el tope, así que no se deja guardar
    campo.addEventListener("input", () => {
      S.tope = campo.validity.badInput ? null : campo.value === guardado ? undefined : campo.value;
      refrescar();
    });
    campo.addEventListener("keydown", (e) => { if (e.key === "Enter") { guardarTope(); soltarConIntro(e); } });
    refrescar();
    return h("div", { class: "au-tope-tarea" },
      h("label", { class: "au-campo" }, h("span", {}, rotulo), campo),
      h("div", { class: "au-cab" }, sinGuardar, boton),
      h("p", { class: "au-nota" }, "Los tokens son lo que gasta Claude al leer y escribir. Una tarea normal usa unos 0,6 millones: con 2 solo se paran las que se disparan. Opus cuenta el doble. La que lo pase queda en pausa hasta que la reanudes; entonces tiene otro tope entero. Las revisiones se paran al llegar a tu límite, pero no por este tope."));
  }

  // Apagado de serie: una tarea que no quedó cerrada se reintenta con Opus, con un máximo a la semana
  function filaSubir(d) {
    return h("div", { class: "au-opcion au-subir" }, h("span", {}, "Si una tarea falla, reintentar con Opus"),
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Si una tarea falla, reintentar con Opus" },
        ...[0, 1, 3, 5].map((v) => h("button", {
          type: "button", role: "radio", class: v === d.subir ? "on" : "", "aria-checked": String(v === d.subir),
          "aria-disabled": String(S.guardando), onclick: () => { if (v !== d.subir) mandar("/api/automaticas/subir", "PUT", { veces: v }); },
        }, v ? String(v) : "No"))),
      h("small", {}, d.subir ? "veces por semana como mucho. Opus gasta bastante más de tu suscripción." : "Opus gasta bastante más de tu suscripción."));
  }

  // --- el reparto entre proyectos (solo con dos o más encendidos) ---

  const repartirEntre = (cambios) => mandar("/api/automaticas/reparto", "PUT", cambios);

  function reparto(d) {
    const r = d.reparto;
    if (!r) return null;
    const activos = d.proyectos.filter((p) => p.activo);
    // Lo tecleado y aún sin guardar no se pierde al repintar; con otros proyectos, se empieza de nuevo
    const firma = JSON.stringify(r.pct);
    if (!S.cuotas || S.cuotas.firma !== firma) S.cuotas = { firma, valores: Object.fromEntries(activos.map((p) => [p.id, String(r.pct[p.id])])) };
    const v = S.cuotas.valores;
    const num = (id) => (String(v[id]).trim() === "" ? NaN : Number(v[id]));
    const total = () => Math.round(activos.reduce((a, p) => a + (num(p.id) || 0), 0) * 10) / 10;
    const vale = () => activos.every((p) => num(p.id) >= 0 && num(p.id) <= 100) && Math.abs(total() - 100) < 0.05;
    const cambiado = () => activos.some((p) => num(p.id) !== r.pct[p.id]);
    const suma = h("span", { class: "au-suma", role: "status" });
    const boton = h("button", { type: "button", class: "btn sm au-guardar", onclick: () => {
      if (vale()) repartirEntre({ pct: Object.fromEntries(activos.map((p) => [p.id, num(p.id)])) });
    } }, "Guardar reparto");
    const refrescar = () => {
      suma.textContent = vale() ? `Suman ${total()} %` : `Suman ${total()} %: tienen que sumar 100`;
      suma.classList.toggle("au-mal", !vale());
      boton.disabled = S.guardando || !vale() || !cambiado();
    };
    const filas = activos.map((p) => {
      const campo = h("input", { class: "au-pct", type: "number", min: "0", max: "100", step: "1", inputmode: "numeric", "aria-label": `% de ${p.nombre}` });
      campo.value = v[p.id];
      campo.addEventListener("input", () => { v[p.id] = campo.value; refrescar(); });
      campo.addEventListener("keydown", soltarConIntro);
      return h("li", { class: "au-cuota" },
        h("span", { class: "au-punto", style: p.color ? `background:${p.color}` : "" }),
        h("span", { class: "au-txt" }, h("b", {}, p.nombre), h("small", {}, `Esta semana: ${r.gastado[p.id]} % del gasto`)),
        h("label", { class: "au-pct-caja" }, campo, h("span", { "aria-hidden": "true" }, "%")));
    });
    refrescar();
    const nada = activos.every((p) => r.pct[p.id] === 0);
    return h("div", { class: "au-reparto" },
      h("div", { class: "au-cab" },
        h("span", { class: "au-txt" }, h("b", {}, "Reparto entre proyectos"),
          h("small", { class: nada ? "au-mal" : "" }, nada ? "Todos están a 0 %: no arranca ninguna tarea automática." : r.elegido ? "Si a uno no le queda nada listo, su parte la usan los demás. Con 0 % no arranca nada suyo." : "Ahora a partes iguales. Si a uno no le queda nada listo, su parte la usan los demás.")),
        r.elegido ? h("button", { type: "button", class: "btn sm", "aria-disabled": String(S.guardando), onclick: () => repartirEntre({ pct: null }) }, "A partes iguales") : null),
      h("ul", { class: "au-lista" }, ...filas),
      h("div", { class: "au-cab" }, suma, boton),
      h("div", { class: "au-opcion" },
        h("span", { class: "au-txt" }, h("b", {}, "Preguntármelo cada semana"), h("small", {}, "Una carta en el Feed para validarlo o cambiarlo.")),
        h("button", {
          type: "button", role: "switch", class: "au-sw" + (r.cartaSemanal ? " on" : ""), "aria-checked": String(r.cartaSemanal),
          "aria-label": "Preguntármelo cada semana", "aria-disabled": String(S.guardando), onclick: () => repartirEntre({ cartaSemanal: !r.cartaSemanal }),
        }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {})))));
  }

  // --- la memoria de GPU: lo demás (a la vez, RAM y semana) se cambia en las barras de «En directo» ---

  const soltarConIntro = (e) => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } };

  // Lo escrito en un tope no se guarda solo (saldría a medias, o pisaría lo que se toque después): queda como
  // «sin guardar», aguanta los repintados y se manda con su botón o Intro.
  function topes(d) {
    const c = d.concurrencia;
    if (c.gpuTotalGb === null && c.gpuMaxGb === null) return null;
    // Lo que habrá cuando llegue lo que viaja; y si no, lo guardado ahora (la pantalla puede ser de antes)
    const guardado = (k) => {
      if (k in S.enviando) return S.enviando[k];
      const v = S.datos.concurrencia[k];
      return v === null ? "" : String(v);
    };
    const marcas = {}; // «Sin guardar» junto a cada campo: se ve también con el teclado abierto
    const cambiados = () => Object.keys(S.borrador).filter((k) => S.borrador[k] !== guardado(k));
    const sinGuardar = h("span", { class: "au-suma au-mal", role: "status" });
    const boton = h("button", { type: "button", class: "btn sm au-guardar-topes", onclick: () => guardarTopes() }, "Guardar tope");
    const refrescar = () => {
      const sin = cambiados();
      sinGuardar.textContent = sin.length ? "Sin guardar" : "";
      for (const [k, marca] of Object.entries(marcas)) marca.textContent = sin.includes(k) ? "Sin guardar" : "";
      boton.disabled = !cambiados().length || cambiados().some((k) => S.borrador[k] === null);
    };
    const guardarTopes = () => {
      if (boton.disabled) return;
      const envio = Object.fromEntries(cambiados().map((k) => [k, S.borrador[k]]));
      const cuerpo = Object.fromEntries(Object.entries(envio).map(([k, texto]) => [k, texto.trim() ? Number(texto) : null]));
      Object.assign(S.enviando, envio);
      mandar("/api/automaticas/concurrencia", "PUT", cuerpo, {
        clave: "topes",
        // Lo tecleado mientras viajaba sigue sin guardar
        despues: (bien) => {
          for (const [k, texto] of Object.entries(envio)) {
            if (S.enviando[k] === texto) delete S.enviando[k];
            if (bien && S.borrador[k] === texto) delete S.borrador[k];
          }
        },
      });
    };
    const numero = (k, rotulo, atributos) => {
      const campo = h("input", { class: "au-num", type: "number", inputmode: "decimal", "aria-label": rotulo, ...atributos });
      campo.value = k in S.borrador ? S.borrador[k] || "" : guardado(k);
      // Con algo que no es un número el campo da "": sería quitar el tope, así que no se deja guardar
      campo.addEventListener("input", () => {
        if (campo.validity.badInput) S.borrador[k] = null;
        else if (campo.value === guardado(k)) delete S.borrador[k]; // ha vuelto a lo que había
        else S.borrador[k] = campo.value;
        refrescar();
      });
      campo.addEventListener("keydown", (e) => { if (e.key === "Enter") { guardarTopes(); soltarConIntro(e); } });
      marcas[k] = h("small", { class: "au-suma au-mal" });
      return h("label", { class: "au-campo" }, h("span", {}, rotulo, " ", marcas[k]), campo);
    };
    const campo = numero("gpuMaxGb", "Memoria de GPU máxima (GB)", { min: 1, step: 1, placeholder: /*tr*/"sin tope" });
    refrescar();
    return h("div", { class: "au-topes" }, campo, h("div", { class: "au-cab" }, sinGuardar, boton));
  }

  // --- pausa, foco y veto de un proyecto (al abrir su fila) ---

  const TIPO_DE = { foco: "Solo esto", pausa: "Parado", veto: "No tocar" };

  function selector(d, p) {
    const metas = d.objetivos.filter((o) => o.proyecto === p.id);
    const grupo = (tipo, rotulo, opciones) => opciones.length
      ? h("optgroup", { label: rotulo }, ...opciones.map(([id, texto]) => h("option", { value: `${tipo}:${id}` }, texto))) : null;
    const s = h("select", { class: "au-sel", "data-orden": p.id, "aria-label": `Añadir foco o veto en ${p.nombre}` },
      h("option", { value: "" }, "Foco o veto…"),
      grupo("foco", "Trabajar solo en", metas.map((o) => [o.id, o.titulo])),
      grupo("pausa", "Dejar parado", metas.map((o) => [o.id, o.titulo])),
      grupo("veto", "No tocar el área", d.areas.map((a) => [a.id, a.nombre])));
    s.addEventListener("change", () => {
      const corte = s.value.indexOf(":");
      if (corte < 0) return;
      const tipo = s.value.slice(0, corte), id = s.value.slice(corte + 1);
      s.blur(); // ya se ha elegido: que se vea el resultado
      mandar("/api/automaticas/directivas", "POST", { scope: p.id, tipo, [tipo === "veto" ? "areas" : "objetivos"]: [id] },
        { clave: `orden:${p.id}:${tipo}:${id}`, nombre: p.nombre });
    });
    return s;
  }

  // Lo que se enseña bajo la fila abierta de un proyecto; vacío si no está encendido ni parado
  function mandos(id) {
    const p = proyecto(id), d = S.datos;
    if (!p) return null;
    const parado = d.pausa.scopes.includes(p.id);
    if (!p.activo && !parado) return null;
    const suyas = d.directivas.filter((x) => x.proyecto === p.id);
    const frenadas = d.frenadas.filter((x) => x.proyecto === p.id);
    // La lista se hace cuando le toca: lo que ya se haya guardado de otros proyectos se respeta
    const pausar = () => mandar("/api/automaticas/pausa", "PUT", (ultimo) => {
      const otros = ultimo.pausa.scopes.filter((x) => x !== p.id);
      return { scopes: parado ? otros : [...otros, p.id] };
    }, { clave: `pausa:${p.id}`, nombre: p.nombre });
    return h("div", { class: "au-mando", "data-mando": p.id },
      p.activo ? segmentoPrioritario(p) : null,
      h("div", { class: "aut-acc" },
        h("button", { type: "button", class: "btn sm", "data-pausar": p.id, "aria-disabled": String(S.guardando), onclick: pausar }, parado ? "Reanudar" : "Pausar"),
        selector(d, p)),
      ...suyas.map((x) => h("div", { class: "au-orden" },
        h("span", { class: "au-txt" }, h("small", {}, TIPO_DE[x.tipo]), h("span", {}, x.que.join(", ") || x.id)),
        quitar(x.id))),
      h("p", { class: "au-nota" }, "«Pausar» deja acabar lo que está en marcha; «Dejar parado» y «No tocar» lo cortan."),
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

  function panel(d) {
    return [
      ...d.ilegibles.map((x) => ilegible(d, x)),
      reparto(d),
      filaRepartir(d),
      ...filasDeGasto(d),
      filaSubir(d),
      topes(d),
      d.conClave ? null : h("p", { class: "au-nota" }, d.lecturaApagada ? "La lectura de cuota está apagada («leer_cuota = false»): el dato solo llega cuando Claude trabaja. Sin uno reciente, tus límites no se pueden comprobar y las tareas automáticas no arrancan." : "Para saber cuánta semana queda, con la web a la vista o las tareas automáticas encendidas, si el dato tiene más de 15 minutos se pide a Claude Haiku que conteste «ok», como mucho una vez cada 15 minutos. Sale de tu suscripción."),
      h("p", { class: "au-estado", role: "status" }, ...estado(d).map((t) => h("span", {}, t))),
      h("p", { class: "au-nota" }, "Claude trabaja solo las tareas que estén listas y otra conversación revisa cada entrega. Gasta tu suscripción."),
      h("p", { class: "au-nota" }, "Solo hace las tareas cuyo responsable es Claude: abre una y pulsa «Que la haga Claude»."),
      h("p", { class: "au-nota" }, "En cada proyecto van primero las de más prioridad; a igualdad, la de fecha límite más cercana y luego la más antigua."),
      d.proyectos.some((p) => p.activo && p.soloPrioritario) ? h("p", { class: "au-nota" }, "«Solo lo prioritario»: empiezan solas las urgentes y las altas, y las que hacen falta para llegar a ellas.") : null,
    ];
  }

  // Con todo apagado, las barras de «Tu equipo» salen al abrir: se ve cuánto van a gastar antes de encender
  const asomar = () => { if (window.SBN_CONC && window.SBN_CONC.asomar) window.SBN_CONC.asomar(S.abierto && !!S.datos && !S.datos.proyectos.some((p) => p.activo)); };
  const boton = h("button", { type: "button", class: "hilo-mas aut-abrir", "aria-controls": "aut-panel", "aria-expanded": "false", onclick: () => { S.abierto = !S.abierto; pintar(); asomar(); } }, "Más ajustes ›");
  nodo.append(boton, panelNodo, avisoNodo);

  function pintar() {
    // Las filas de «El hilo» enseñan lo mismo que esto
    if (window.SBN_HILO) window.SBN_HILO.pintar();
    // Con un campo a medio escribir no se rehace (se perdería lo tecleado y el foco): al salir de él, con lo último leído
    if (window.SBN.aplazar(nodo, pintar)) return;
    nodo.hidden = !toca() || (!S.datos && !S.error);
    boton.setAttribute("aria-expanded", String(S.abierto));
    boton.textContent = S.abierto ? "Cerrar ajustes" : "Más ajustes ›";
    panelNodo.hidden = !S.abierto;
    const enGuardar = nodo.contains(document.activeElement) && [".au-guardar", ".au-guardar-topes", ".au-guardar-tope"].find((c) => document.activeElement.matches(c));
    if (!S.datos) {
      panelNodo.hidden = false;
      boton.hidden = true;
      poner(panelNodo, ...(S.error ? [h("div", { class: "aj-error" }, h("p", {}, S.error),
        h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; cargar(); } }, "Reintentar"))] : []));
      return;
    }
    boton.hidden = false;
    poner(panelNodo, ...(S.abierto ? panel(S.datos).filter(Boolean) : []));
    if (enGuardar) nodo.querySelector(enGuardar)?.focus({ preventScroll: true }); // el teclado no pierde el sitio
  }

  function alternar(id) {
    const p = proyecto(id);
    if (!p) return;
    const activo = !p.activo;
    encolar(`proyecto:${id}`, async () => {
      const d = S.datos;
      if (!d) return "";
      try {
        S.datos = await api("/api/automaticas/proyectos", { metodo: "PUT", limiteMs: LIMITE_MS, cuerpo: {
          if_version: d.version, proyectos: d.proyectos.filter((x) => (x.id === id ? activo : x.activo)).map((x) => x.id),
        } });
      } catch (e) {
        if (e.status !== 409) throw e;
        await cargarUna();
        return "Otra pestaña lo había cambiado: mira cómo queda y vuelve a elegir.";
      }
      // «Tu equipo» y el Automode aparecen o se van con esto
      if (window.SBN.refrescarSecciones) window.SBN.refrescarSecciones("directo");
      return "";
    }, p.nombre);
  }

  function avisar(clave, texto) {
    if (texto) S.avisos.set(clave, texto); else S.avisos.delete(clave);
    // Se cierra al tocarlo: el campo ya enseña lo que había, y volver a poner lo mismo no guarda nada
    poner(avisoNodo, ...[...new Set(S.avisos.values())].map((t) => h("p", { class: "pm-aviso mal", onclick: () => { S.avisos.clear(); avisoNodo.replaceChildren(); } }, t)));
  }

  const LIMITE_MS = 20000; // una petición que no contesta no deja la cola parada para siempre

  // Lo que se dice cuando no se ha podido; `nombre`, el proyecto del que era. Con la petición cortada por tiempo no se
  // sabe si llegó: se avisa y después se vuelve a leer.
  async function fallo(e, clave, nombre) {
    if (e.limitado) {
      avisar(clave, e.message); pintar();
      await cargarUna();
      return e.message;
    }
    if (e.status === 0 || e.status >= 502) return nombre ? `Sin conexión con el PC: no se ha guardado lo de ${nombre}` : "Sin conexión con el PC: no se ha guardado";
    return e.message || "No se pudo guardar.";
  }

  // Los guardados van uno detrás de otro: ninguno se descarta. `enviar` devuelve el aviso, si lo hay; el aviso de uno
  // solo lo quita otro guardado de lo mismo que salga bien.
  function encolar(clave, enviar, nombre) {
    S.pendientes += 1; S.guardando = true;
    S.cola = S.cola.then(async () => {
      let mal = "";
      S.vez++; // lo leído antes de este guardado, o mientras viaja, ya es viejo
      try { mal = await enviar(); } catch (e) { mal = await fallo(e, clave, nombre); }
      S.vez++;
      avisar(clave, mal);
      S.pendientes -= 1;
      S.guardando = S.pendientes > 0;
      pintar();
    }).catch((e) => console.error("bandeja: tareas automáticas", e));
    pintar();
  }

  // `cambio`: lo que cambia o, si depende de lo que haya cuando le toque, una función de ello
  function guardar(cambio, clave, nombre, despues) {
    if (!S.datos) return;
    encolar(clave || Object.keys(cambio).join(), async () => {
      const d = S.datos;
      if (!d) return "";
      try {
        S.datos = await api("/api/automaticas", { metodo: "PUT", limiteMs: LIMITE_MS, cuerpo: {
          if_version: d.version, proyectos: d.proyectos.filter((p) => p.activo).map((p) => p.id), aLaVez: d.aLaVez, limite: d.limite, repartir: d.repartir,
          ...(typeof cambio === "function" ? cambio(d) : cambio),
        } });
        if (despues) despues();
      } catch (e) {
        if (e.status !== 409) throw e;
        await cargarUna();
        return "Otra pestaña lo había cambiado: mira cómo queda y vuelve a elegir.";
      }
      return "";
    }, nombre);
  }

  // `cuerpo`: lo que se manda o, si depende de lo que haya cuando le toque, una función de ello. `despues` corre haya ido
  // bien o no.
  function mandar(ruta, metodo, cuerpo, { clave, nombre, despues } = {}) {
    encolar(clave || `${ruta} ${Object.keys(cuerpo || {}).join()}`, async () => {
      const c = typeof cuerpo === "function" ? cuerpo(S.datos) : cuerpo;
      let bien = false;
      try {
        S.datos = await api(ruta, { metodo, limiteMs: LIMITE_MS, ...(c ? { cuerpo: c } : {}) });
        bien = true;
      } finally {
        if (!bien && despues) despues(false);
      }
      if (despues) despues(true);
      return "";
    }, nombre);
  }

  async function cargarUna() {
    const vez = S.vez;
    try {
      const d = await api("/api/automaticas", { limiteMs: LIMITE_MS });
      if (vez !== S.vez) return; // se guardó mientras: no pisa lo nuevo
      S.sinRuta = !d.disponible;
      S.datos = d.disponible ? d : null;
      S.error = "";
    } catch (e) {
      if (e.status === 404) S.sinRuta = true; // un núcleo sin esta ruta: no sale
      else if (!S.datos) S.error = e.status === 0 ? "Sin conexión con el PC." : "No se pudieron leer las tareas automáticas.";
    }
  }
  async function cargar() { await cargarUna(); pintar(); }

  // «Solo la carpeta del proyecto» es un fichero, no un documento: nadie avisa de que cambió
  window.addEventListener("sbn:solo-carpeta", () => { if (toca() && nodo.isConnected) cargar(); });

  // La usa «El hilo», que es la sección de «En directo» donde vive todo esto
  window.SBN_AUTO = {
    nodo, interruptor, mandos, proyecto,
    fallo: () => !!(toca() && !S.datos && S.error),
    proyectos: () => (S.datos && toca() ? S.datos.proyectos : []),
    pausa: () => (S.datos && toca() ? S.datos.pausa : null),
    // Por qué no arranca nada, habiendo encendidos (con un mínimo puesto no se dice)
    frase: () => (S.datos && toca() && S.datos.proyectos.some((p) => p.activo) && !S.datos.concurrencia.min && S.datos.paradoFrase) || "",
    listas: (id) => { const p = proyecto(id); return p ? listas(p) : ""; },
    montar() { pintar(); if (toca() && !S.datos) cargar(); },
    refrescar() { if (toca()) cargar(); },
    cambios(lista) {
      const suyo = lista.some(([c, id]) => (c === "config" && /^(automaticas|bloqueos|niveles|relleno|concurrencia|apagado)/.test(String(id))) || c === "directivas" || c === "goals" || c === "tasks" || c === "runs" || c === "uso");
      if (!suyo || !toca() || S.guardando || S.pendiente || !nodo.isConnected) return;
      S.pendiente = setTimeout(() => { S.pendiente = null; cargar(); }, 2000); // un run escribe a cada paso
    },
  };
})();
