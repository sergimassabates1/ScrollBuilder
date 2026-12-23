"use strict";
// Voz: «configurar al usar» y Ajustes → Voz.
// La tarjeta sale en el chat la primera vez que se dicta sin proveedor: la onda de lo grabado espera
// encima, y al elegir se transcribe ese mismo audio. Ajustes → Voz es la misma elección para cambiarla.
// Estilo: filas separadas por líneas de 1 px, bordes duros (radio ≤ 3 px), la placa del equipo en mono,
// el pulso solo al elegir. Todo texto con textContent (CSP); la clave nunca vuelve entera: solo «…1234».
(function () {
  const { api, h, poner } = window.SBN;
  const quieto = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const gb = (mb) => (mb / 1024).toLocaleString("es-ES", { maximumFractionDigits: 1 });
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const https = (u) => (/^https:\/\//.test(String(u || "")) ? u : null);

  // La placa del equipo: datos medidos, nunca un adjetivo.
  // Cada dato va en su propio trozo sin partir («large-v3», «RTX 4070»): si no cabe, baja entero a la línea siguiente.
  const trozo = (t) => h("span", { class: "vz-t" }, t);
  function placa(d) {
    const e = d.equipo, g = e.gpu;
    const datos = g ? [g.nombre, `${gb(g.vram_libre_mb)} GB libres`, /*tr*/`${e.hilos} hilos`] : ["Sin GPU NVIDIA", /*tr*/`${e.hilos} hilos`];
    return datos.flatMap((t, i) => (i ? [" · ", trozo(t)] : [trozo(t)]));
  }
  function recomendacion(d) {
    const r = d.recomendacion;
    return [...placa(d), " → ", trozo(r.modelo), r.dispositivo === "cuda" ? " en la GPU" : " en el procesador"];
  }
  async function cargar() { return api("/api/voz/config"); }
  function detalle(op) {
    if (op.tipo === "local") return op.orden ? "se añade con un comando" : op.no_disponible ? op.no_disponible : `${op.modelo} · ${op.dispositivo === "cuda" ? "GPU" : /*tr*/"procesador"}`;
    // «nube · pide clave» primero: en el móvil lo que se corta es el precio, nunca lo que dice qué es.
    return [op.id === "otro" ? "nube · URL, clave y modelo" : /*tr*/"nube · pide clave", op.id === "otro" ? null : op.modelo, op.precio].filter(Boolean).join(" · ");
  }

  // Sin el dictado local: qué es, en una línea, y el comando entero con «Copiar». Sin https no hay portapapeles:
  // entonces queda seleccionado para copiarlo a mano.
  function comoAnadir(op) {
    const orden = h("code", { class: "vz-orden" }, op.orden);
    const copiar = h("button", { type: "button", class: "btn sm vz-copiar", onclick: async () => {
      try { await navigator.clipboard.writeText(op.orden); copiar.textContent = "Copiado"; } catch (_) {
        window.getSelection().selectAllChildren(orden);
        copiar.textContent = "Cópialo a mano";
      }
    } }, "Copiar");
    return h("div", { class: "vz-anadir" }, h("p", { class: "vz-sub" }, h("b", {}, op.nombre), ` · ${op.no_disponible}`), h("div", { class: "vz-linea" }, orden, copiar));
  }

  // El pulso de la firma: una onda fina desde el botón por el suelo de su contenedor.
  function pulsar(boton, suelo) {
    if (quieto()) { suelo.classList.add("marcado"); setTimeout(() => suelo.classList.remove("marcado"), 300); return; }
    const r = boton.getBoundingClientRect(), base = suelo.getBoundingClientRect();
    const onda = h("span", { class: "aj-onda", style: `left:${r.left - base.left + r.width / 2}px;top:${r.bottom - base.top}px` });
    const capa = h("span", { class: "aj-ondas", "aria-hidden": "true" }, onda);
    suelo.append(capa);
    onda.addEventListener("animationend", () => capa.remove());
  }

  // --- los campos de un proveedor (clave, URL base, modelo) ------------------------------------------

  function campos(op, { modelo } = {}) {
    let cambiando = !op.clave_mascara;
    const clave = h("input", { type: "password", class: "vz-in", autocomplete: "off", spellcheck: "false", placeholder: "Pega la clave", "aria-label": `Clave de ${op.nombre}` });
    const url = h("input", { type: "url", class: "vz-in", autocomplete: "off", spellcheck: "false", value: op.url_base || "", placeholder: "https://…/v1", "aria-label": "URL base" });
    const mod = op.tipo === "local"
      ? h("select", { class: "vz-in", "aria-label": "Modelo" }, ...(op.modelos || []).map((m) => h("option", { value: m, selected: m === op.modelo }, m)))
      : h("input", { type: "text", class: "vz-in", autocomplete: "off", spellcheck: "false", value: op.modelo || "", placeholder: /*tr*/"p. ej. whisper-1", "aria-label": "Modelo" });
    const enlace = https(op.enlace_clave) && h("a", { class: "vz-enlace", href: op.enlace_clave, target: "_blank", rel: "noopener noreferrer" }, "Crear una clave ↗");
    const cambiar = h("button", { type: "button", class: "btn sm vz-cambiar", onclick: () => { cambiando = true; pintar(); clave.focus(); } }, "Cambiar");
    const bloqueClave = h("div", { class: "vz-campo" });
    function pintar() {
      poner(bloqueClave,
        h("span", { class: "vz-et" }, op.id === "otro" ? "Clave" : `Clave de ${op.nombre}`),
        cambiando ? clave : h("span", { class: "vz-mono" }, op.clave_mascara),
        cambiando ? null : cambiar,
        cambiando ? enlace : null);
    }
    pintar();
    const nodo = h("div", { class: "vz-campos" },
      op.necesita_clave ? bloqueClave : null,
      op.url_editable ? h("label", { class: "vz-campo" }, h("span", { class: "vz-et" }, "URL base"), url) : null,
      modelo ? h("label", { class: "vz-campo" }, h("span", { class: "vz-et" }, "Modelo"), mod) : null,
      op.necesita_clave ? h("p", { class: "vz-sub" }, "Se guarda en este equipo; aquí solo verás …1234.") : null);
    return {
      nodo, foco: () => (cambiando ? clave : null), cambiando: () => cambiando,
      valores() {
        const v = { proveedor: op.id };
        if (op.necesita_clave && cambiando && clave.value.trim()) v.clave = clave.value.trim();
        if (op.url_editable && url.value.trim()) v.url_base = url.value.trim();
        if (modelo && mod.value.trim() && mod.value.trim() !== op.modelo) v.modelo = mod.value.trim();
        return v;
      },
      // Lo que falta para poder guardar, dicho en llano; null si ya vale.
      falta() {
        if (op.necesita_clave && !op.clave_mascara && !clave.value.trim()) return "Pega la clave.";
        if (op.necesita_clave && cambiando && op.clave_mascara && !clave.value.trim()) return "Pega la clave nueva o deja la que hay.";
        if (op.url_editable && !url.value.trim()) return "Pon la URL base.";
        return null;
      },
    };
  }

  // --- la primera vez: el modelo aún se está bajando --------------------------------------------------

  // Espera a que acabe la descarga, con el audio guardado. `que`: "listo", "fallo" (con su `error`) o "elegir" (no es
  // eso: hay que preguntar).
  async function esperarModelo(alAvanzar, parado) {
    for (;;) {
      let d = null;
      try { d = await cargar(); } catch (e) {
        if (e.status === 401) return { que: "fallo" };
        alAvanzar(null); // sin respuesta no se sabe cuánto va: el último porcentaje ya no vale
      }
      if (parado()) return { que: "fallo" };
      if (d) {
        if (!d.de_serie) return { que: "elegir" };
        if (!d.descarga) return { que: "listo" };
        if (!d.descarga.bajando) return { que: "fallo", error: "No se pudo descargar el modelo de voz. Tu audio sigue guardado." };
        alAvanzar(Math.round(d.descarga.hecho * 100));
      }
      await new Promise((ok) => setTimeout(ok, 2000));
      if (parado()) return { que: "fallo" };
    }
  }

  // --- la tarjeta del chat -----------------------------------------------------------------------------

  // `ctx`: {caja, dur (s), niveles [0..1], transcribir(): Promise<resultado>, error?}. Devuelve el resultado
  // de transcribir al elegir, `null` si dice «Ahora no» y `undefined` si no se pudo ni enseñar la tarjeta.
  async function pedir(ctx) {
    let d = null, error0 = "";
    // Si la configuración no carga, la tarjeta sale igual con «Reintentar»: el audio nunca se descarta por esto.
    try { d = await cargar(); } catch (_) { error0 = "No se pudieron cargar las opciones. Tu audio sigue aquí."; }
    return new Promise((resolver) => {
      let abierta = null, ocupado = false, error = ctx.error || error0, form = null, formDe = null, estado = "";
      const barras = (() => {
        const n = 40, src = ctx.niveles && ctx.niveles.length ? ctx.niveles : [0.2];
        return Array.from({ length: n }, (_, i) => {
          const a = Math.floor((i * src.length) / n), b = Math.max(a + 1, Math.floor(((i + 1) * src.length) / n));
          const v = Math.max(...src.slice(a, b));
          return h("i", { style: `height:${Math.round(3 + v * 21)}px` });
        });
      })();
      const dur = h("span", { class: "vz-dur" }, `${mmss(ctx.dur || 0)} · espera a que elijas`);
      const onda = h("div", { class: "vz-onda", "aria-hidden": "true" }, h("span", { class: "vz-barras" }, ...barras), dur);
      const cabeza = h("div", { class: "vz-cab" },
        h("h2", {}, "¿Cómo transcribo tu voz?"),
        h("p", {}, "Te lo pregunto una vez. Se cambia en ", h("a", { href: "#", class: "vz-enlace", onclick: (ev) => { ev.preventDefault(); cerrar(); irAjustes(); } }, "Ajustes → Voz"), "."));
      const lista = h("div", { class: "vz-lista", role: "group", "aria-label": "Dónde transcribir" });
      const msg = h("p", { class: "vz-msg", role: "alert" });
      const ahoraNo = h("button", { type: "button", class: "vz-no", onclick: () => { if (!ocupado) { cerrar(); resolver(null); } } }, "Ahora no · se borra el audio");
      const tarjeta = h("section", { class: "vz-hoja", "aria-label": "Cómo transcribo tu voz" }, onda, cabeza, lista, msg, h("div", { class: "vz-pie" }, ahoraNo));
      ctx.caja.classList.add("vz-espera"); // la espera la cuenta la onda: el icono del micro no gira
      function cerrar() { tarjeta.remove(); ctx.caja.classList.remove("vz-espera"); }
      // La idea de la vista: al elegir, la onda se aplana en su línea de suelo y el texto emerge desde ahí.
      function aplanar() {
        if (quieto()) return Promise.resolve();
        tarjeta.classList.add("aplana");
        return new Promise((ok) => setTimeout(() => {
          // y la hoja se pliega hacia el cuadro del mensaje en vez de desaparecer de golpe
          tarjeta.style.height = `${tarjeta.offsetHeight}px`;
          void tarjeta.offsetHeight;
          tarjeta.classList.add("cierra");
          tarjeta.style.height = "0px"; tarjeta.style.marginBottom = "0px";
          setTimeout(ok, 240);
        }, 240));
      }

      async function elegir(op, boton) {
        if (ocupado) return;
        if (form) { const f = form.falta(); if (f) { error = f; pintar(); return; } }
        const valores = form ? form.valores() : { proveedor: op.id };
        ocupado = true; error = "";
        estado = op.tipo === "local" ? "Preparando el modelo en este equipo. Si es la primera vez, se descarga y puede tardar unos minutos; tu audio sigue aquí." : `Transcribiendo con ${op.nombre}…`;
        tarjeta.classList.add("trabaja"); pintar();
        try {
          await api("/api/voz/config", { metodo: "PUT", cuerpo: valores });
        } catch (e) {
          fin(e.status === 0 ? "Sin conexión con el PC. Tu audio sigue aquí." : `${e.message || "No se pudo guardar."} Tu audio sigue aquí.`); return;
        }
        pulsar(boton || tarjeta, tarjeta);
        let r;
        try { r = await ctx.transcribir(); } catch (e) {
          fin(e.status === 0 ? "Sin conexión con el PC. Tu audio sigue aquí." : `${e.message || "No se pudo transcribir."} Tu audio sigue aquí.`);
          try { d = await cargar(); } catch (_) { /* se queda con lo que había */ }
          pintar(); return;
        }
        await aplanar();
        cerrar();
        nota(ctx.caja, op.nombre);
        resolver(r);
        if (!quieto()) {
          ctx.caja.classList.add("vz-emerge");
          setTimeout(() => ctx.caja.classList.remove("vz-emerge"), 320);
        }
      }
      function fin(texto) { ocupado = false; error = texto; estado = ""; tarjeta.classList.remove("trabaja"); pintar(); }

      function fila(op) {
        if (op.orden) return comoAnadir(op);
        const abre = op.tipo !== "local" && op.disponible;
        const rec = op.recomendado ? h("span", { class: "vz-rec" }, "Recomendada") : null;
        const cuerpo = [
          h("span", { class: "vz-n" }, h("b", {}, op.nombre), rec),
          op.tipo === "local" && op.disponible ? h("span", { class: "vz-d" }, op.descripcion) : null,
          h("span", { class: "vz-m" + (op.tipo === "local" && !op.disponible ? " vz-largo" : "") }, ...(op.tipo === "local" && op.disponible ? recomendacionLocal(d, op) : [detalle(op)])),
          op.tipo === "local" && op.aviso ? h("span", { class: "vz-aviso" }, op.aviso) : null,
        ];
        return h("button", { type: "button", class: `vz-fila${op.recomendado ? " vz-primera" : ""}`, disabled: !op.disponible || ocupado,
          "aria-expanded": abre ? "false" : null,
          onclick: (ev) => { if (abre) { abierta = op.id; error = ""; pintar(); } else elegir(op, ev.currentTarget); } }, ...cuerpo);
      }

      function pintar() {
        if (!d) {
          poner(lista, h("button", { type: "button", class: "vz-fila", onclick: async () => {
            try { d = await cargar(); error = ""; } catch (_) { error = "Sigue sin cargar. Tu audio sigue aquí."; }
            pintar();
          } }, h("span", { class: "vz-n" }, h("b", {}, "Reintentar"))));
          msg.textContent = error;
          return;
        }
        const op = abierta && d.opciones.find((o) => o.id === abierta);
        if (op) {
          if (!form || formDe !== op.id) { form = campos(op, { modelo: op.id === "otro" }); formDe = op.id; }
          const usar = form.cambiando() ? "Guardar y transcribir" : `Usar ${op.clave_mascara} y transcribir`;
          const guardar = h("button", { type: "button", class: "btn pri vz-ok", disabled: ocupado, onclick: (ev) => elegir(op, ev.currentTarget) }, usar);
          poner(lista,
            h("button", { type: "button", class: "vz-atras", disabled: ocupado, onclick: () => { abierta = null; form = null; error = ""; pintar(); } }, /*tr*/"← Otras opciones"),
            h("div", { class: "vz-abierta" },
              h("p", { class: "vz-sub" }, h("b", {}, op.nombre), ` · el audio irá a ${op.id === "otro" ? /*tr*/"ese servicio" : op.nombre}`),
              form.nodo, h("div", { class: "vz-acts" }, guardar)));
          if (!ocupado) { const f = form.foco(); if (f) setTimeout(() => f.focus(), 0); }
        } else {
          form = null; formDe = null;
          poner(lista, ...d.opciones.map(fila));
        }
        msg.textContent = error || estado;
        msg.classList.toggle("vz-cargando", !!estado && !error);
        ahoraNo.disabled = ocupado;
      }
      pintar();
      const form_ = ctx.caja.closest("form") || ctx.caja;
      form_.before(tarjeta);
      tarjeta.classList.add("entra");
      if (typeof tarjeta.scrollIntoView === "function") tarjeta.scrollIntoView({ block: "nearest" });
    });
  }
  function recomendacionLocal(d, op) {
    return op.recomendado ? recomendacion(d) : [...placa(d), ` · ${detalle(op)}`];
  }

  // La línea tenue de después: una vez, y se va sola.
  function nota(caja, nombre) {
    const n = h("p", { class: "vz-nota", role: "status" }, `Voz: ${nombre} · `,
      h("a", { href: "#", class: "vz-enlace", onclick: (ev) => { ev.preventDefault(); n.remove(); irAjustes(); } }, "cambiar"));
    (caja.closest("form") || caja).before(n);
    setTimeout(() => n.remove(), 12000);
  }
  function irAjustes() {
    if (window.SBAJ) window.SBAJ.ir("voz");
    if (window.SBT) window.SBT.setView("ajustes");
  }

  // --- Ajustes → Voz ------------------------------------------------------------------------------------

  const S = { datos: null, f: null, error: "", abierta: null, quitando: null, probando: false, resultado: null, cuando: 0, ocupado: false, aviso: "" };
  const nodo = h("div", { class: "aj vz-aj" });
  const cabeza = h("header", { class: "vz-cab-aj" });
  const resultado = h("p", { class: "vz-res", role: "status", "aria-live": "polite" });
  const equipo = h("p", { class: "vz-placa" });
  const lista = h("div", { class: "vz-ajlista", role: "list" });
  const idioma = h("div", { class: "vz-idioma" });
  const vocabulario = h("section", { class: "vz-voc", "aria-label": "Palabras que te salen mal" });
  const suelo = h("div", { class: "vz-suelo" });
  nodo.append(cabeza, resultado, idioma, vocabulario, equipo, lista, suelo);

  const IDIOMAS = { auto: "Detectar en cada dictado", es: "Español", ca: "Català", en: "English" };
  function pintarIdioma() {
    const d = S.datos;
    if (!d || !d.idiomas || S.abierta) { poner(idioma); return; }
    const sel = h("select", { class: "vz-in", disabled: S.ocupado, onchange: (ev) => guardarDictado({ idioma: ev.currentTarget.value }, "Idioma guardado: vale desde el siguiente dictado.") },
      ...d.idiomas.map((i) => h("option", { value: i, selected: i === d.idioma }, d.sencillo && i === "auto" ? "Automático" : IDIOMAS[i] || i)));
    if (d.sencillo) {
      const nube = activo();
      poner(idioma, h("label", { class: "vz-campo" }, h("span", { class: "vz-et" }, "Idioma"), sel),
        nube && nube.tipo !== "local" ? h("div", { class: "vz-campo" }, h("p", { class: "vz-sub" }, `Ahora tu voz se envía a ${nube.nombre}.`),
          h("button", { type: "button", class: "btn sm vz-aqui", disabled: S.ocupado, onclick: () => guardarDictado({ proveedor: "local" }, "Listo: tu voz ya no sale de este equipo.") }, "Transcribir en este equipo"))
          : h("p", { class: "vz-sub" }, "Al dictar puedes mezclar español e inglés, elijas lo que elijas. En las reuniones se usa el que pongas aquí."));
      return;
    }
    const repaso = d.repaso_posible && h("select", { class: "vz-in", disabled: S.ocupado, onchange: (ev) => guardarDictado({ repaso: ev.currentTarget.value === "si" }, "Guardado: vale desde el siguiente dictado.") },
      h("option", { value: "no", selected: !d.repaso }, "No: el texto queda como se ve"),
      h("option", { value: /*id*/"si", selected: d.repaso }, "Sí: menos errores, tarda más"));
    poner(idioma, h("label", { class: "vz-campo" }, h("span", { class: "vz-et" }, "Idioma en el que dictas"), sel),
      h("p", { class: "vz-sub" }, d.idioma === "auto" ? "Si siempre dictas en el mismo, elígelo: así no se cambia de idioma a media frase." : "Los nombres en otro idioma se pueden seguir diciendo en medio."),
      repaso ? h("label", { class: "vz-campo" }, h("span", { class: "vz-et" }, "Repasar al parar"), repaso) : null,
      repaso && d.repaso ? h("p", { class: "vz-sub" }, "Al parar verás «Afinando el texto…» hasta 10 s. Si el equipo va cargado y no llega, se queda lo que ya veías.") : null);
  }
  // Tu vocabulario: nombres que el dictado tiene que escribir bien y, si se empeña en otra cosa, cómo le salen.
  const V = { termino: "", alias: "", abierto: false }; // lo que se está escribiendo: no se pierde si la vista se repinta
  function pintarVocabulario() {
    const d = S.datos;
    if (!d || !d.vocabulario || S.abierta) { poner(vocabulario); return; }
    const lleno = d.vocabulario.length >= d.vocabulario_max;
    const campo = (clave, rotulo, ejemplo) => h("label", { class: "vz-campo" }, h("span", { class: "vz-et" }, rotulo),
      h("input", { type: "text", class: "vz-in", name: clave, value: V[clave], placeholder: ejemplo, autocomplete: "off", spellcheck: "false", disabled: S.ocupado || lleno,
        oninput: (ev) => { V[clave] = ev.currentTarget.value; } }));
    const filas = d.vocabulario.map((x, i) => h("li", { class: "vz-voc-fila" },
      h("span", { class: "vz-voc-t" }, h("b", {}, x.termino), x.alias.length ? h("span", { class: "vz-sub" }, `en vez de ${x.alias.map((a) => `«${a}»`).join(", ")}`) : null),
      h("button", { type: "button", class: "btn sm vz-voc-quitar", disabled: S.ocupado, "aria-label": `Quitar ${x.termino}`,
        onclick: () => guardarDictado({ vocabulario: d.vocabulario.filter((_, j) => j !== i) }, `«${x.termino}» quitado.`) }, "Quitar")));
    const dentro = [h("p", { class: "vz-sub" }, "Los nombres de tus proyectos y los que salen en cada conversación ya se tienen en cuenta. Añade aquí solo los que sigan saliendo mal."),
      filas.length ? h("ul", { class: "vz-voc-lista" }, ...filas) : null,
      lleno ? h("p", { class: "vz-sub" }, `Están los ${d.vocabulario_max} que caben: quita alguno para añadir otro.`)
        : h("form", { class: "vz-voc-form", onsubmit: anadirTermino },
          campo("termino", "Cómo se escribe bien", /*tr*/"p. ej. Kubernetes"), campo("alias", "Me sale como (opcional)", /*tr*/"p. ej. kubernetis, cubernetes"),
          h("button", { type: "submit", class: "btn vz-voc-ok", disabled: S.ocupado }, "Añadir"))];
    poner(vocabulario, h("details", { class: "vz-voc-det", open: V.abierto, ontoggle: (ev) => { V.abierto = ev.currentTarget.open; } },
      h("summary", {}, "Palabras que te salen mal", filas.length ? h("span", { class: "vz-voc-n" }, ` · ${filas.length}`) : null), ...dentro));
  }
  async function anadirTermino(ev) {
    ev.preventDefault();
    const termino = V.termino.trim(), alias = V.alias.split(",").map((a) => a.trim()).filter(Boolean);
    if (!termino) { S.resultado = { ok: false, texto: "Escribe el nombre o el término." }; pintarAjustes(); return; }
    // Si el término ya está, se le suman las formas nuevas.
    const previo = S.datos.vocabulario.find((x) => x.termino.toLowerCase() === termino.toLowerCase());
    const nuevos = previo ? alias.filter((a) => !previo.alias.some((b) => b.toLowerCase() === a.toLowerCase())) : alias;
    const lista = previo ? S.datos.vocabulario.map((x) => (x === previo ? { termino, alias: [...x.alias, ...nuevos] } : x)) : [...S.datos.vocabulario, { termino, alias }];
    if (await guardarDictado({ vocabulario: lista }, `«${termino}» guardado: vale desde el siguiente dictado.`)) {
      V.termino = ""; V.alias = "";
      pintarVocabulario();
      const primero = vocabulario.querySelector("input");
      if (primero) primero.focus({ preventScroll: true });
    }
  }
  async function guardarDictado(cuerpo, dicho) {
    S.ocupado = true; S.resultado = null;
    try {
      S.datos = await api("/api/voz/config", { metodo: "PUT", cuerpo });
      S.resultado = { ok: true, texto: dicho };
    } catch (e) { S.resultado = { ok: false, texto: e.status === 0 ? "Sin conexión con el PC: no se guardó." : (e.message || "No se pudo guardar.") }; }
    finally { S.ocupado = false; pintarAjustes(); }
    return S.resultado.ok;
  }
  function activo() { return S.datos && S.datos.opciones.find((o) => o.activo); }

  function pintarAjustes() {
    const d = S.datos;
    pintarIdioma();
    pintarVocabulario();
    if (!d) { poner(cabeza, h("h2", {}, "Voz")); poner(lista, S.error ? h("p", { class: "aj-error" }, S.error) : h("div", { class: "loading local" }, "Cargando…")); poner(equipo); return; }
    if (d.sencillo) { pintarSencillo(d); return; }
    const a = activo();
    const botonProbar = h("button", { type: "button", class: "btn sm vz-probar", disabled: !a || S.probando || S.ocupado, onclick: probar }, S.probando ? "Probando…" : "Probar");
    poner(cabeza, h("div", { class: "vz-cab-t" }, h("h2", {}, "Voz"),
      h("p", { class: "vz-estado" }, a ? [`Ahora: ${a.nombre} · ${a.modelo || "—"} · `, h("b", {}, d.en_vivo ? "listo, con texto en vivo" : "listo, el texto sale al parar")]
        : "Aún no has elegido. Elige aquí o te lo pregunto la primera vez que dictes.")), botonProbar);
    poner(resultado, S.resultado ? h("span", { class: S.resultado.ok ? "ok" : "mal" }, S.resultado.texto) : null);
    // La placa del equipo sirve para elegir: con una fila abierta ya se eligió y no gasta altura (móvil 375×667).
    if (S.abierta) poner(equipo);
    else poner(equipo, h("span", { class: "vz-et" }, "Tu equipo"), h("span", { class: "vz-mono" }, ...recomendacion(d)),
      d.recomendacion.aviso ? h("span", { class: "vz-sub" }, d.recomendacion.aviso) : null);
    const abierta = S.abierta && d.opciones.find((o) => o.id === S.abierta);
    // Con una fila abierta, las demás se pliegan: «Usar este» se ve sin mover la pantalla (móvil 375×667).
    if (abierta) {
      poner(lista, h("button", { type: "button", class: "vz-atras", disabled: S.ocupado, onclick: () => { S.abierta = null; S.quitando = null; S.f = null; pintarAjustes(); } }, /*tr*/"← Otras opciones"), filaAjustes(abierta));
    } else poner(lista, ...d.opciones.map(filaAjustes));
  }

  // Con el modelo de serie no hay nada que elegir: solo una frase, y la descarga si aún no ha acabado.
  function pintarSencillo(d) {
    const b = d.descarga, a = activo(), aqui = !a || a.tipo === "local";
    const frase = !aqui ? "Tu voz se transcribe en la nube."
      : b && b.bajando ? `Descargando el modelo de voz: ${Math.round(b.hecho * 100)} %. Solo esta vez.`
        : b && b.error ? "No se pudo descargar el modelo de voz. Se reintenta al dictar."
          : b ? "Funciona sola en este equipo. La primera vez que dictes se descarga el modelo (490 MB)."
            : "Funciona sola en este equipo: gratis y sin enviar tu voz a nadie.";
    poner(cabeza, h("div", { class: "vz-cab-t" }, h("h2", {}, "Voz"), h("p", { class: "vz-estado" }, frase)));
    poner(resultado, S.resultado ? h("span", { class: S.resultado.ok ? "ok" : "mal" }, S.resultado.texto) : null);
    poner(equipo); poner(lista);
    clearTimeout(S.reloj);
    if (b && b.bajando && nodo.isConnected) S.reloj = setTimeout(() => { if (nodo.isConnected && !S.ocupado) cargarAjustes(); }, 3000);
  }

  function filaAjustes(op) {
    const abierta = S.abierta === op.id;
    const estado = op.activo ? "En uso" : !op.disponible ? "No disponible" : op.tipo === "local" ? "Gratis · en este equipo"
      : op.clave_mascara ? `clave ${op.clave_mascara}` : "sin clave";
    const cab = h("button", { type: "button", class: "vz-ajfila", "aria-expanded": String(abierta), disabled: !op.disponible && !op.no_disponible,
      onclick: () => { S.abierta = abierta ? null : op.id; S.quitando = null; S.f = null; pintarAjustes(); } },
      h("span", { class: "vz-punto" + (op.activo ? " on" : ""), "aria-hidden": "true" }),
      h("span", { class: "vz-n" }, h("b", {}, op.nombre), op.recomendado ? h("span", { class: "vz-rec" }, "Recomendada") : null),
      h("span", { class: "vz-m" }, detalle(op)),
      h("span", { class: "vz-est" }, estado),
      h("span", { class: "vz-abrir", "aria-hidden": "true" }, abierta ? "Cerrar" : (op.necesita_clave ? (op.clave_mascara ? "Cambiar" : "Configurar") : (op.activo ? "Ver" : "Elegir"))));
    const li = h("div", { class: "vz-ajitem" + (abierta ? " abierta entra" : ""), role: "listitem" }, cab);
    if (!abierta) return li;
    if (!op.disponible) { li.append(h("div", { class: "vz-ajcuerpo" }, op.orden ? comoAnadir(op) : h("p", { class: "vz-sub" }, op.no_disponible || ""))); return li; }
    if (!S.f || S.f.id !== op.id) S.f = { id: op.id, f: campos(op, { modelo: true }) };
    const f = S.f.f;
    const usar = h("button", { type: "button", class: "btn pri vz-ok", disabled: S.ocupado, onclick: (ev) => usarEste(op, f, ev.currentTarget) }, op.activo ? "Guardar cambios" : "Usar este");
    let quitar = null;
    if (op.necesita_clave && op.clave_mascara) {
      quitar = S.quitando === op.id
        ? h("span", { class: "vz-conf" },
          h("span", { class: "vz-sub" }, op.activo ? "La voz quedará sin configurar y el chat te lo volverá a preguntar." : "Se borra la clave de este equipo."),
          h("button", { type: "button", class: "btn sm vz-quitar", onclick: () => quitarClave(op) }, "Sí, quitar"),
          h("button", { type: "button", class: "btn sm", onclick: () => { S.quitando = null; pintarAjustes(); } }, "No"))
        : h("button", { type: "button", class: "btn sm", onclick: () => { S.quitando = op.id; pintarAjustes(); } }, "Quitar clave");
    }
    li.append(h("div", { class: "vz-ajcuerpo" }, f.nodo, op.tipo === "local" && op.aviso ? h("p", { class: "vz-sub" }, op.aviso) : null,
      h("div", { class: "vz-acts" }, quitar, usar)));
    return li;
  }

  async function usarEste(op, f, boton) {
    const falta = f.falta();
    if (falta) { S.resultado = { ok: false, texto: falta }; pintarAjustes(); return; }
    S.ocupado = true; S.resultado = null;
    try {
      S.datos = await api("/api/voz/config", { metodo: "PUT", cuerpo: f.valores() });
      S.abierta = null; S.f = null;
      S.resultado = { ok: true, texto: `Listo: ${op.nombre} se usa desde el siguiente dictado.` };
      pintarAjustes();
      pulsar(boton.isConnected ? boton : suelo, suelo);
    } catch (e) {
      S.resultado = { ok: false, texto: e.status === 0 ? "Sin conexión con el PC: no se guardó." : (e.message || "No se pudo guardar.") };
      pintarAjustes();
    } finally { S.ocupado = false; }
  }
  async function quitarClave(op) {
    S.ocupado = true; S.quitando = null;
    try { S.datos = await api(`/api/voz/config/clave/${encodeURIComponent(op.id)}`, { metodo: "DELETE" }); S.resultado = { ok: true, texto: `Clave de ${op.nombre} quitada.` }; }
    catch (e) { S.resultado = { ok: false, texto: e.message || "No se pudo quitar." }; }
    finally { S.ocupado = false; pintarAjustes(); }
  }
  async function probar() {
    S.probando = true; S.resultado = null; pintarAjustes();
    const t0 = Date.now();
    try {
      const r = await api("/api/voz/probar", { metodo: "POST" });
      const a = activo();
      S.resultado = { ok: !!r.ok, texto: r.ok ? `Funciona: ${a ? a.nombre : "el proveedor"} responde${r.modelo ? ` con ${r.modelo}` : ""} · ${((Date.now() - t0) / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} s` : r.mensaje };
    } catch (e) { S.resultado = { ok: false, texto: e.status === 0 ? "Sin conexión con el PC." : (e.message || "No se pudo probar.") }; }
    S.probando = false; pintarAjustes();
  }
  async function cargarAjustes() {
    try { S.datos = await cargar(); S.error = ""; S.cuando = Date.now(); }
    catch (e) { if (!S.datos) S.error = e.status === 0 ? "Sin conexión con el PC: no se pudo cargar la voz." : "No se pudo cargar la voz."; }
    pintarAjustes();
  }

  window.SBVOZ = {
    pedir,
    esperarModelo,
    nodo,
    montar() { pintarAjustes(); if (!S.datos || Date.now() - S.cuando > 30000) cargarAjustes(); },
  };
})();
