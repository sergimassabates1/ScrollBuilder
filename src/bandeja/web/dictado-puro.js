"use strict";
// La lógica del dictado en vivo que no toca el DOM de la bandeja: dónde se escribe
// el texto en el cuadro, cómo se reparte una edición del usuario, dónde se corta lo oído y qué se
// repite. app.js la usa desde `window.SBN_DICTADO`. Nada aquí escribe HTML.
(function (root) {
  const VIVO = {
    VENTANA_S: 6, // con más de 6 s sin fijar (antes 12), se corta: en una pausa, o entre dos palabras que dos pasadas dicen igual
    MARGEN_S: 1.5, // al cortar entre palabras estables, quedan al menos 1,5 s sin fijar: lo último que se oye aún puede cambiar
    CORTE_ANTES_S: 0.04, // el corte entre palabras cae 40 ms antes de la siguiente (Parakeet da el inicio con 80 ms de precisión)
    PAUSA_S: 1.2, // tras una pausa así, lo oído ya no cambia: se fija todo
    FORZAR_S: 25, // sin pausas en 25 s, se corta entre dos palabras
    COLA_S: 0.4, // al parar, con este silencio al final de la última pasada, lo oído ya está
    RESCATE_MIN: 2, // se fija otra versión más completa que la pasada de turno si ≥ 2 de las últimas pasadas la dicen igual
    RESCATE_PASADAS: 10,
    ACUERDO_MS: 350, // dos pasadas se comparan para fijar texto (LocalAgreement) solo si pasaron ≥ 350 ms entre ellas
    RETENER_MS: 1000, // y una corrección que no se confirma (el oído alterna entre versiones) no retiene más de 1 s lo que se ve
    ESTABLE_MS: 300, // una corrección de lo que ya se ve en pantalla solo se enseña si dos pasadas la dicen igual y pasaron ≥ 300 ms
    IDIOMA_S: 8, // el idioma se fija con 8 s de grabación: con menos, es, ca y en bailan
    IDIOMA_LETRAS: 40,
  };
  const normal = (t) => t.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");

  // --- con qué pasada se compara la siguiente ---------------------------------------------
  // Por HTTP las pasadas llegaban cada 0,4-0,5 s. Por la conexión continua llegan cada 0,1 s, y el oído «parpadea»: una
  // pasada da una frase y la siguiente no (o la dice distinta). Dos pasadas seguidas casi iguales coinciden aunque las dos
  // se equivoquen, y ese acuerdo fija texto incompleto. Se compara con la pasada de hace ≥ ACUERDO_MS, no con la anterior,
  // salvo tras un corte (empieza el texto nuevo) o una edición del usuario (`v.hipotesisT = null`). Devuelve si esta pasada
  // pasa a ser la de comparación (y apunta la hora en `v.hipotesisT`).
  function guardarHipotesis(v, ahora, hayCorte) {
    if (hayCorte || v.hipotesisT === undefined || v.hipotesisT === null || ahora - v.hipotesisT >= VIVO.ACUERDO_MS) {
      v.hipotesisT = ahora;
      return true;
    }
    return false;
  }

  // --- rescatar lo que una pasada no oyó ----------------------------------------------------------------
  // El oído parpadea: con la misma ventana, una pasada trae una frase y la siguiente no (a menudo la primera de la
  // ventana). Al fijar texto con la pasada de turno se pierde la frase si justo esa pasada no la traía, y el acuerdo
  // entre dos pasadas (LocalAgreement) no lo evita: pueden fallar las dos. `versiones` son las palabras de las últimas
  // pasadas desde el último corte. Si hay otra versión de lo que va antes de `corte` que **contiene** la de turno (casi
  // todas sus palabras, en orden: ≥ 85 %) y trae más, y al menos `minimo` pasadas dicen esa misma versión palabra por
  // palabra, se fija esa. Siempre una versión entera de una pasada, nunca palabras sueltas de varias: lo que se oyó
  // distinto en cada pasada (otra forma de la misma palabra, un tartamudeo) no entra, y una alucinación de un solo
  // momento («CIPAC.») no se repite. Devuelve las palabras que se fijan.
  function completarCon(pal, n, corte, versiones, minimo = VIVO.RESCATE_MIN) {
    const base = pal.slice(0, n);
    if (!versiones || versiones.length < minimo || !base.length) return base;
    const clave = (ws) => ws.map((w) => normal(w.texto)).filter(Boolean);
    const turno = clave(base);
    const contiene = (a) => { // cuántas palabras de la de turno salen, en orden, en `a`
      let i = 0, ok = 0;
      for (const t of turno) { const k = a.indexOf(t, i); if (k >= 0) { ok++; i = k + 1; } }
      return ok >= 0.85 * turno.length;
    };
    const grupos = new Map();
    for (const ver of versiones) {
      const anteriores = ver.filter((w) => (w.ini + w.fin) / 2 < corte);
      const k = clave(anteriores);
      if (k.length <= turno.length || !contiene(k)) continue;
      const g = grupos.get(k.join(" ")) || { palabras: anteriores, pasadas: 0, n: k.length };
      g.pasadas++;
      grupos.set(k.join(" "), g);
    }
    let mejor = null;
    for (const g of grupos.values()) if (g.pasadas >= minimo && (!mejor || g.n > mejor.n)) mejor = g;
    return mejor ? mejor.palabras : base;
  }

  // --- que lo provisional no parpadee ----------------------------------------------------------------------------
  // Lo provisional es el final de la última pasada, que la siguiente puede corregir. Con pasadas cada 0,1-0,5 s el oído
  // cambia palabras ya escritas («digital» ↔ «y se»…) en cada una y el texto baila. Lo que se enseña (`v.provVisto`, las
  // palabras que hay en pantalla) solo cambia así:
  //  - si la pasada nueva **continúa** lo que se ve (lo mismo y más), se enseña ya: crecer no parpadea;
  //  - si **contradice** o acorta lo que se ve (cambia o quita palabras), se queda lo que se ve hasta que dos pasadas
  //    seguidas dicen esa misma corrección y pasaron ≥ ESTABLE_MS desde la primera: entonces se cambia, y de golpe.
  //    Si el oído no se decide (alterna entre versiones), a RETENER_MS de la primera contradicción se acepta la última pasada.
  // `hayCorte`: se acaba de fijar texto, lo provisional empieza de nuevo (nada que proteger). Devuelve las palabras a enseñar.
  function estabilizarProv(v, nuevas, ahora, hayCorte) {
    const clave = (ws) => ws.map((w) => normal(w.texto)).filter(Boolean);
    const aceptar = () => { v.provCandidato = null; v.provRetenidoT = null; v.provVisto = nuevas; return nuevas; };
    const visto = v.provVisto;
    if (hayCorte || !visto || !visto.length) return aceptar();
    if (!nuevas.length) return visto; // una pasada vacía (el oído parpadea) no borra nada ni cambia el estado
    const a = clave(visto), b = clave(nuevas);
    let p = 0;
    while (p < a.length && p < b.length && a[p] === b[p]) p++;
    if (p === a.length) return aceptar(); // lo que se ve sigue ahí: solo se suma
    // Contradice o acorta: se espera a que dos pasadas dejen de discrepar. La corrección es solo el tramo que sustituye a
    // lo que se ve (no las palabras nuevas de detrás: si no, al seguir hablando nunca se confirmaría); al confirmarse
    // se enseña la pasada entera.
    const cola = b.slice(p, a.length).join(" ");
    if (v.provRetenidoT === undefined || v.provRetenidoT === null) v.provRetenidoT = ahora;
    else if (ahora - v.provRetenidoT >= VIVO.RETENER_MS) return aceptar(); // tope: lo último oído manda, aunque dude
    const c = v.provCandidato;
    if (!c || c.cola !== cola) { v.provCandidato = { cola, t: ahora, n: 1 }; return visto; }
    c.n++;
    if (c.n >= 2 && ahora - c.t >= VIVO.ESTABLE_MS) return aceptar();
    return visto;
  }

  // --- escribir en el cuadro --------------------------------------------------------------------
  // Escribe `fijo` (ya no cambia) y `prov` (lo último, que la pasada siguiente puede corregir) en
  // el trozo `r` ({ini, fin}) de `ta`, con un espacio donde haga falta. El cursor del usuario se coloca
  // a mano: con "preserve", uno justo al final del trozo acababa seleccionándolo entero y la primera
  // tecla lo borraba. Antes del trozo no se mueve; detrás (o al final), sigue al texto. Se coloca
  // también sin foco: al volver con Tab, el navegador devuelve esa selección y, si fuera la
  // que dejó "preserve", taparía el trozo. `ta` es un textarea (o algo con su misma interfaz).
  // Devuelve el trozo nuevo, si cambió el texto y cuánto (`d`).
  function volcarEn(ta, r, fijo, prov) {
    const v = ta.value;
    const ini = Math.min(r.ini, v.length), fin = Math.min(Math.max(r.fin, ini), v.length);
    const antes = v.slice(0, ini), despues = v.slice(fin);
    const hueco = (a) => (a && !/\s$/.test(a) ? " " : "");
    let f = fijo ? hueco(antes) + fijo : "";
    let p = prov ? hueco(antes + f) + prov : "";
    const cola = (f || p) && despues && !/^\s/.test(despues) ? " " : "";
    if (p) p += cola; else f += cola;
    let cambio = false, d = 0;
    if (f + p !== v.slice(ini, fin)) {
      d = f.length + p.length - (fin - ini);
      const mover = (pos) => (pos >= fin ? pos + d : pos > ini ? Math.min(pos, ini + f.length + p.length) : pos);
      const sel = [mover(ta.selectionStart), mover(ta.selectionEnd), ta.selectionDirection];
      ta.setRangeText(f + p, ini, fin);
      ta.setSelectionRange(...sel);
      cambio = true;
    }
    return { ini: ini + f.length, fin: ini + f.length + p.length, cambio, d, finAntes: fin };
  }

  // --- el repaso de un trozo, mientras se sigue hablando ------------------------------------------------
  // `fijas`: lo escrito que ya no cambia, [{ini, fin, texto}]; `t`: un trozo que el PC ha vuelto a oír entero, con más
  // contexto. Devuelve lo escrito con ese tramo sustituido (`fijas`) y qué letras de lo escrito cambian (`ini`, `fin`), o
  // null si no hay nada que cambiar o no es de fiar.
  function repasarFijas(fijas, t) {
    const mid = (w) => (w.ini + w.fin) / 2;
    const antes = fijas.filter((w) => mid(w) < t.ini), dentro = fijas.filter((w) => mid(w) >= t.ini && mid(w) < t.fin);
    const viejo = dentro.map((w) => w.texto).join(" ");
    if (viejo === t.texto || !refinadoValido(viejo, t.texto)) return null;
    const ini = antes.map((w) => w.texto + " ").join("").length;
    return { ini, fin: ini + viejo.length, fijas: [...antes, { ini: t.ini, fin: t.fin, texto: t.texto }, ...fijas.filter((w) => mid(w) >= t.fin)] };
  }

  // --- una edición del usuario mientras dicta ------------------------------------------------------
  // `a` era el texto, `b` es ahora, `r` el trozo vivo. «desplazar»: la edición cae antes del trozo
  // y este se corre `d`. «ignorar»: cae después. «adoptar»: toca el trozo (o justo su borde): eso ya
  // es del usuario y el dictado sigue en `pos`, detrás de lo que escribió.
  function diffInput(a, b, r) {
    const m = Math.min(a.length, b.length);
    let p = 0;
    while (p < m && a[p] === b[p]) p++;
    let s = 0;
    while (s < m - p && a[a.length - 1 - s] === b[b.length - 1 - s]) s++;
    const finA = a.length - s, finB = b.length - s, d = b.length - a.length;
    if (finA < r.ini || (finA === r.ini && r.ini < r.fin)) return { accion: "desplazar", d };
    if (p > r.fin) return { accion: "ignorar", d };
    return { accion: "adoptar", pos: finA <= r.fin ? r.fin + d : finB, d };
  }

  // ¿La edición a→b toca el tramo [ini, fin] del cuadro? Una inserción cuenta si cae dentro, no
  // en sus bordes; un cambio o un borrado, si se pisan. Sirve para no sustituir con la pasada final un
  // texto que el usuario ya ha corregido a mano.
  function editaDentro(a, b, ini, fin) {
    const m = Math.min(a.length, b.length);
    let p = 0;
    while (p < m && a[p] === b[p]) p++;
    let s = 0;
    while (s < m - p && a[a.length - 1 - s] === b[b.length - 1 - s]) s++;
    const finA = a.length - s;
    return finA > p ? p < fin && finA > ini : p > ini && p < fin;
  }

  // Pasada final del catalán: ¿el texto de large-v3 (`nuevo`) es el mismo dictado que el que
  // se veía (`vivo`) o se ha ido a otra cosa? large-v3 y el oído de la GPU dicen lo mismo con un 4-10 % de
  // palabras distintas; si el largo cambia a menos de la mitad o a más del doble, o no queda nada, algo
  // salió mal (un bucle, una frase inventada, solo una parte) y se queda lo que se veía.
  function refinadoValido(vivo, nuevo) {
    const a = normal(vivo).length, b = normal(nuevo).length;
    return a > 0 && b > 0 && b >= 0.6 * a && b <= 1.6 * a;
  }

  // --- dónde se corta lo oído -------------------------------------------------------------------
  // El corte más tardío que deja delante como mucho `max` palabras: [palabras delante, segundo].
  // La pausa del final, que sigue abierta, solo vale si ya dura `cola` segundos.
  function corteEn(pal, pausas, max, dur, desde, cola) {
    for (let j = pausas.length - 1; j >= 0; j--) {
      const pa = pausas[j], abierta = pa.fin >= dur - 0.05;
      if (abierta && pa.fin - pa.ini < cola) continue;
      const corte = abierta ? Math.min(pa.ini + 0.3, (pa.ini + pa.fin) / 2) : (pa.ini + pa.fin) / 2;
      let n = 0;
      while (n < pal.length && (pal[n].ini + pal[n].fin) / 2 < corte) n++;
      if (n <= (abierta ? pal.length : max) && corte > desde + 0.05) return [n, corte];
    }
    return null;
  }

  // Hasta qué segundo del audio oyó voz esta pasada (desde `desde`), según las pausas del detector y las palabras; 0 si
  // nada. Con ello se sabe cuánto lleva callado quien dicta. Ante la duda (ruido que parece voz), cuenta como voz.
  function finVoz(r, desde) {
    const dur = r.segundos || 0, pal = r.palabras || [], pausas = r.pausas || [];
    const palabra = pal.length ? pal[pal.length - 1].fin : 0;
    if (dur - desde < 0.3) return palabra; // tan corta que el detector ni la mira
    const ult = pausas[pausas.length - 1];
    if (!ult || ult.fin < dur - 0.05) return Math.max(palabra, dur); // acaba hablando
    return ult.ini > desde + 0.05 ? Math.max(palabra, ult.ini) : palabra; // calla desde `ult.ini`, o toda la pasada
  }

  // Sin ninguna pausa en mucho rato (ruido de fondo que el VAD toma por voz), se corta igual en el
  // mayor hueco entre palabras de lo que acabó hace 3 s: si no, cada pasada tardaría más.
  function corteForzado(pal, dur) {
    let mejor = -1, hueco = -1;
    for (let i = 0; i + 1 < pal.length && pal[i].fin <= dur - 3; i++) {
      const h = pal[i + 1].ini - pal[i].fin;
      if (h >= hueco) { mejor = i; hueco = h; }
    }
    return mejor >= 0 ? [mejor + 1, (pal[mejor].fin + pal[mejor + 1].ini) / 2] : null;
  }

  // Sin pausa donde cortar y con la ventana ya larga: se corta entre dos palabras que las dos
  // últimas pasadas dicen igual (`k`, LocalAgreement), la última de ellas a ≥ MARGEN_S del final del audio.
  // Una pasada tarda lo que crece su ventana (150 ms con 0-2 s, 470-570 ms con más de 8 s); con voz real,
  // que casi no tiene pausas de 1,2 s, la ventana de 12 s se llenaba siempre. [palabras que se fijan, segundo] o null.
  function corteEstable(pal, k, dur, desde) {
    for (let n = Math.min(k, pal.length - 1); n >= 1; n--) {
      if (pal[n - 1].fin > dur - VIVO.MARGEN_S) continue;
      const corte = pal[n].ini - VIVO.CORTE_ANTES_S;
      if (corte > desde + 0.05 && corte >= pal[n - 1].ini) return [n, corte];
    }
    return null;
  }

  // Si el corte cae mal, la palabra puede salir otra vez al principio: lo que repite el final de
  // lo ya escrito (`antes`, el texto delante del trozo; hasta 5 palabras, en el primer segundo y
  // medio) se quita.
  function sinRepetir(pal, desde, antes) {
    if (!(desde > 0 && pal.length)) return pal;
    const cola = antes.slice(-200).split(/\s+/).map(normal).filter(Boolean);
    for (let i = Math.min(5, cola.length, pal.length); i >= 1; i--) {
      // Una sola palabra solo en el primer segundo: «Sí. Sí,» más separado puede ser de verdad.
      if (pal[i - 1].ini - desde < (i > 1 ? 1.5 : 1.0) && pal.slice(0, i).map((w) => normal(w.texto)).join(" ") === cola.slice(-i).join(" ")) return pal.slice(i);
    }
    return pal;
  }

  // Qué hacer con la respuesta de una pasada `r` ({palabras, pausas, segundos, idioma}), a partir de
  // `desde`: las palabras que quedan, el idioma (se fija con 8 s y texto suficiente) y el corte `c`
  // ([palabras que se fijan, segundo]) o null. Qué palabras dejan de cambiar (LocalAgreement, como
  // whisper_streaming): las que dos pasadas seguidas dicen igual (`hipotesis`), todas tras una pausa
  // y, al parar (`final`), todas.
  // `e`: {r, desde, final, antes, letras, idioma, hipotesis}.
  function planAplicar(e) {
    const dur = e.r.segundos || 0, pausas = e.r.pausas || [];
    const pal = sinRepetir(e.r.palabras || [], e.desde, e.antes || "");
    const todo = pal.map((w) => w.texto).join(" ");
    let idioma = e.idioma;
    // Con el oído de la GPU (Parakeet) el idioma no se detecta (la respuesta dice el que pidió la web, es por defecto): esperar
    // 8 s de audio para fijarlo solo retrasaba los cortes, y con ellos el texto, en el primer trozo de cada dictado.
    if (!idioma && e.r.idioma && (e.r.idioma_fijo || (dur >= VIVO.IDIOMA_S && e.letras + todo.length >= VIVO.IDIOMA_LETRAS))) idioma = e.r.idioma;
    let c = null;
    if (e.final) c = [pal.length, dur];
    else {
      // Con el idioma aún en el aire no se fija por pausas: podría quedar traducido. El corte
      // forzado sí vale: sin voz que fijar (ruido) el idioma nunca llega a fijarse.
      if (idioma) {
        let k = 0;
        while (k < pal.length && k < e.hipotesis.length && normal(pal[k].texto) === e.hipotesis[k]) k++;
        c = corteEn(pal, pausas, k, dur, e.desde, VIVO.PAUSA_S);
        // Ventana pasada de VENTANA_S sin pausa entre palabras ya estables: entre dos de ellas; y, si casi nada coincide
        // (el texto sigue cambiando), en la última pausa aunque queden palabras sin confirmar.
        if (!c && dur - e.desde > VIVO.VENTANA_S) c = corteEstable(pal, k, dur, e.desde) || corteEn(pal, pausas, pal.length, dur, e.desde, VIVO.PAUSA_S);
      }
      if (!c && dur - e.desde > VIVO.FORZAR_S) c = corteForzado(pal, dur);
    }
    return { pal, pausas, dur, idioma, c };
  }

  // --- esperas ----------------------------------------------------------------------------------
  // Espera a que `o[campo]` sea falso (p. ej. `componiendo`, el IME escribiendo) hasta `maxMs`.
  // Resuelve con true si acabó, false si se agotó el tiempo.
  function esperarSin(o, campo, maxMs = 4000, paso = 50) {
    return new Promise((res) => {
      const t0 = Date.now();
      const tic = () => {
        if (!o[campo]) res(true);
        else if (Date.now() - t0 >= maxMs) res(false);
        else setTimeout(tic, paso);
      };
      tic();
    });
  }

  // Transcribe de una vez lo que falta (desde `v.desde`). Si el usuario toca el trozo mientras tanto
  // (`v.gen` cambia y `v.desde` se mueve), esa respuesta ya cubre lo que ahora es suyo y se
  // duplicaría: se descarta y se pide otra vez desde el sitio nuevo. `pedir(desde)` hace la
  // petición; `espera` (opcional) aguarda lo que haga falta antes de dar la respuesta por buena.
  async function transcribirFalta(v, pedir, espera, intentos = 3) {
    for (let i = 0; i < intentos; i++) {
      const gen = v.gen, desde = v.desde;
      const r = await pedir(desde);
      if (espera) await espera();
      if (gen === v.gen) return { r, vigente: true };
    }
    return { r: null, vigente: false };
  }

  // --- medir en el navegador ------------------------------------------------------------
  // Retraso (s) del texto que se acaba de pintar: `fin` es dónde acabó la última palabra oída (s del audio) y
  // `ahora` cuántos s de grabación van. Solo cuenta si la palabra es nueva (su fin avanza más de 0,15 s sobre
  // la última vista, `v.finVisto`): en una pausa, la misma palabra sigue ahí y su retraso crece sin que el texto
  // vaya tarde. null si no es nueva o no hay palabras.
  function retrasoNuevo(v, fin, ahora) {
    if (fin === null || fin === undefined || !(fin > v.finVisto + 0.15)) return null;
    v.finVisto = fin;
    return ahora - fin;
  }
  // La métrica de una pasada, como viaja al núcleo: `retraso,rtt,cada,ventana` en ms enteros («-» si falta).
  // `retraso` y `ventana` están en s; `rtt` (ida y vuelta de la petición) y `cada` (cada cuántos ms entrega el
  // MediaRecorder un trozo: 250 pedidos; Chromium da ~300), en ms.
  function paramNav(m) {
    const f = (x, k) => (x === null || x === undefined || !Number.isFinite(x) ? "-" : String(Math.round(x * k)));
    const campos = [f(m.retraso, 1000), f(m.rtt, 1), f(m.cada, 1), f(m.ventana, 1000)];
    // De la ida y vuelta, lo que esperó dentro del núcleo (`cola`) y lo que fue red (`red`), en ms.
    if (m.cola !== undefined || m.red !== undefined) campos.push(f(m.cola, 1), f(m.red, 1));
    return campos.join(",");
  }
  // Red de una pasada (ms): lo que sobra de la ida y vuelta `rtt` tras lo que el núcleo dice haber esperado (`cola`) y
  // tardado (`pasada`). null si falta algo; nunca negativa (los relojes de los dos lados no coinciden al milisegundo).
  function redDe(rtt, cola, pasada) {
    if (![rtt, cola, pasada].every((x) => typeof x === "number" && Number.isFinite(x))) return null;
    return Math.max(0, rtt - cola - pasada);
  }

  // Texto en vivo por una conexión continua: la pasada del núcleo puede haber empezado antes de que le
  // llegara el último `desde` de la web (se pisan: la web ya fijó texto con la pasada anterior). Se quita de la
  // respuesta lo que cae antes de `desde` (palabras cuyo centro está antes: así las contó el corte) y las pausas que
  // acaban antes; lo demás queda igual. Devuelve la misma respuesta si no hay nada que quitar.
  function recortarDesde(r, desde) {
    const pal = r.palabras || [], pausas = r.pausas || [];
    const mid = (w) => (w.ini + w.fin) / 2;
    if (!pal.some((w) => mid(w) < desde) && !pausas.some((p) => p.fin <= desde)) return r;
    return { ...r, palabras: pal.filter((w) => mid(w) >= desde), pausas: pausas.filter((p) => p.fin > desde) };
  }

  // Qué hace el texto en vivo con una pasada que falló. `v` es su estado ({roto, fallos, hastaOtra, resync,
  // enviados, parte, ultimo}); `cola` da `reintentable(status)` y `espera(n)` (cola-envio.js). Antes, un solo fallo
  // (un reinicio del PC de 6 s) apagaba el texto en vivo de toda la grabación.
  //  - «reintentar»: el PC no contesta (0, 502, 503, 504, 524, 530…): se reenvía el mismo trozo tras una espera creciente.
  //  - «resincronizar»: 409, el PC perdió la grabación (se reinició): se vuelve a subir entera desde la parte 0, hasta
  //    `maxResync` veces.
  //  - «apagar»: un rechazo definitivo (4xx) o un proveedor sin texto en vivo (428, 501): al parar, se transcribe de una vez.
  function falloParcial(v, status, ahora, cola, maxResync = 3) {
    if (status === 409 && v.resync < maxResync) {
      v.resync++; v.enviados = 0; v.parte = 0; v.ultimo = 0;
      return "resincronizar";
    }
    if (cola.reintentable(status)) {
      v.fallos++;
      v.hastaOtra = ahora + cola.espera(v.fallos - 1);
      return "reintentar";
    }
    v.roto = true;
    return "apagar";
  }

  const API = { VIVO, normal, repasarFijas, volcarEn, diffInput, editaDentro, refinadoValido, finVoz, corteEn, corteEstable, corteForzado, sinRepetir, planAplicar, esperarSin, transcribirFalta, falloParcial, retrasoNuevo, paramNav, redDe, recortarDesde, guardarHipotesis, completarCon, estabilizarProv };
  root.SBN_DICTADO = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
