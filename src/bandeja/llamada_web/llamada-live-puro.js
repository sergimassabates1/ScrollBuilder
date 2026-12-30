"use strict";
// La lógica sin DOM de la llamada con Gemini Live: el PCM que se manda y se reproduce, la
// lectura de los mensajes del WebSocket y la respuesta a las herramientas. llamada-live.js la usa
// desde `window.SBLLLIVE_PURO`; tests/js/llamada-live.test.js la carga con `require`.
(function (root) {
  /** De base64 a bytes, sin DOM (`atob` existe en el navegador y en node). */
  function bytesDeB64(b64) {
    const bin = atob(String(b64 || ""));
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  /** De bytes a base64 por trozos: `String.fromCharCode(...bytes)` revienta con audios largos. */
  function b64DeBytes(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return btoa(bin);
  }

  /** PCM 16 bits little-endian (lo que espera Gemini Live en `realtimeInput.audio.data`). */
  function pcm16LE(f32) {
    const out = new Uint8Array((f32 ? f32.length : 0) * 2);
    for (let i = 0, j = 0; i < (f32 ? f32.length : 0); i++, j += 2) {
      let v = f32[i];
      if (!Number.isFinite(v)) v = 0;
      v = Math.max(-1, Math.min(1, v));
      const s = v < 0 ? Math.round(v * 0x8000) : Math.round(v * 0x7fff);
      out[j] = s & 0xff;
      out[j + 1] = (s >> 8) & 0xff;
    }
    return out;
  }

  /** PCM 16 bits little-endian a Float32 (-1..1) para un AudioBuffer a 24 kHz. */
  function pcmAFloat32(b64) {
    const bytes = bytesDeB64(b64);
    const n = Math.floor(bytes.length / 2);
    const out = new Float32Array(n);
    for (let i = 0, j = 0; i < n; i++, j += 2) {
      let s = bytes[j] | (bytes[j + 1] << 8);
      if (s >= 0x8000) s -= 0x10000;
      out[i] = s / 0x8000;
    }
    return out;
  }

  /** Un mensaje del WebSocket: texto JSON, ArrayBuffer o vista de bytes. Null si no es JSON. */
  function mensajeDe(datos) {
    let txt = null;
    try {
      if (typeof datos === "string") txt = datos;
      else if (typeof ArrayBuffer !== "undefined" && datos instanceof ArrayBuffer) txt = new TextDecoder().decode(new Uint8Array(datos));
      else if (typeof ArrayBuffer !== "undefined" && ArrayBuffer.isView(datos)) txt = new TextDecoder().decode(datos);
    } catch (_) { return null; }
    if (!txt) return null;
    try {
      const m = JSON.parse(txt);
      return m && typeof m === "object" ? m : null;
    } catch (_) { return null; }
  }

  // Quién usa la bandeja: cómo se le nombra en la transcripción y el `tipo` de sus eventos guardados. Lo dice el
  // núcleo al emitir el token (`usuario`); sin él, un nombre neutro.
  const QUIEN = { nombre: "El usuario", tipo: "usuario" };
  function quienEs(nombre, tipo) {
    if (nombre) QUIEN.nombre = String(nombre);
    if (tipo) QUIEN.tipo = String(tipo);
  }
  const usuario = () => ({ ...QUIEN });

  /** Lo digan como `inputTranscription` (la persona) u `outputTranscription` (la Bandeja). */
  function transcripcionesDe(m) {
    const sc = m && m.serverContent;
    if (!sc) return [];
    const out = [];
    if (sc.inputTranscription && typeof sc.inputTranscription.text === "string" && sc.inputTranscription.text) out.push({ quien: QUIEN.nombre, texto: sc.inputTranscription.text });
    if (sc.outputTranscription && typeof sc.outputTranscription.text === "string" && sc.outputTranscription.text) out.push({ quien: /*id*/"Bandeja", texto: sc.outputTranscription.text });
    return out;
  }

  /** El audio que devuelve el modelo: `serverContent.modelTurn.parts[].inlineData.data` (base64). */
  function audioDe(m) {
    const partes = m && m.serverContent && m.serverContent.modelTurn && m.serverContent.modelTurn.parts;
    if (!Array.isArray(partes)) return [];
    return partes.map((p) => (p && p.inlineData && typeof p.inlineData.data === "string" ? p.inlineData.data : null)).filter(Boolean);
  }

  /** La respuesta a una `functionCall`: SIEMPRE se contesta, aunque falle la herramienta. */
  function toolResponse(id, nombre, resultado) {
    return {
      toolResponse: {
        functionResponses: [
          { id: String(id || ""), name: String(nombre || ""), response: { result: String(resultado == null ? "" : resultado), scheduling: "WHEN_IDLE" } },
        ],
      },
    };
  }

  /** El título de la conversación que devuelve `POST /api/sesiones`. */
  function tituloDeSesion(r) {
    const s = r && r.session;
    const d = s && s.data;
    const t = d && (d.titulo || d.title);
    return typeof t === "string" && t.trim() ? t.trim() : "";
  }

  /** Un texto sin códigos de tarea (« · …», «»): la persona no los entiende y la voz no los dice.
   *  Misma regla que `plantillas.sin_codigos` del servidor, solo con guion (los códigos con espacio los quita el servidor). */
  const COD = "\\b(?!(?:UTF|GPT|ISO|SHA|USB|MP|HTTP|IPV|COVID|TLS|SSL|TCP|UDP|AES|RSA|MD|WPA|IEEE|RFC|ECMA|PDF|IVA)-)[A-Z]{2,5}-\\d{1,5}\\b";
  function sinCodigos(texto) {
    let t = String(texto == null ? "" : texto);
    t = t.replace(new RegExp(`^\\s*${COD}\\s*[·:|\\-\\u2013\\u2014]*\\s*`), "");
    t = t.replace(new RegExp(`\\s*[(\\[]\\s*${COD}(?:\\s*(?:,|y|/)\\s*${COD})*\\s*[)\\]]`, "g"), "");
    t = t.replace(new RegExp(COD, "g"), /*tr*/"otra tarea").replace(/\s+/g, " ").trim();
    return !t || t === /*tr*/"otra tarea" ? /*tr*/"una tarea" : t;
  }

  // --- gasto: tokens que informa Gemini Live en cada mensaje --------------------------

  const USO_CAMPOS = ["entrada_audio", "entrada_texto", "salida_audio", "salida_texto"];
  const token = (n) => {
    const v = Number(n);
    return Number.isFinite(v) && v > 0 ? Math.round(v) : 0;
  };

  /**
   * El uso de un `usageMetadata` de Gemini Live, en tokens y por modalidad. Los desgloses
   * `promptTokensDetails` / `responseTokensDetails` manda cada modalidad (`AUDIO`, `TEXT`…); lo que
   * no sea AUDIO se cuenta como texto. Sin desgloses, todo cuenta como audio (la voz de la llamada).
   */
  function usoDeMetadata(uso) {
    const m = uso && typeof uso === "object" ? uso : {};
    const out = { entrada_audio: 0, entrada_texto: 0, salida_audio: 0, salida_texto: 0 };
    const detalles = (lista, prefijo) => {
      let hay = false;
      for (const d of Array.isArray(lista) ? lista : []) {
        if (!d || typeof d !== "object") continue;
        hay = true;
        const n = token(d.tokenCount);
        if (String(d.modality || "").toUpperCase() === "AUDIO") out[`${prefijo}_audio`] += n;
        else out[`${prefijo}_texto`] += n;
      }
      return hay;
    };
    if (!detalles(m.promptTokensDetails, "entrada")) out.entrada_audio = token(m.promptTokenCount);
    if (!detalles(m.responseTokensDetails, "salida")) out.salida_audio = token(m.responseTokenCount);
    return out;
  }

  /** Suma dos usos (tokens por modalidad). */
  function sumaUso(a, b) {
    const out = {};
    for (const c of USO_CAMPOS) out[c] = token(a && a[c]) + token(b && b[c]);
    return out;
  }

  const totalUso = (u) => USO_CAMPOS.reduce((s, c) => s + token(u && u[c]), 0);

  /**
   * Acumula el uso de una llamada. `acumulado` es lo ya sumado en conexiones cerradas; `ultimo`,
   * la última lectura de la conexión actual; `actual`, la nueva. Los valores son acumulados de la
   * conexión, no incrementos: si no baja, se queda con `actual`; si baja, empezó otra conexión y se
   * suma la anterior (así una reconexión no pierde ni duplica tokens).
   */
  /** El mayor de cada campo: varios avisos de uso de una misma respuesta cuentan una vez. */
  function maxUso(a, b) {
    const x = a && typeof a === "object" ? a : {};
    const y = b && typeof b === "object" ? b : {};
    const out = {};
    for (const c of USO_CAMPOS) out[c] = Math.max(token(x[c]), token(y[c]));
    return out;
  }

  function acumularUso(acumulado, ultimo, actual) {
    const cerradas = acumulado && typeof acumulado === "object" ? acumulado : {};
    const prev = ultimo && typeof ultimo === "object" ? ultimo : null;
    const ahora = actual && typeof actual === "object" ? actual : {};
    if (prev && totalUso(ahora) < totalUso(prev)) {
      const cerrado = sumaUso(cerradas, prev);
      return { total: sumaUso(cerrado, ahora), acumulado: cerrado, ultimo: ahora };
    }
    return { total: sumaUso(cerradas, ahora), acumulado: cerradas, ultimo: ahora };
  }

  // --- depuración: transcripciones, latencias y exportación para el juez -------------

  const tipoDe = (quien) => (quien === QUIEN.nombre ? QUIEN.tipo : "ia");

  /**
   * Agrupa los trozos de transcripción en una frase por turno, como `anadirTranscripcion`, pero
   * devuelve el evento que hay que guardar (con los trozos crudos) cuando cambia el hablante o pasa
   * el hueco. `prev` es `{quien, texto, trozos, t, tUltimo}` o null.
   */
  function agruparTranscripcion(prev, quien, texto, t, huecoMs) {
    const txt = String(texto || "").trim();
    if (!txt) return { evento: null, actual: prev || null };
    const hueco = Number.isFinite(huecoMs) ? huecoMs : 3000;
    const ahora = Number.isFinite(t) ? t : 0;
    if (prev && prev.quien === quien && ahora - prev.tUltimo <= hueco) {
      return {
        evento: null,
        actual: { ...prev, texto: `${prev.texto} ${txt}`.trim(), trozos: [...prev.trozos, txt], tUltimo: ahora },
      };
    }
    const evento = prev ? { tipo: tipoDe(prev.quien), t: prev.t, texto: prev.texto, trozos: prev.trozos.slice() } : null;
    return { evento, actual: { quien, texto: txt, trozos: [txt], t: ahora, tUltimo: ahora } };
  }

  /** Cierra el turno abierto (al acabar la respuesta o al cambiar de hablante). */
  function cerrarTranscripcion(prev) {
    return prev ? { tipo: tipoDe(prev.quien), t: prev.t, texto: prev.texto, trozos: prev.trozos.slice() } : null;
  }

  /** Latencia de cada turno: de `turno_fin` (fin de habla de la persona) a `primer_audio` de la IA. */
  function latencias(eventos) {
    const turnos = [];
    let pendiente = null;
    for (const ev of Array.isArray(eventos) ? eventos : []) {
      if (!ev || typeof ev !== "object") continue;
      if (ev.tipo === "turno_fin") pendiente = Number(ev.t) || 0;
      else if (ev.tipo === "primer_audio" && pendiente !== null) {
        const audio = Number(ev.t) || 0;
        turnos.push({ turno_fin: pendiente, primer_audio: audio, ms: Math.max(0, audio - pendiente) });
        pendiente = null;
      }
    }
    const valores = turnos.map((x) => x.ms).sort((a, b) => a - b);
    let mediana = 0;
    if (valores.length) {
      const medio = Math.floor(valores.length / 2);
      mediana = valores.length % 2 ? valores[medio] : Math.round((valores[medio - 1] + valores[medio]) / 2);
    }
    return { turnos, mediana };
  }

  const mmss = (ms) => {
    const s = Math.max(0, Math.round((Number(ms) || 0) / 1000));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  };

  /** Markdown pensado para pegarlo a un modelo juez: prompt, línea de tiempo, latencias y votos. */
  function markdownJuez(d) {
    const suyo = (d && d.usuario) || QUIEN; // una llamada guardada trae quién hablaba
    const x = d || {};
    const eventos = Array.isArray(x.eventos) ? x.eventos : [];
    const setup = x.setup || {};
    const out = [];
    out.push(/*tr*/`# Llamada ${x.id || ""}`.trim());
    out.push("");
    out.push(/*tr*/`- Fecha: ${x.inicio || ""}`);
    out.push(`- Duración: ${x.segundos == null ? "" : `${x.segundos} s`}`);
    out.push(/*tr*/`- Motor: ${x.motor || ""}`);
    const costeEur = Number(x.coste_eur);
    if (Number.isFinite(costeEur) && costeEur > 0) {
      const costeUsd = Number(x.coste_usd);
      out.push(/*tr*/`- Coste estimado: ${costeEur.toFixed(4)} €${Number.isFinite(costeUsd) ? ` (${costeUsd.toFixed(4)} $)` : ""}`);
    }
    if (setup.hash) out.push(/*tr*/`- Prompt: ${setup.hash} (${setup.version || ""})`);
    if (setup.instrucciones) {
      out.push("", /*tr*/"## Instrucciones", "", String(setup.instrucciones));
    }
    if (setup.herramientas) {
      out.push("", /*tr*/"## Herramientas", "", "```json", JSON.stringify(setup.herramientas, null, 2), "```");
    }
    out.push("", /*tr*/"## Línea de tiempo", "");
    const valoraciones = x.valoraciones || {};
    if (eventos.length) {
      eventos.forEach((ev, i) => {
        const t = mmss(ev.t);
        const v = valoraciones[String(i)];
        const voto = v ? ` · ${v.valor === "bien" ? /*tr*/"BIEN" : /*tr*/"MAL"}${v.comentario ? `: ${v.comentario}` : ""}` : "";
        if (ev.tipo === suyo.tipo || ev.tipo === "usuario" || ev.tipo === "ia") {
          out.push(`- ${t} ${ev.tipo === "ia" ? "Scroll Builder" : suyo.nombre}: ${ev.texto || ""}${voto}`);
        } else if (ev.tipo === "herramienta") {
          out.push(/*tr*/`- ${t} herramienta ${ev.nombre || ""} ${ev.args ? /*tr*/`args=${ev.args}` : ""} → ${ev.resultado || ""} (${ev.ms || 0} ms${ev.enviada === false ? ", sin contestar" : ""})${voto}`);
        } else if (ev.tipo === "error") {
          out.push(/*tr*/`- ${t} ERROR: ${ev.mensaje || ev.texto || ""}${voto}`);
        } else if (ev.tipo === "mejora") {
          out.push(/*tr*/`- ${t} MEJORA: ${ev.texto || ""}${voto}`);
        } else if (ev.tipo === "consulta_tarde") out.push(/*tr*/`- ${t} llega tarde lo consultado (${ev.ms || 0} ms)${voto}`);
        else if (ev.tipo === "sin_respuesta") out.push(/*tr*/`- ${t} turno sin respuesta (${ev.ms || 0} ms): se le recuerda a la voz${voto}`);
        else if (ev.tipo === "interrupcion") out.push(`- ${t} interrupción${voto}`);
        else if (ev.tipo === "reconexion") out.push(`- ${t} reconexión${voto}`);
        else if (ev.tipo === "goaway") out.push(/*tr*/`- ${t} goAway${voto}`);
        else if (ev.tipo === "turno_fin") out.push(`- ${t} fin del turno de ${suyo.nombre}${voto}`);
        else if (ev.tipo === "primer_audio") out.push(`- ${t} primer audio de la IA${voto}`);
        else if (ev.tipo === "fin") out.push(`- ${t} fin de la llamada${voto}`);
        else if (ev.tipo === "modo") out.push(/*tr*/`- ${t} pantalla: ${ev.texto || ""}${voto}`);
        else if (ev.tipo === "audio_modo") out.push(/*tr*/`- ${t} audio: ${ev.texto || ""}${voto}`);
        else if (ev.tipo === "hablar") out.push(`- ${t} ${suyo.nombre} pulsa «Hablar» y corta a la IA${voto}`);
        else if (ev.tipo === "corte_voz") out.push(`- ${t} ${suyo.nombre} corta a la IA hablando (${ev.texto || ""})${voto}`);
      });
    } else if (Array.isArray(x.turnos) && x.turnos.length) {
      for (const t of x.turnos) out.push(`- ${t.at || ""}: ${t.texto || t.decir || t.evento || ""}`);
    } else if (Array.isArray(x.transcripcion) && x.transcripcion.length) {
      for (const t of x.transcripcion) out.push(`- ${t.at || ""} ${t.quien || ""}: ${t.texto || ""}`);
    } else {
      out.push("- (sin eventos)");
    }
    const lat = x.latencias || latencias(eventos);
    out.push("", /*tr*/"## Latencias", "");
    if (lat.turnos && lat.turnos.length) {
      out.push(`| Turno | Fin de ${suyo.nombre} | Primer audio | Latencia |`, "|---|---|---|---|");
      lat.turnos.forEach((t, i) => out.push(`| ${i + 1} | ${mmss(t.turno_fin)} | ${mmss(t.primer_audio)} | ${t.ms} ms |`));
      out.push("", `Mediana: ${lat.mediana} ms`);
    } else out.push("Sin latencias medidas.");
    out.push("", /*tr*/"## Valoraciones", "");
    const votos = Object.keys(valoraciones).sort((a, b) => Number(a) - Number(b));
    if (votos.length) for (const k of votos) {
      const v = valoraciones[k];
      out.push(`- ${mmss((eventos[Number(k)] || {}).t)} ${v.valor}${v.comentario ? `: ${v.comentario}` : ""}`);
    } else out.push("Sin valoraciones.");
    out.push("", /*tr*/"## Nota general", "", x.nota || "Sin nota.");
    out.push("", /*tr*/"## Mejoras", "");
    if (Array.isArray(x.mejoras) && x.mejoras.length) for (const m of x.mejoras) {
      out.push(`- [${m.estado || /*tr*/"nueva"}] ${mmss(m.t)} ${m.texto || ""}`);
    } else out.push("Sin mejoras.");
    return `${out.join("\n")}\n`;
  }


  // Las pantallas del núcleo a las que la voz puede ir (las demás son pestañas de extensión).
  const VISTAS_FIJAS = ["bandeja", "chat", "ajustes", "directo", "todas"];
  // Lo que la persona dice y no es el id de la pestaña: «mazo» es la pestaña `cartas`.
  const ALIAS_VISTA = { mazo: "cartas" };
  // Con Feed no hay vista «Bandeja»: quien la pide va al Feed.
  function vistaDestino(v, hayFeed) { const x = String(v || ""); return hayFeed && x === "bandeja" ? "cartas" : ALIAS_VISTA[x] || x; }

  // Palabras que solo dicen «hazlo una tarea» y no qué hay que hacer (la voz encargó «Crear una tarea.»).
  const RELLENO_ENCARGO = new Set(("crea crear creame creala crealo hazlo hazla hazmelo encarga encargar encargalo encargala " +
    "encargaselo encargamelo apunta apuntalo apuntamelo nueva nuevo otra otro una un unos unas la el lo los las tarea tareas " +
    "encargo encargos ticket issue eso esto esa ese esta este de del en a y que para por favor porfa porfavor ya vale venga ok " +
    "tambien ahora mismo me se al con " +
    // en inglés
    /*id*/"create make turn into delegate note down new another one an the it this that task tasks ticket issue job " +
    /*id*/"of for and please ok okay yes go on now also about with").split(" "));
  // Verbos y enlaces que son relleno solo al pedir una tarea («Haz una tarea sobre eso»); sin «tarea», «Haz la factura» es un encargo.
  const RELLENO_CON_TAREA = new Set(("haz hacer hazme abre abrir anade anadir pon poner ponme mete genera mas sobre como " +
    /*id*/"do open add put file raise more like").split(" "));
  const NOMBRE_TAREA = new Set(("tarea tareas encargo encargos ticket issue " + /*id*/"task tasks").split(" "));
  /** Verdadero si el encargo no dice qué hay que hacer: tras quitar el relleno no queda ninguna palabra propia. */
  function encargoVacio(encargo) {
    const palabras = String(encargo == null ? "" : encargo).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "")
      .split(/[^a-z0-9ñ]+/).filter(Boolean);
    const pideTarea = palabras.some((w) => NOMBRE_TAREA.has(w));
    return palabras.every((w) => RELLENO_ENCARGO.has(w) || (pideTarea && RELLENO_CON_TAREA.has(w)));
  }

  const CONTEXTO_MAX = 6000;
  /** El texto de un encargo por voz: el encargo y, debajo, lo hablado desde el encargo anterior, para que
   *  el agente que lo recibe vea de qué se hablaba y no tenga que adivinarlo (los últimos turnos, tope CONTEXTO_MAX).
   *  `desde` es el número del último turno ya encargado: lo anterior pertenece a una tarea hecha y no ensucia esta. */
  function textoDeEncargo(encargo, transcripcion, desde) {
    const cabecera = `Encargo por voz (llamada): ${encargo}`;
    const lineas = [];
    let largo = 0;
    const turnos = Array.isArray(transcripcion) ? transcripcion : [];
    for (let i = turnos.length - 1; i >= 0; i--) {
      const t = turnos[i];
      if (t && Number(t.n) <= (desde || 0)) break;
      const texto = t && typeof t.texto === "string" ? t.texto.trim() : "";
      if (!texto) continue;
      const l = `${t.quien || "?"}: ${texto}`;
      if (largo + l.length > CONTEXTO_MAX) break;
      lineas.unshift(l);
      largo += l.length + 1;
    }
    if (!lineas.length) return cabecera;
    return `${cabecera}\n\nLo hablado en la llamada hasta ahora (contexto del encargo; el encargo es lo de arriba):\n${lineas.join("\n")}`;
  }

  // RMS (0..1) de un trozo PCM 16 bits little-endian (lo que da el worklet).
  function rmsPcm16(buffer) {
    const v = new Int16Array(buffer);
    if (!v.length) return 0;
    let suma = 0;
    for (let i = 0; i < v.length; i++) { const x = v[i] / 32768; suma += x * x; }
    return Math.sqrt(suma / v.length);
  }

  // Compuerta contra el eco: mientras suena la IA, el micro solo pasa si la persona habla fuerte
  // de verdad (UMBRAL durante SEGUIDOS trozos de 40 ms), y entonces queda abierto ABIERTA_MS para que
  // pueda interrumpir. Lo demás va como silencio: el eco que deja el cancelador del navegador no llega
  // a Gemini y su detector de voz no corta su propia respuesta.
  const ECO = { UMBRAL: 0.06, SEGUIDOS: 3, ABIERTA_MS: 700 };
  // Con cascos el altavoz no llega al micro: el barge-in manda sobre el filtrado del eco. Se corta con
  // la voz antes (umbral más bajo) y la compuerta queda abierta más tiempo para que la persona acabe lo que dice.
  const ECO_CASCOS = { UMBRAL: 0.035, SEGUIDOS: 3, ABIERTA_MS: 1200 };
  /** `cfg`: ECO (sin saber si hay cascos) o ECO_CASCOS. `abre`: este trozo es el que abre la compuerta, es decir,
   *  la persona acaba de empezar a hablar encima de la IA (el instante en que se la corta, sin esperar a Gemini). */
  function compuerta(estado, rms, hablandoIA, ahora, cfg) {
    const c = cfg || ECO;
    const e = estado || { seguidos: 0, hasta: 0 };
    if (!hablandoIA) return { pasa: true, abre: false, estado: { seguidos: 0, hasta: 0 } };
    const seguidos = rms >= c.UMBRAL ? e.seguidos + 1 : 0;
    const abre = seguidos >= c.SEGUIDOS && ahora >= e.hasta;
    const hasta = seguidos >= c.SEGUIDOS ? ahora + c.ABIERTA_MS : e.hasta;
    return { pasa: ahora < hasta, abre, estado: { seguidos, hasta } };
  }

  // Medio dúplex: sin auriculares el altavoz se cuela en el micro y ni la compuerta ni el cancelador
  // bastan. Mientras suena la IA (y una cola) el micro va como silencio; la persona interrumpe con «Hablar».
  const MEDIO = { COLA_MS: 450 };

  /** Cómo se oye la llamada: "duplex" (micro siempre abierto, con cascos) o "medio" (micro cerrado mientras suena la IA).
   *  `pref`: lo que la persona eligió, "cascos" o "altavoz". Sin elegir manda lo medido en esta llamada (`eco`, de
   *  `detectarEco`): con cascos acaba en dúplex sin pulsar nada; por el altavoz, o mientras no se sabe, medio. */
  function modoAudio(pref, eco) {
    if (pref === "altavoz") return "medio";
    return pref === "cascos" || eco === "limpio" ? "duplex" : "medio";
  }

  // ¿El micro oye el altavoz? Se mide con la IA sonando y el micro cerrado. En el móvil sin cascos la voz de la IA
  // entraba al micro a 0,2-0,27 (la persona, a 0,01-0,04) y en dúplex la IA se cortaba a sí misma a los 0,4 s.
  const DETECTAR = { ALTOS: 5, TROZOS: 37, LIMPIAS: 2 }; // trozos de 40 ms: 0,2 s fuertes son eco; 1,5 s sin ellos, no lo hay
  /** `{estado, veredicto}`: "eco", "limpio" o null (falta escuchar). Solo cuentan los trozos con la IA sonando.
   *  «eco» no es definitivo (un «vale» o un ruido encima de la IA lo parece): con LIMPIAS ventanas seguidas sin
   *  oírse pasa a «limpio». */
  function detectarEco(estado, rms, suena) {
    const e = estado || { trozos: 0, altos: 0, limpias: 0, veredicto: null };
    if (!suena) return { estado: e, veredicto: e.veredicto };
    let { limpias, veredicto } = e;
    let trozos = e.trozos + 1, altos = e.altos + (rms >= ECO_CASCOS.UMBRAL ? 1 : 0);
    if (altos >= DETECTAR.ALTOS) { veredicto = "eco"; limpias = 0; trozos = 0; altos = 0; }
    else if (trozos >= DETECTAR.TROZOS) {
      limpias += 1; trozos = 0; altos = 0;
      if (veredicto !== "eco" || limpias >= DETECTAR.LIMPIAS) veredicto = "limpio";
    }
    return { estado: { trozos, altos, limpias, veredicto }, veredicto };
  }

  /** La compuerta que toca: la de cascos salvo que la persona haya dicho que oye por el altavoz. */
  const configEco = (pref) => (pref === "altavoz" ? ECO : ECO_CASCOS);

  /** ¿Pasa este trozo de micro? `suena`: la IA está sonando ahora. Tras sonar, el micro sigue cerrado COLA_MS (el eco
   *  de la última sílaba). `estado.abierto`: la persona ha pulsado «Hablar»; vale hasta que la IA vuelva a sonar. */
  function puertaMedioDuplex(estado, suena, ahora) {
    const e = estado || { hasta: 0, abierto: false };
    if (suena) return { pasa: false, estado: { hasta: ahora + MEDIO.COLA_MS, abierto: false } };
    return { pasa: e.abierto || ahora >= e.hasta, estado: e };
  }

  /** El estado tras pulsar «Hablar»: micro abierto ya, sin esperar la cola. */
  const abrirMicroMedioDuplex = () => ({ hasta: 0, abierto: true });

  /** ¿Se tira el audio que llega de la IA? Tras «Hablar» se descarta lo que aún viene de ese turno, hasta que
   *  Gemini lo da por interrumpido o terminado (después, lo nuevo suena). `sc`: `serverContent` del mensaje. */
  function descartarAudio(descartando, sc) {
    if (!descartando) return { descarta: false, sigue: false };
    const s = sc || {};
    return { descarta: !s.interrupted, sigue: !(s.interrupted || s.turnComplete) };
  }

  /** Lo último que dijo la persona: sus `n` últimas frases de los últimos `ventanaMs`, juntas y con un tope. El servidor
   *  comprueba con ellas que el comentario de una valoración es suyo y no una frase de relleno de la voz. */
  function dichoReciente(transcripcion, ahora, ventanaMs, n) {
    const suyas = (Array.isArray(transcripcion) ? transcripcion : []).filter((x) => x && x.quien === QUIEN.nombre && x.texto && ahora - (x._t || 0) < (ventanaMs || 120000));
    return suyas.slice(-(n || 3)).map((x) => x.texto).join(" ").slice(-600);
  }

  /** Lo que se anota en los eventos de la llamada y se lee en la vista Llamadas. */
  const textoModoAudio = (modo) => (modo === "medio" ? "medio dúplex (sin cascos)" : "dúplex (con cascos)");

  /** Qué hay que rehacer cuando la página vuelve a verse en mitad de una llamada (pantalla bloqueada o app en
   *  segundo plano: el móvil suspende el audio, puede cortar el micro y el WebSocket). `est`: fase de la llamada,
   *  si el WebSocket sigue abierto, el estado del AudioContext y si alguna pista del micro ha terminado. */
  function alVolver(est) {
    const e = est || {};
    const enLlamada = e.fase === "activa" || e.fase === "conectando";
    if (!enLlamada) return { audio: false, micro: false, reconectar: false };
    return {
      audio: e.ctxEstado !== "running",
      micro: !!e.microTerminado,
      reconectar: e.fase === "activa" && !e.wsAbierto,
    };
  }

  /** La llamada flotante (pestaña pequeña) y a pantalla completa. El botón de tamaño alterna entre las dos. */
  const otroModo = (modo) => (modo === "completa" ? "flotante" : "completa");

  /** Dónde queda la ventana flotante al arrastrarla. Entera dentro de la pantalla, con `margen` px de aire; si la
   *  ventana es mayor que la pantalla, se pega arriba/izquierda. `x` e `y` son la esquina superior izquierda. */
  function limitarPosicion(x, y, ancho, alto, vw, vh, margen) {
    const m = Number.isFinite(margen) ? margen : 8;
    const tope = (v, tam, pantalla) => Math.max(m, Math.min(Number.isFinite(v) ? v : m, pantalla - tam - m));
    return { x: Math.round(tope(x, ancho, vw)), y: Math.round(tope(y, alto, vh)) };
  }

  /** Cuánto hace que se dijo un turno («ahora», «hace 3 min», «hace 1 h»). A pantalla completa el reloj de la cabecera
   *  ya dice «00:01» (lo que lleva la llamada): la hora de cada turno es otra cosa y no puede parecerse. */
  function hace(iso, ahora) {
    const t = new Date(iso).getTime();
    const n = Number.isFinite(ahora) ? ahora : Date.now();
    if (Number.isNaN(t)) return "";
    const s = Math.max(0, Math.floor((n - t) / 1000));
    if (s < 45) return /*tr*/"ahora";
    const min = Math.round(s / 60);
    if (min < 60) return `hace ${min} min`;
    return `hace ${Math.floor(min / 60)} h`;
  }

  /** La transcripción de una llamada como texto para guardar: una línea por turno, con la hora si la hay. */
  function textoTranscripcion(transcripcion, inicioIso) {
    const dos = (n) => String(n).padStart(2, "0");
    const hora = (iso) => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? "" : d.toTimeString().slice(0, 8); };
    const lineas = (transcripcion || []).filter((t) => t && String(t.texto || "").trim())
      .map((t) => `${hora(t.at) ? `[${hora(t.at)}] ` : ""}${t.quien === "Bandeja" ? "Scroll Builder" : t.quien || "?"}: ${String(t.texto).trim()}`);
    const cab = `Llamada con Scroll Builder${inicioIso && !Number.isNaN(new Date(inicioIso).getTime()) ? ` · ${(() => { const d = new Date(inicioIso); return `${d.getFullYear()}-${dos(d.getMonth() + 1)}-${dos(d.getDate())} ${dos(d.getHours())}:${dos(d.getMinutes())}`; })()}` : ""}`;
    return lineas.length ? `${cab}\n\n${lineas.join("\n")}\n` : "";
  }

  /** Nombre del archivo al guardarla: llamada-AAAA-MM-DD-HHMM.txt (hora local). */
  function nombreTranscripcion(fecha) {
    const d = fecha instanceof Date ? fecha : new Date();
    const dos = (n) => String(n).padStart(2, "0");
    return `${/*tr*/"llamada"}-${d.getFullYear()}-${dos(d.getMonth() + 1)}-${dos(d.getDate())}-${dos(d.getHours())}${dos(d.getMinutes())}.txt`;
  }

  /** Por qué no se ha abierto el micrófono: no es la red, así que no dice «Sin conexión». */
  function errorMicro(e) {
    const nombre = (e && e.name) || "";
    if (nombre === "NotAllowedError" || nombre === "SecurityError") return "No tengo permiso para usar el micrófono. Actívalo en los ajustes del navegador para esta web y reintenta.";
    if (nombre === "NotFoundError" || nombre === "OverconstrainedError") return "No encuentro ningún micrófono.";
    if (nombre === "NotReadableError" || nombre === "AbortError") return "El micrófono está en uso por otra app. Ciérrala y reintenta.";
    if (nombre === "ModuloDeAudio") return "No he podido cargar el audio de la llamada. Comprueba la conexión y reintenta.";
    return "No he podido abrir el micrófono.";
  }

const API = { errorMicro, quienEs, usuario, dichoReciente, otroModo, limitarPosicion, alVolver, bytesDeB64, b64DeBytes, pcm16LE, pcmAFloat32, mensajeDe, transcripcionesDe, audioDe, toolResponse, tituloDeSesion, sinCodigos, rmsPcm16, compuerta, ECO, ECO_CASCOS, configEco, MEDIO, modoAudio, detectarEco, puertaMedioDuplex, abrirMicroMedioDuplex, descartarAudio, textoModoAudio, VISTAS_FIJAS, vistaDestino, textoDeEncargo, encargoVacio, usoDeMetadata, sumaUso, totalUso, acumularUso, maxUso, agruparTranscripcion, cerrarTranscripcion, latencias, markdownJuez, mmss, hace, textoTranscripcion, nombreTranscripcion };
  root.SBLLLIVE_PURO = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
