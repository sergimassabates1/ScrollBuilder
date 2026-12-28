"use strict";
// Ajustes › «Tareas automáticas»: Claude trabaja solo las tareas listas de los proyectos que se
// enciendan y otra conversación revisa cada entrega. Apagado de serie. Un toque guarda; los topes que se
// escriben, con su botón. Cuelga debajo
// de «Respuestas más cortas» y no sale si la instalación ya tiene su propio lanzador. textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, error: "", guardando: false, cola: Promise.resolve(), pendientes: 0, avisos: new Map(), mas: false, borrador: {}, enviando: {}, frenos: 0, freno: null, sinRuta: false, pendiente: null, abiertas: new Set() };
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

  // Solo en los encendidos: en uno apagado no arranca nada, ni prioritario ni no
  function segmentoPrioritario(p) {
    return h("div", { class: "seg", role: "radiogroup", "aria-label": `Qué tareas empiezan solas en ${p.nombre}` },
      ...[[false, "Todas"], [true, "Solo lo prioritario"]].map(([v, rotulo]) => h("button", {
        type: "button", role: "radio", class: v === p.soloPrioritario ? "on" : "", "aria-checked": String(v === p.soloPrioritario),
        "aria-disabled": String(S.guardando), onclick: () => {
          if (v !== p.soloPrioritario) mandar("/api/automaticas/prioritario", "PUT", { scope: p.id, activo: v }, { clave: `prioritario:${p.id}`, nombre: p.nombre });
        },
      }, rotulo)));
  }

  function fila(p) {
    return h("li", { class: "au-fila" },
      h("span", { class: "au-punto", style: p.color ? `background:${p.color}` : "" }),
      h("span", { class: "au-txt" }, h("b", {}, p.nombre), h("small", {}, listas(p)), p.activo ? segmentoPrioritario(p) : null),
      h("button", {
        type: "button", role: "switch", class: "au-sw" + (p.activo ? " on" : ""), "aria-checked": String(p.activo),
        "aria-label": `Tareas automáticas en ${p.nombre}`, "aria-disabled": String(S.guardando), onclick: () => alternar(p.id),
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))));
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
    // Lo que habrá cuando llegue lo que viaja; y si no, lo guardado ahora (la pantalla puede ser de antes)
    const guardado = (k) => {
      if (k in S.enviando) return S.enviando[k];
      const v = S.datos.concurrencia[k];
      return v === null ? "" : String(v);
    };
    const marcas = {}; // «Sin guardar» junto a cada campo: se ve también con el teclado abierto
    const cambiados = () => Object.keys(S.borrador).filter((k) => S.borrador[k] !== guardado(k));
    const sinGuardar = h("span", { class: "au-suma au-mal", role: "status" });
    const boton = h("button", { type: "button", class: "btn sm au-guardar-topes", onclick: () => guardarTopes() }, "Guardar topes");
    const refrescar = () => {
      const sin = cambiados();
      sinGuardar.textContent = sin.length ? "Sin guardar" : "";
      for (const [k, marca] of Object.entries(marcas)) marca.textContent = sin.includes(k) ? "Sin guardar" : "";
      boton.disabled = !cambiados().length || cambiados().some((k) => S.borrador[k] === null);
    };
    const guardarTopes = () => {
      if (boton.disabled) return;
      const envio = Object.fromEntries(cambiados().map((k) => [k, S.borrador[k]]));
      const cuerpo = Object.fromEntries(Object.entries(envio).map(([k, texto]) => {
        const v = texto.trim() ? Number(texto) : null;
        return [k, k === "techo" && v !== null ? v / 100 : v];
      }));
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
        { clave: `orden:${p.id}:${tipo}:${id}`, nombre: p.nombre });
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
    }, { clave: `pausa:${p.id}`, nombre: p.nombre });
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
    const enGuardar = nodo.contains(document.activeElement) && [".au-guardar", ".au-guardar-topes", ".au-guardar-tope"].find((c) => document.activeElement.matches(c));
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
      d.proyectos.some((p) => p.activo && p.soloPrioritario) ? h("p", { class: "au-nota" }, "«Solo lo prioritario»: empiezan solas las urgentes y las altas, y las que hacen falta para llegar a ellas.") : null,
      reparto(d),
      h("div", { class: "au-opcion" }, h("span", {}, "A la vez"),
        selectorALaVez(d)),
      topes(d),
      h("div", { class: "au-opcion" }, h("span", {}, "Parar al llegar a"),
        segmentoLimite(d),
        h("small", {}, techoPuesto(d) === null ? "de tu límite semanal" : `de tu límite semanal · ahora manda tu tope del ${techoPuesto(d)} %`)),
      d.conClave ? null : h("p", { class: "au-nota" }, d.lecturaApagada ? "La lectura de cuota está apagada («leer_cuota = false»): el dato solo llega cuando Claude trabaja. Sin uno reciente, tus límites no se pueden comprobar y las tareas automáticas no arrancan." : "Para saber cuánta semana queda, con la web a la vista o las tareas automáticas encendidas, si el dato tiene más de 15 minutos se pide a Claude Haiku que conteste «ok», como mucho una vez cada 15 minutos. Sale de tu suscripción."),
      filaRepartir(d),
      filaSubir(d),
      ...filasDeGasto(d),
      h("p", { class: "au-estado", role: "status" }, ...estado(d).map((t) => h("span", {}, t))),
      avisoNodo,
      mandos(d));
    if (enGuardar) nodo.querySelector(enGuardar)?.focus({ preventScroll: true }); // el teclado no pierde el sitio
  }

  function alternar(id) {
    const p = S.datos && S.datos.proyectos.find((x) => x.id === id);
    if (!p) return;
    const activo = !p.activo;
    guardar((d) => ({ proyectos: d.proyectos.filter((x) => (x.id === id ? activo : x.activo)).map((x) => x.id) }), `proyecto:${id}`, p.nombre);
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
      try { mal = await enviar(); } catch (e) { mal = await fallo(e, clave, nombre); }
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
      const frenos = S.frenos;
      try {
        const r = await api("/api/automaticas", { metodo: "PUT", limiteMs: LIMITE_MS, cuerpo: {
          if_version: d.version, proyectos: d.proyectos.filter((p) => p.activo).map((p) => p.id), aLaVez: d.aLaVez, limite: d.limite, repartir: d.repartir,
          ...(typeof cambio === "function" ? cambio(d) : cambio),
        } });
        if (S.frenos === frenos) S.datos = r; else await cargarUna();
        if (despues) despues();
      } catch (e) {
        if (e.status !== 409) throw e;
        await cargarUna();
        return "Otra pestaña lo había cambiado: mira cómo queda y vuelve a elegir.";
      }
      return "";
    }, nombre);
  }

  function sinHacer(hecho) {
    if ((hecho.fallidas || []).length) return `No se pudo reanudar ${hecho.fallidas.join(", ")}: sigue todo en pausa.`;
    if ((hecho.sinParar || []).length) return `No se pudo parar ${hecho.sinParar.join(", ")}: vuelve a probar.`;
    return "";
  }

  // `cuerpo`: lo que se manda o, si depende de lo que haya cuando le toque, una función de ello. `siSinFreno`: deshace
  // un freno: si se pulsa uno mientras espera su turno no se manda, y si se pulsa mientras viaja se reenvía el freno
  // (la red puede entregarlos al revés). `despues` corre haya ido bien o no.
  function mandar(ruta, metodo, cuerpo, { clave, nombre, despues, siSinFreno } = {}) {
    const alTocar = S.frenos;
    encolar(clave || `${ruta} ${Object.keys(cuerpo || {}).join()}`, async () => {
      if (siSinFreno && S.frenos !== alTocar) return "";
      const c = typeof cuerpo === "function" ? cuerpo(S.datos) : cuerpo;
      const frenos = S.frenos;
      let d, bien = false;
      try {
        d = await api(ruta, { metodo, limiteMs: LIMITE_MS, ...(c ? { cuerpo: c } : {}) });
        bien = true;
      } finally {
        if (siSinFreno && S.frenos !== alTocar) await frenar(...S.freno, true);
        if (!bien && despues) despues(false);
      }
      // Con un freno por medio, esta respuesta puede ser de antes: se lee lo que hay
      if (S.frenos === frenos) S.datos = d; else await cargarUna();
      if (despues) despues(true);
      return sinHacer(d.hecho || {});
    }, nombre);
  }

  // El freno de emergencia («Pausar todo», «Parar también eso») no espera en la cola
  // `reenvio`: el mismo freno otra vez; no adelanta a lo que se haya tocado después de él
  async function frenar(ruta, cuerpo, reenvio = false) {
    if (!reenvio) S.frenos += 1;
    S.freno = [ruta, cuerpo];
    let mal = "";
    try {
      S.datos = await api(ruta, { metodo: "PUT", limiteMs: LIMITE_MS, cuerpo });
      mal = sinHacer(S.datos.hecho || {});
    } catch (e) { mal = await fallo(e, /*id*/"todo"); }
    avisar(/*id*/"todo", mal);
    pintar();
  }

  async function cargarUna() {
    try {
      const d = await api("/api/automaticas", { limiteMs: LIMITE_MS });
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
      const suyo = lista.some(([c, id]) => (c === "config" && /^(automaticas|bloqueos|niveles|relleno|concurrencia|apagado)/.test(String(id))) || c === "directivas" || c === "goals" || c === "tasks" || c === "runs" || c === "uso");
      if (!suyo || !toca() || S.guardando || S.pendiente || !nodo.isConnected) return;
      S.pendiente = setTimeout(() => { S.pendiente = null; cargar(); }, 2000); // un run escribe a cada paso
    };
  }
})();
