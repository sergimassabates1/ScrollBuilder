"use strict";
// Ajustes › «Tareas automáticas»: Claude trabaja solo las tareas listas de los proyectos que se
// enciendan y otra conversación revisa cada entrega. Apagado de serie. Un toque guarda; los topes que se
// escriben, con su botón. Cuelga debajo
// de «Respuestas más cortas» y no sale si la instalación ya tiene su propio lanzador. textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, error: "", guardando: false, cola: Promise.resolve(), pendientes: 0, avisos: new Map(), mas: false, borrador: {}, frenos: 0, sinRuta: false, pendiente: null, abiertas: new Set() };
  // Con otro lanzador, /api/yo no lo dice: ni se pide ni sale, falle o no la red
  const toca = () => !S.sinRuta && window.SBN.tareasDeClaude();
  const nodo = h("section", { class: "pm au", "aria-label": "Tareas automáticas", "data-sin-repintar": "", hidden: true });
  // Aparte del resto: un fallo al guardar se ve aunque la sección esté esperando a que salgas de un campo
  const avisoNodo = h("div", { class: "au-aviso", role: "alert" });

  function listas(p) {
    if (p.listas) return p.listas === 1 ? "1 tarea lista" : `${p.listas} tareas listas`;
    if (p.tuyas) return p.tuyas === 1 ? "Ninguna para Claude · 1 tuya" : `Ninguna para Claude · ${p.tuyas} tuyas`;
    return "Ninguna lista";
  }

  const hora = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function estado(d) {
    const encendido = d.proyectos.some((p) => p.activo);
    const vivo = d.trabajando || d.revisando ? `Ahora mismo: ${d.trabajando} en marcha · ${d.revisando} en revisión` : "";
    // La frase de cada freno la da el servidor (la misma que «En directo»); aquí solo la hora local
    let parado = d.paradoFrase || "";
    if (d.parado === "fallando") parado = `Parado: Claude está fallando, lo reintento a las ${hora(d.reintento)}`;
    else if (!encendido) parado = "Apagadas: enciende un proyecto.";
    if (d.pausa.todo) {
      parado = "Todo en pausa: no empiezo tareas nuevas.";
      if (d.apagado === "total") parado = vivo ? "Todo en pausa, pero queda algo en marcha." : "Todo parado: lo que estaba a medias sigue cuando reanudes.";
    }
    return [parado, vivo || (encendido && !parado ? "Nada en marcha." : "")].filter(Boolean);
  }

  const techoPuesto = (d) => d.concurrencia.techo;

  function segmentoLimite(d) {
    const vigente = techoPuesto(d) === null ? d.limite : techoPuesto(d);
    return h("div", { class: "seg", role: "radiogroup", "aria-label": "Parar al llegar a" },
      ...d.opciones.limite.map((v) => h("button", {
        type: "button", role: "radio", class: v === vigente ? "on" : "", "aria-checked": String(v === vigente),
        "aria-disabled": String(S.guardando), onclick: () => {
          const escrito = "techo" in S.borrador;
          delete S.borrador.techo; // manda el último toque
          if (v !== vigente) ajustar({ limite: v }); else if (escrito) pintar();
        },
      }, `${v} %`)));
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

  // --- cuántas a la vez y sus topes ---

  const ajustar = (cambios) => mandar("/api/automaticas/concurrencia", "PUT", cambios);

  function selectorALaVez(d) {
    const propio = d.concurrencia.max;
    const otro = propio !== null && !d.opciones.aLaVez.includes(propio);
    const vigente = S.mas || otro ? "mas" : (propio === null ? d.aLaVez : propio);
    return h("div", { class: "seg", role: "radiogroup", "aria-label": "A la vez" },
      ...[...d.opciones.aLaVez, "mas"].map((v) => h("button", {
        type: "button", role: "radio", class: v === vigente ? "on" : "", "aria-checked": String(v === vigente),
        "aria-disabled": String(S.guardando), onclick: () => {
          if (v === "mas") { S.mas = true; pintar(); return; }
          S.mas = false;
          delete S.borrador.max; // manda el último toque
          if (v === vigente) pintar(); else ajustar({ aLaVez: v });
        },
      }, v === "mas" ? "Más" : String(v))));
  }

  const soltarConIntro = (e) => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } };

  // Lo escrito en un tope no se guarda solo (saldría a medias, o pisaría lo que se toque después): queda como
  // «sin guardar», aguanta los repintados y se manda con «Guardar topes» o Intro.
  function topes(d) {
    const c = d.concurrencia;
    const puestos = c.ramMaxGb !== null || c.gpuMaxGb !== null || c.techo !== null || (c.max !== null && c.max > 3);
    if (!S.mas && !puestos && !Object.keys(S.borrador).length) return null;
    const guardado = (k) => (c[k] === null ? "" : String(c[k]));
    const cambiados = () => Object.keys(S.borrador).filter((k) => S.borrador[k] !== guardado(k));
    const sinGuardar = h("span", { class: "au-suma au-mal", role: "status" });
    const boton = h("button", { type: "button", class: "btn sm au-guardar-topes", onclick: () => guardarTopes() }, "Guardar topes");
    const refrescar = () => {
      sinGuardar.textContent = cambiados().length ? "Sin guardar" : "";
      boton.disabled = !cambiados().length || cambiados().some((k) => S.borrador[k] === null);
    };
    const guardarTopes = () => {
      if (boton.disabled) return;
      const envio = Object.fromEntries(cambiados().map((k) => [k, S.borrador[k]]));
      const cuerpo = Object.fromEntries(Object.entries(envio).map(([k, texto]) => {
        const v = texto.trim() ? Number(texto) : null;
        return [k, k === "techo" && v !== null ? v / 100 : v];
      }));
      mandar("/api/automaticas/concurrencia", "PUT", cuerpo, {
        clave: "topes",
        // Lo tecleado mientras viajaba sigue sin guardar
        despues: () => { for (const [k, texto] of Object.entries(envio)) if (S.borrador[k] === texto) delete S.borrador[k]; },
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
      return h("label", { class: "au-campo" }, h("span", {}, rotulo), campo);
    };
    const campos = [
      numero("max", "Como mucho a la vez", { min: 0, max: c.tope, step: 1, placeholder: String(d.aLaVez) }),
      c.ramTotalGb !== null ? numero("ramMaxGb", "Memoria RAM máxima (GB)", { min: 1, step: 1, placeholder: /*tr*/"automático" }) : null,
      c.gpuTotalGb !== null ? numero("gpuMaxGb", "Memoria de GPU máxima (GB)", { min: 1, step: 1, placeholder: /*tr*/"sin tope" }) : null,
      numero("techo", "Otro tope semanal (%)", { min: 30, max: 100, step: 1, placeholder: String(d.limite) }),
    ];
    refrescar();
    return h("div", { class: "au-topes" }, ...campos,
      h("div", { class: "au-cab" }, sinGuardar, boton),
      h("p", { class: "au-nota" }, c.ramTotalGb !== null
        ? "Por encima de 3 a la vez no arranco nada que no quepa en la memoria o con el equipo muy cargado."
        : "Este equipo no dice cuánta memoria tiene: no puedo frenar por recursos."));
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
      s.blur(); // ya se ha elegido: que se vea el resultado
      mandar("/api/automaticas/directivas", "POST", { scope: p.id, tipo, [tipo === "veto" ? "areas" : "objetivos"]: [id] },
        { clave: `orden:${p.id}:${tipo}:${id}` });
    });
    return s;
  }

  function mando(d, p) {
    const parado = d.pausa.scopes.includes(p.id);
    const suyas = d.directivas.filter((x) => x.proyecto === p.id);
    const frenadas = d.frenadas.filter((x) => x.proyecto === p.id);
    // La lista se hace cuando le toca: lo que ya se haya guardado de otros proyectos se respeta
    const pausar = () => mandar("/api/automaticas/pausa", "PUT", (ultimo) => {
      const otros = ultimo.pausa.scopes.filter((x) => x !== p.id);
      return { scopes: parado ? otros : [...otros, p.id] };
    }, { clave: `pausa:${p.id}` });
    return h("li", { class: "au-mando" },
      h("div", { class: "au-cab" },
        h("span", { class: "au-punto", style: p.color ? `background:${p.color}` : "" }),
        h("span", { class: "au-txt" }, h("b", {}, p.nombre), parado ? h("small", {}, "En pausa") : null),
        h("button", { type: "button", class: "btn sm", "aria-disabled": String(S.guardando),
          onclick: pausar,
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
          h("small", {}, "«Pausar» deja acabar lo que está en marcha; «Dejar parado» y «No tocar» lo cortan.")),
        h("button", { type: "button", class: "btn sm", "aria-disabled": String(d.pausa.todo && S.guardando),
          onclick: () => (d.pausa.todo
            ? mandar("/api/automaticas/pausa", "PUT", { todo: false }, { clave: /*id*/"todo", siSinFreno: true })
            : frenar("/api/automaticas/pausa", { todo: true })),
        }, d.pausa.todo ? "Reanudar todo" : "Pausar todo")),
      d.pausa.todo && (d.trabajando || d.revisando) ? h("div", { class: "au-orden" },
        h("span", { class: "au-txt" }, h("small", {}, "Lo que está en marcha sigue hasta terminar.")),
        h("button", { type: "button", class: "btn sm",
          onclick: () => frenar("/api/automaticas/apagado", { modo: "total" }),
        }, "Parar también eso")) : null,
      ...d.ilegibles.map((x) => ilegible(d, x)),
      vistos.length ? h("ul", { class: "au-lista" }, ...vistos.map((p) => mando(d, p))) : null);
  }

  function pintar() {
    // Con un campo a medio escribir no se rehace (se perdería lo tecleado y el foco): al salir de él, con lo último leído
    if (window.SBN.aplazar(nodo, pintar)) return;
    nodo.hidden = !toca() || (!S.datos && !S.error);
    const cabeza = [h("h2", {}, "Tareas automáticas"),
      h("p", { class: "pm-sub" }, "Claude trabaja solo las tareas que estén listas y otra conversación revisa cada entrega. Gasta tu suscripción.")];
    const d = S.datos;
    const enGuardar = nodo.contains(document.activeElement) && [".au-guardar", ".au-guardar-topes"].find((c) => document.activeElement.matches(c));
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
      h("p", { class: "au-nota" }, "En cada proyecto van primero las de más prioridad; a igualdad, la de fecha límite más cercana y luego la más antigua."),
      reparto(d),
      h("div", { class: "au-opcion" }, h("span", {}, "A la vez"),
        selectorALaVez(d)),
      topes(d),
      h("div", { class: "au-opcion" }, h("span", {}, "Parar al llegar a"),
        segmentoLimite(d),
        h("small", {}, techoPuesto(d) === null ? "de tu límite semanal" : `de tu límite semanal · ahora manda tu tope del ${techoPuesto(d)} %`)),
      filaRepartir(d),
      filaSubir(d),
      h("p", { class: "au-estado", role: "status" }, ...estado(d).map((t) => h("span", {}, t))),
      avisoNodo,
      mandos(d));
    if (enGuardar) nodo.querySelector(enGuardar)?.focus({ preventScroll: true }); // el teclado no pierde el sitio
  }

  function alternar(id) {
    const p = S.datos && S.datos.proyectos.find((x) => x.id === id);
    if (!p) return;
    const activo = !p.activo;
    guardar((d) => ({ proyectos: d.proyectos.filter((x) => (x.id === id ? activo : x.activo)).map((x) => x.id) }), `proyecto:${id}`);
  }

  function avisar(clave, texto) {
    if (texto) S.avisos.set(clave, texto); else S.avisos.delete(clave);
    // Se cierra al tocarlo: el campo ya enseña lo que había, y volver a poner lo mismo no guarda nada
    poner(avisoNodo, ...[...new Set(S.avisos.values())].map((t) => h("p", { class: "pm-aviso mal", onclick: () => { S.avisos.clear(); avisoNodo.replaceChildren(); } }, t)));
  }

  const LIMITE_MS = 20000; // una petición que no contesta no deja la cola parada para siempre

  // Lo que se dice cuando no se ha podido; con la petición cortada por tiempo no se sabe si llegó: se vuelve a leer
  async function fallo(e) {
    if (e.limitado) { await cargarUna(); return e.message; }
    if (e.status === 0 || e.status >= 502) return "Sin conexión con el PC: no se ha guardado";
    return e.message || "No se pudo guardar.";
  }

  // Los guardados van uno detrás de otro: ninguno se descarta. `enviar` devuelve el aviso, si lo hay; el aviso de uno
  // solo lo quita otro guardado de lo mismo que salga bien.
  function encolar(clave, enviar) {
    S.pendientes += 1; S.guardando = true;
    S.cola = S.cola.then(async () => {
      let mal = "";
      try { mal = await enviar(); } catch (e) { mal = await fallo(e); }
      avisar(clave, mal);
      S.pendientes -= 1;
      S.guardando = S.pendientes > 0;
      pintar();
    }).catch((e) => console.error("bandeja: tareas automáticas", e));
    pintar();
  }

  // `cambio`: lo que cambia o, si depende de lo que haya cuando le toque, una función de ello
  function guardar(cambio, clave) {
    if (!S.datos) return;
    encolar(clave || Object.keys(cambio).join(), async () => {
      const d = S.datos;
      if (!d) return "";
      const frenos = S.frenos;
      try {
        const r = await api("/api/automaticas", { metodo: "PUT", limiteMs: LIMITE_MS, cuerpo: {
          if_version: d.version, proyectos: d.proyectos.filter((p) => p.activo).map((p) => p.id), aLaVez: d.aLaVez, limite: d.limite, repartir: d.repartir,
          ...(typeof cambio === "function" ? cambio(d) : cambio),
        } });
        if (S.frenos === frenos) S.datos = r; else await cargarUna();
      } catch (e) {
        if (e.status !== 409) throw e;
        await cargarUna();
        return "Otra pestaña lo había cambiado: mira cómo queda y vuelve a elegir.";
      }
      return "";
    });
  }

  function sinHacer(hecho) {
    if ((hecho.fallidas || []).length) return `No se pudo reanudar ${hecho.fallidas.join(", ")}: sigue todo en pausa.`;
    if ((hecho.sinParar || []).length) return `No se pudo parar ${hecho.sinParar.join(", ")}: vuelve a probar.`;
    return "";
  }

  // `cuerpo`: lo que se manda o, si depende de lo que haya cuando le toque, una función de ello. `siSinFreno`: si
  // mientras esperaba su turno se ha pulsado un freno, no se manda (lo desharía).
  function mandar(ruta, metodo, cuerpo, { clave, despues, siSinFreno } = {}) {
    const alTocar = S.frenos;
    encolar(clave || `${ruta} ${Object.keys(cuerpo || {}).join()}`, async () => {
      if (siSinFreno && S.frenos !== alTocar) return "";
      const c = typeof cuerpo === "function" ? cuerpo(S.datos) : cuerpo;
      const frenos = S.frenos;
      const d = await api(ruta, { metodo, limiteMs: LIMITE_MS, ...(c ? { cuerpo: c } : {}) });
      // Con un freno por medio, esta respuesta puede ser de antes: se lee lo que hay
      if (S.frenos === frenos) S.datos = d; else await cargarUna();
      if (despues) despues();
      return sinHacer(d.hecho || {});
    });
  }

  // El freno de emergencia («Pausar todo», «Parar también eso») no espera en la cola
  async function frenar(ruta, cuerpo) {
    S.frenos += 1;
    let mal = "";
    try {
      S.datos = await api(ruta, { metodo: "PUT", limiteMs: LIMITE_MS, cuerpo });
      mal = sinHacer(S.datos.hecho || {});
    } catch (e) { mal = await fallo(e); }
    avisar(/*id*/"todo", mal);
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
      const suyo = lista.some(([c, id]) => (c === "config" && /^(automaticas|bloqueos|relleno|concurrencia|apagado)/.test(String(id))) || c === "directivas" || c === "goals" || c === "tasks" || c === "runs" || c === "uso");
      if (!suyo || !toca() || S.guardando || S.pendiente || !nodo.isConnected) return;
      S.pendiente = setTimeout(() => { S.pendiente = null; cargar(); }, 2000); // un run escribe a cada paso
    };
  }
})();
