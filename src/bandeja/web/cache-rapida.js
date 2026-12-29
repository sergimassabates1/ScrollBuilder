"use strict";
// La última copia de lo que la bandeja pinta al abrir (datos del tablero, bandeja, empresas y conversaciones), guardada
// en el móvil (IndexedDB): al abrir se pinta la misma vista de siempre con esos datos y los de verdad llegan detrás, en
// vez de una pantalla en blanco mientras el PC contesta. Aquí vive lo que no toca el DOM; app.js la usa desde
// `window.SBN_CACHE`. Nada se guarda sin sesión: al cerrarse la
// sesión (401) se borra todo.
(function (root) {
  const VERSION = 1; // sube si cambia la forma de lo guardado: una copia de otra versión se ignora
  const VIDA_MS = 3 * 24 * 3600 * 1000; // pasados 3 días la copia ya no es «la última bandeja»: se espera a la real
  // Qué lecturas de la API se guardan y se pintan al abrir. Solo GET sin parámetros: lo que se lee entero al arrancar.
  const RUTAS = new Set(["/api/datos", "/api/bandeja", "/api/scopes", "/api/sesiones"]);
  // Las que declara una vista de extensión (`BandejaExt.api(ruta, {copia: true})`): se guardan, pero no se piden al abrir.
  const DE_VISTAS = new Set();
  const admitir = (ruta) => { DE_VISTAS.add(ruta); };
  const guardable = (ruta) => RUTAS.has(ruta) || DE_VISTAS.has(ruta);

  // El almacén de IndexedDB (un objeto por ruta) y uno de memoria para las pruebas y para un navegador sin IndexedDB.
  function almacenMemoria() {
    const m = new Map();
    return { async leer(k) { return m.has(k) ? m.get(k) : undefined; }, async poner(k, v) { m.set(k, v); }, async borrar() { m.clear(); } };
  }
  function almacenIDB(idb, nombre = "sb-cache") {
    let abierta = null;
    const abrir = () => abierta || (abierta = new Promise((res, rej) => {
      const q = idb.open(nombre, 1);
      q.onupgradeneeded = () => q.result.createObjectStore("copias");
      q.onsuccess = () => res(q.result);
      q.onerror = () => { abierta = null; rej(q.error); };
    }));
    const tx = async (modo, fn) => {
      const db = await abrir();
      return new Promise((res, rej) => {
        const t = db.transaction("copias", modo);
        let out;
        t.oncomplete = () => res(out);
        t.onerror = t.onabort = () => rej(t.error);
        const r = fn(t.objectStore("copias"));
        if (r) r.onsuccess = () => { out = r.result; };
      });
    };
    return {
      leer: (k) => tx("readonly", (s) => s.get(k)),
      poner: (k, v) => tx("readwrite", (s) => s.put(v, k)),
      borrar: () => tx("readwrite", (s) => s.clear()),
    };
  }

  // `ahora()` da los ms actuales. Todo fallo del almacén se traga: la copia es una ayuda, nunca una condición para abrir.
  function crear({ almacen, ahora = Date.now }) {
    const claves = new Set(); // lo que ya se guardó en esta página, para saber qué leer y qué esperar
    return {
      // La copia de `ruta`, o undefined si no hay, es de otra versión o es demasiado vieja.
      async leer(ruta) {
        if (!guardable(ruta)) return undefined;
        try {
          const c = await almacen.leer(ruta);
          if (!c || c.v !== VERSION || !(ahora() - c.at < VIDA_MS) || c.datos === undefined) return undefined;
          return c.datos;
        } catch (_) { return undefined; }
      },
      async guardar(ruta, datos) {
        if (!guardable(ruta) || datos === undefined || datos === null) return;
        try { await almacen.poner(ruta, { v: VERSION, at: ahora(), datos }); claves.add(ruta); } catch (_) { /* cuota o modo privado: sin copia */ }
      },
      async borrar() { try { await almacen.borrar(); } catch (_) { /* nada */ } claves.clear(); },
    };
  }

  // La primera lectura de una ruta en esta página devuelve la copia (si la hay) al momento y entrega la real cuando llega;
  // las siguientes, la real. `pedir(ruta)` hace la petición de verdad; `alReal(ruta, datos)` se llama cuando la real
  // llega después de haber servido la copia (para que quien pintó con ella se ponga al día) y `alFallo(ruta, error)` si no llega.
  // `alServir(ruta)`, al dar la copia: desde ahí se espera a la real.
  function lector({ cache, pedir, alServir, alReal, alFallo }) {
    const reales = new Map(); // ruta -> promesa de la petición ya lanzada (la precarga) hasta que se consume
    const servidas = new Set(); // rutas cuya primera lectura ya salió
    const pedirYGuardar = (ruta) => pedir(ruta).then(async (d) => { await cache.guardar(ruta, d); return d; });
    const lanzar = (ruta) => {
      let p = reales.get(ruta);
      if (!p) {
        p = pedirYGuardar(ruta);
        reales.set(ruta, p);
        p.catch(() => { if (reales.get(ruta) === p) reales.delete(ruta); }); // una que falló no se reutiliza (un 401 antes de entrar)
      }
      return p;
    };
    return {
      precargar: (ruta) => { if (guardable(ruta) && !servidas.has(ruta)) lanzar(ruta); },
      async leer(ruta, copia) {
        if (!guardable(ruta)) return pedir(ruta);
        const primera = !servidas.has(ruta);
        servidas.add(ruta);
        if (!primera) { const p = reales.get(ruta); reales.delete(ruta); return p || pedirYGuardar(ruta); }
        const real = lanzar(ruta);
        reales.delete(ruta);
        if (copia !== undefined) { // hay copia: se pinta ya, y la real llega detrás
          if (alServir) alServir(ruta);
          real.then((d) => { if (alReal) alReal(ruta, d); }, (e) => { if (alFallo) alFallo(ruta, e); });
          return copia;
        }
        return real;
      },
      // Para repintar con lo real sin pedirlo otra vez (la precarga ya lo trajo): la siguiente lectura de `ruta` lo devuelve.
      dejar(ruta, datos) { servidas.add(ruta); reales.set(ruta, Promise.resolve(datos)); },
    };
  }

  const API = { VERSION, VIDA_MS, RUTAS, admitir, guardable, almacenMemoria, almacenIDB, crear, lector };
  root.SBN_CACHE = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
