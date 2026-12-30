"use strict";
// Lo que el móvil guarda y reenvía cuando el PC no responde: un mensaje en envío y el audio de un
// dictado se escriben en el móvil (IndexedDB) y no se borran hasta que el PC confirma con un 2xx. Mientras la
// página está abierta se reenvían con espera creciente; al volver a abrirla se recuperan y se ofrece reenviarlos.
// Aquí vive lo que no toca el DOM: qué fallos se reintentan, cuánto se espera, qué aviso toca según cuánto dura
// el corte y la cola. app.js la usa desde `window.SBN_COLA`. Nada aquí escribe HTML.
(function (root) {
  const ESPERAS_S = [1, 2, 4, 8, 15]; // la última se repite: el tope es 15 s
  const REINICIO_S = 30; // reiniciar el núcleo tarda ~7 s (en cada despliegue); si dura más que esto, algo va mal
  const MICROCORTE_MS = 2500; // un corte de red más corto no se avisa
  // 0 = sin respuesta (fetch falló o se abortó). 408/429: el servidor pide esperar. 502/503/504/530: el túnel o el
  // núcleo no están; 524: el núcleo tardó más de lo que aguanta el túnel. Un 4xx de otro tipo es culpa del
  // mensaje (inválido, sin permiso): reenviarlo igual solo repetiría el fallo.
  // Un envío «lento» (el PC contesta tarde: el túnel corta a los 100 s con un 524, o el cliente se cansa antes) no se
  // reintenta sin fin: cada intento sube todo el audio y el PC transcribe de uno en uno.
  const MAX_LENTOS = 3;
  // El dictado (`/api/voz/transcribir`) también reintenta un 500: un reinicio del núcleo con la transcripción en vuelo
  // lo da, y el audio es lo único que la persona no puede repetir. Un 500 que se repite (un fallo de verdad) no se reenvía
  // sin fin: a los MAX_500 intentos el dictado queda «fallido», con su botón.
  const MAX_500 = 5;
  const REINTENTABLES = new Set([0, 408, 429, 502, 503, 504, 524, 530]);
  const reintentable = (status, it) => REINTENTABLES.has(status) || (status === 500 && !!it && it.tipo === "audio");
  // Los que, además, dicen «no hay conexión con el PC» (el aviso de arriba); 524 y 429 no: el PC está, solo va lento.
  const SIN_PC = new Set([0, 502, 503, 504, 530]);
  const sinPc = (status) => SIN_PC.has(status);
  const lento = (e) => !!e && (e.limitado === true || e.status === 524);
  const espera = (n) => ESPERAS_S[Math.min(Math.max(0, n | 0), ESPERAS_S.length - 1)] * 1000;

  // --- el aviso según cuánto dura el corte ------------------------------------------------------
  // El código del fallo dice qué parte no contesta, y el aviso la nombra:
  //   502/503/504  el túnel llega al PC pero Scroll Builder no contesta: se reinicia (casi siempre, un despliegue).
  //   530          el túnel no encuentra el PC: apagado, suspendido o sin Internet.
  //   0            no hubo respuesta: la red de este dispositivo o, sin Cloudflare por medio (Tailscale), también el PC
  //                apagado; no se distinguen y el aviso no afirma cuál. Abierto en el propio PC (`directo`, sin túnel
  //                ni red por medio) solo puede ser Scroll Builder.
  const TEXTOS = {
    reinicio: "Scroll Builder se está reiniciando, normalmente para actualizarse. Tu PC sigue encendido.",
    servicio: "Scroll Builder no responde, aunque tu PC sigue encendido.",
    pc: "No se llega a tu PC: puede estar apagado, suspendido o sin Internet.",
    red: "Se ha cortado la conexión. Reconectando…",
    redLarga: "No hay conexión: puede fallar la red de este dispositivo o estar apagado tu PC.",
    movil: "Este dispositivo no tiene Internet.",
  };
  const CALMA = new Set(["reinicio", "red"]); // cortes de segundos que se arreglan solos: sin el rojo de avería
  function causa(status, directo) {
    if (status === 530) return "pc";
    return status === 0 && !directo ? "red" : "servicio";
  }
  // `e`: {status, ms (desde que falla por esa causa), movilOffline, directo}. `null`: aún no se avisa (un microcorte de red,
  // típico al volver a la app en el móvil, se arregla solo antes de que dé tiempo a leer nada).
  function tipoCorte(e) {
    if (e.movilOffline && !e.directo) return "movil";
    const c = causa(e.status, e.directo), largo = e.ms >= REINICIO_S * 1000;
    if (c === "pc") return "pc";
    if (c === "servicio") return largo ? "servicio" : "reinicio";
    if (e.ms < MICROCORTE_MS) return null;
    return largo ? "redLarga" : "red";
  }
  const textoCorte = (e) => TEXTOS[tipoCorte(e)] || "";
  const esDirecto = (host) => /^(localhost|127(\.\d+){3}|\[?::1\]?)$/.test(host || "");

  // Cuándo empezó el corte y cuál fue el último fallo; se cierra con el primer éxito. Si la causa cambia a mitad (vuelve
  // la red y entonces se ve que el PC está apagado), la cuenta empieza de nuevo: lo de antes era otro corte.
  function crearCorte(ahora = Date.now, movilOffline = () => false, directo = false) {
    let desde = null, status = 0;
    const e = () => ({ status, ms: ahora() - desde, movilOffline: movilOffline(), directo });
    const tipo = () => (desde === null ? null : tipoCorte(e()));
    return {
      fallo(s) { if (desde === null || causa(s, directo) !== causa(status, directo)) desde = ahora(); status = s; },
      ok() { desde = null; },
      activo: () => desde !== null,
      tipo,
      calma: () => CALMA.has(tipo()),
      texto: () => (desde === null ? "" : textoCorte(e())),
    };
  }

  // --- almacenes -----------------------------------------------------------------------------
  // Los dos con la misma forma: `poner(item)`, `borrar(id)` (el item y sus trozos), `todos()`,
  // `ponerTrozo(id, n, blob)` y `trozos(id)` (en orden). El de memoria es el de las pruebas y el de repuesto si
  // el navegador no deja IndexedDB (navegación privada de algunos Safari).
  function almacenMemoria(base) {
    const items = new Map(), partes = new Map();
    if (base) { for (const [k, v] of base.datos.items) items.set(k, v); for (const [k, v] of base.datos.partes) partes.set(k, v); }
    return {
      datos: { items, partes }, // `base`: otra «sesión» sobre lo mismo, como una recarga de la página
      async poner(item) { items.set(item.id, JSON.parse(JSON.stringify(item))); },
      async borrar(id) { items.delete(id); partes.delete(id); },
      async todos() { return [...items.values()].map((i) => JSON.parse(JSON.stringify(i))); },
      async ponerTrozo(id, n, blob) { const t = partes.get(id) || []; t[n] = blob; partes.set(id, t); },
      async trozos(id) { return (partes.get(id) || []).filter((b) => b !== undefined); },
    };
  }

  function almacenIDB(idb, nombre = "sb-envios") {
    let abierta = null;
    const abrir = () => abierta || (abierta = new Promise((res, rej) => {
      const q = idb.open(nombre, 1);
      q.onupgradeneeded = () => {
        q.result.createObjectStore("items", { keyPath: "id" });
        q.result.createObjectStore("trozos", { keyPath: ["id", "n"] });
      };
      q.onsuccess = () => res(q.result);
      q.onerror = () => { abierta = null; rej(q.error); };
    }));
    const pedir = (r) => new Promise((res, rej) => { r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
    const tx = async (tablas, modo, fn) => {
      const db = await abrir();
      const t = db.transaction(tablas, modo);
      const fin = new Promise((res, rej) => { t.oncomplete = () => res(); t.onerror = () => rej(t.error); t.onabort = () => rej(t.error); });
      const out = await fn(t);
      await fin;
      return out;
    };
    return {
      poner: (item) => tx(["items"], "readwrite", (t) => pedir(t.objectStore("items").put(item))),
      borrar: (id) => tx(["items", "trozos"], "readwrite", (t) => Promise.all([
        pedir(t.objectStore("items").delete(id)),
        pedir(t.objectStore("trozos").delete(IDBKeyRange.bound([id, 0], [id, Infinity]))),
      ])),
      todos: () => tx(["items"], "readonly", (t) => pedir(t.objectStore("items").getAll())),
      ponerTrozo: (id, n, blob) => tx(["trozos"], "readwrite", (t) => pedir(t.objectStore("trozos").put({ id, n, blob }))),
      trozos: (id) => tx(["trozos"], "readonly", async (t) => (await pedir(t.objectStore("trozos").getAll(IDBKeyRange.bound([id, 0], [id, Infinity])))).map((r) => r.blob)),
    };
  }

  // El de IndexedDB si el navegador lo da y abre; si no, el de memoria (se sigue reintentando mientras la página
  // esté abierta, pero lo pendiente no sobrevive a cerrarla).
  async function almacenDe(idb) {
    if (idb) {
      try { const a = almacenIDB(idb); await a.todos(); return { almacen: a, persistente: true }; } catch (_) { /* sin IndexedDB */ }
    }
    return { almacen: almacenMemoria(), persistente: false };
  }

  // La salida: lo que se manda mientras la página se cierra. IndexedDB es asíncrono y una página que se descarga no llega
  // a escribir en él; esto (localStorage) es síncrono. Se apunta antes de enviar y se quita con el 2xx: la página siguiente
  // lo pasa a la cola y lo reenvía con su mismo `id`.
  function salidaDe(storage, prefijo = "sb-salida.") {
    const probar = (fn, si) => { try { return fn(); } catch (_) { return si; } }; // sin almacenamiento o lleno
    return {
      poner: (it) => probar(() => storage.setItem(prefijo + it.id, JSON.stringify(it))),
      quitar: (id) => probar(() => storage.removeItem(prefijo + id)),
      todos: () => probar(() => Object.keys(storage).filter((k) => k.startsWith(prefijo)).map((k) => probar(() => JSON.parse(storage.getItem(k)), null)).filter(Boolean), []),
    };
  }

  // --- la cola ---------------------------------------------------------------------------------
  // Cada item es un JSON con `id` (único: el `cid` del mensaje o el id de la grabación), `tipo`, lo que haga falta
  // para enviarlo, `estado` ("pendiente" o "fallido") e `intentos`. `enviar(item)` lo manda y devuelve la
  // respuesta, o lanza algo con `.status` (0 si no hubo respuesta). Solo un 2xx lo borra del almacén.
  // `esperar(ms)` es el sueño entre intentos (las pruebas lo sustituyen); `despertar()` lo corta, para reintentar
  // al momento cuando vuelve la conexión.
  // Los items con la misma `serie` (cambios sucesivos de una misma cosa) se guardan al momento, pero salen de uno en uno
  // y en el orden en que se pidieron, para que en el PC quede lo último que se quiso.
  // `sondear()` (opcional) dice si el PC contesta, con una petición mínima: antes de volver a mandar un envío tras un corte se
  // espera a que sea cierto, para no subir megas de audio cada 15 s con el PC caído. `azar()` da el 0-1 del jitter.
  // Los de la misma `fila` salen también de uno en uno y en orden, pero sin más: ninguno sustituye ni borra a otro (dos
  // mensajes a la misma conversación).
  // `salida` (opcional, `salidaDe`): para los items con `seguir`, que no pueden esperar al almacén.
  function crearCola({ almacen, enviar, esperar, alCambiar, alConfirmar, sondear, azar, reenviarSolo, salida }) {
    const jitter = (ms) => Math.round(ms * (1 + 0.3 * (azar || Math.random)()));
    const dormir = esperar || ((ms) => new Promise((res) => setTimeout(res, ms)));
    const items = new Map(), activos = new Map(); // id → item; id → {despertar}
    const series = new Map(); // serie → la promesa del último que se lanzó
    let cerrada = false; // la página se cierra: se dejan de reintentar y lo guardado queda para la siguiente
    const avisar = () => { if (alCambiar) { try { alCambiar(lista()); } catch (e) { console.error("cola:", e); } } };
    const lista = () => [...items.values()];

    // Lo que dejó una página anterior: lo que no reconoce el servidor no se reenvía solo; la web lo ofrece (reenviar o descartar). `excluir(item)`
    // deja fuera lo que esta misma página sigue gestionando (un dictado que acaba de terminar y espera al PC).
    // `reenviarSolo(item)` (opcional) marca lo que se reenvía sin preguntar: lo que el servidor reconoce por su `cid` (si
    // ya lo aplicó contesta lo mismo y no lo repite), p. ej. la respuesta que salió al cerrar la página y quedó sin confirmar.
    async function recuperar(excluir) {
      const solos = [], guardados = await almacen.todos();
      for (const it of salida ? salida.todos() : []) {
        if (items.has(it.id)) continue;
        it.fuera = true; // al confirmarse, la pantalla se pone al día: pudo cargar antes de que el PC lo tuviera
        const i = guardados.findIndex((g) => g.id === it.id);
        if (i >= 0) guardados[i].fuera = true;
        else { guardados.push(it); await almacen.poner(it).catch(() => null); }
      }
      for (const it of guardados.sort((a, b) => (a.creado || 0) - (b.creado || 0))) {
        if (items.has(it.id) || (excluir && excluir(it))) continue;
        items.set(it.id, it);
        if (reenviarSolo && it.estado !== "fallido" && reenviarSolo(it)) solos.push(it);
      }
      avisar();
      for (const it of solos) lanzar(it);
      return lista();
    }

    // Guarda el item (antes de enviar nada) y empieza a enviarlo. `hecho` resuelve con la respuesta del servidor y
    // se rechaza si el servidor lo rechaza para siempre (4xx): el item queda guardado como «fallido».
    async function anadir(item) {
      const it = { intentos: 0, estado: "pendiente", ...item };
      if (it.seguir && salida) { // la página puede estar cerrándose: sale ya, sin esperar al almacén
        salida.poner(it);
        items.set(it.id, it);
        const hecho = lanzar(it);
        almacen.poner(it).catch(() => null);
        avisar();
        return { item: it, hecho };
      }
      if (it.serie) await adelantar(it.serie);
      await almacen.poner(it);
      items.set(it.id, it);
      avisar();
      return { item: it, hecho: lanzar(it) };
    }

    // Antes de sumar uno a una serie: lo que dejó de ella una página anterior va delante aunque aún no se haya
    // recuperado, y lo que el PC rechazó se olvida (reenviarlo pisaría lo nuevo).
    async function adelantar(serie) {
      const guardados = (await almacen.todos()).filter((i) => i.serie === serie).sort((a, b) => (a.creado || 0) - (b.creado || 0));
      for (const g of guardados) {
        const it = items.get(g.id) || g;
        if (it.estado === "fallido") { items.delete(it.id); await almacen.borrar(it.id); continue; }
        if (!items.has(it.id)) { items.set(it.id, it); lanzar(it); }
      }
    }

    function lanzar(it) {
      if (activos.has(it.id)) return activos.get(it.id).hecho;
      const a = { despertar: () => {}, hecho: null };
      activos.set(it.id, a);
      const orden = it.serie || it.fila;
      const antes = orden ? series.get(orden) : null;
      a.hecho = (async () => {
        try {
          if (antes) {
            await antes.catch(() => null);
            if (cerrada) return new Promise(() => {}); // queda guardado para la página siguiente
            if (!items.has(it.id)) return null; // lo descartó la persona mientras esperaba
          }
          for (;;) {
            let r;
            try { r = await enviar(it); }
            catch (e) {
              const status = e && Number.isInteger(e.status) ? e.status : 0;
              if (!items.has(it.id) || cerrada) throw e; // lo descartó el usuario, o se cierra la página
              if (lento(e)) it.lentos = (it.lentos || 0) + 1;
              if (status === 500) it.e500 = (it.e500 || 0) + 1; else if (status !== 0) it.e500 = 0;
              if (!reintentable(status, it) || (it.lentos || 0) >= MAX_LENTOS || (it.e500 || 0) >= MAX_500) {
                it.estado = "fallido";
                it.codigo = status;
                it.error = lento(e) ? "el PC tardó demasiado en contestar" : (e && e.message) || `error ${status}`;
                if (salida) salida.quitar(it.id);
                await almacen.poner(it);
                avisar();
                throw e;
              }
              it.intentos++; it.estado = "pendiente";
              avisar();
              for (;;) {
                await new Promise((res) => { a.despertar = res; dormir(jitter(espera(it.intentos - 1))).then(res, res); });
                if (!items.has(it.id) || cerrada) throw e;
                if (!sondear || (await sondear().catch(() => false))) break; // el PC no contesta: se espera sin subir nada
                it.intentos++;
              }
              continue;
            }
            // Confirmado por el servidor (2xx): ahora sí se borra del móvil.
            items.delete(it.id);
            if (salida) salida.quitar(it.id);
            await almacen.borrar(it.id);
            // Lo anterior de la misma serie que falló ya no se ofrece: reenviarlo pisaría esto.
            for (const v of it.serie ? lista() : []) {
              if (v.serie === it.serie && v.estado === "fallido" && (v.creado || 0) <= (it.creado || 0)) { items.delete(v.id); await almacen.borrar(v.id); }
            }
            avisar();
            if (alConfirmar) { try { await alConfirmar(it, r); } catch (e2) { console.error("cola:", e2); } }
            return r;
          }
        } finally { activos.delete(it.id); }
      })();
      a.hecho.catch(() => null); // quien no espere el resultado no deja un rechazo sin atender
      if (orden) series.set(orden, a.hecho);
      return a.hecho;
    }

    // Guarda algo que no salió y que solo decide la persona: nunca se reenvía solo. Si el móvil no deja guardarlo,
    // sigue en la memoria de esta página.
    async function apartar(item) {
      const it = { intentos: 0, ...item, estado: "fallido", apartado: true };
      items.set(it.id, it);
      avisar();
      await almacen.poner(it).catch(() => null);
      return it;
    }

    return {
      recuperar, anadir, apartar, lista,
      // Reenvía un item guardado (recuperado o fallido), quizá con otro destino.
      reenviar(id) { const it = items.get(id); if (!it) return null; it.estado = "pendiente"; it.intentos = 0; it.lentos = 0; it.e500 = 0; delete it.error; avisar(); return lanzar(it); },
      async descartar(id) { items.delete(id); if (salida) salida.quitar(id); await almacen.borrar(id); avisar(); const a = activos.get(id); if (a) a.despertar(); },
      despertar() { for (const a of activos.values()) a.despertar(); },
      cerrarPagina() { cerrada = true; for (const a of activos.values()) a.despertar(); }, // no borra nada del almacén
      enCurso: (id) => activos.has(id),
    };
  }

  // Envía algo por la cola esperando como mucho `ventanaMs`: si el PC contesta (reintentando por el camino, que cubre un
  // reinicio de ~6 s) devuelve la respuesta; si no, queda guardado, se sigue reintentando y devuelve null (quien llama ya
  // puede dar por hecho el envío: vaciar el cuadro, cerrar la tarjeta). Si el PC lo rechaza (4xx) lanza el error y no
  // deja nada guardado (el texto sigue donde estaba). Si el móvil no deja guardar, lanza un error con `noGuardado` y
  // quien llama lo envía igual, sin cola. `alGuardar(item)` corre al pasar a segundo plano.
  async function enviarConVentana(cola, item, { ventanaMs = 10000, alGuardar } = {}) {
    let guardado;
    try { guardado = await cola.anadir(item); }
    catch (e) { throw Object.assign(new Error("no se pudo guardar en el móvil"), { noGuardado: true, causa: e }); } // cuota, modo privado
    const { item: it, hecho } = guardado;
    let plazo = 0;
    const tarda = new Promise((res) => { plazo = setTimeout(() => { it.fuera = true; res(null); }, ventanaMs); });
    try {
      const r = await Promise.race([hecho, tarda]);
      if (r === null && alGuardar) alGuardar(it);
      return r;
    } catch (e) { await cola.descartar(it.id); throw e; }
    finally { clearTimeout(plazo); }
  }

  const API = { enviarConVentana, MAX_500, MAX_LENTOS, ESPERAS_S, REINICIO_S, MICROCORTE_MS, reintentable, sinPc, espera, tipoCorte, textoCorte, esDirecto, crearCorte, almacenMemoria, almacenIDB, almacenDe, salidaDe, crearCola };
  root.SBN_COLA = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
