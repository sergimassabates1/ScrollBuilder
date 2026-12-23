"use strict";
// Graba con el micrófono de este dispositivo (un móvil o un ordenador) y lo manda a la Bandeja según sale, en PCM de 16 kHz
// (`voz-pcm.js`). Cada trozo dice desde qué muestra empieza: si se corta la conexión, se queda aquí y se reintenta, y el servidor
// no escribe dos veces lo que ya tenía. Sin DOM: la vista (`reunion.js`) lee el estado y pinta.
(function (root) {
  const HZ = 16000, LOTE = 1600, MIN = HZ, MAX = HZ * 10, PLAZO = 20000; // cada envío, de 1 a 10 s de audio
  const dormir = (ms) => new Promise((ok) => setTimeout(ok, ms));

  /* La cola de lo grabado y aún no confirmado. `base` es la muestra por la que va el servidor. */
  function crearCola() {
    const c = { base: 0, trozos: [], n: 0 };
    return {
      get pendientes() { return c.n; },
      get base() { return c.base; },
      meter(x) { if (x.length) { c.trozos.push(x); c.n += x.length; } },
      sacar(max) { // copia, no quita: lo quita `confirmar`
        const largo = Math.min(max, c.n), out = new Int16Array(largo);
        let k = 0;
        for (const t of c.trozos) { if (k >= largo) break; const y = t.subarray(0, largo - k); out.set(y, k); k += y.length; }
        return out;
      },
      confirmar(total) { // el servidor ya tiene hasta `total`
        let sobra = Math.min(Math.max(0, total - c.base), c.n);
        c.base += sobra; c.n -= sobra;
        while (sobra > 0) {
          const t = c.trozos[0];
          if (t.length <= sobra) { c.trozos.shift(); sobra -= t.length; } else { c.trozos[0] = t.subarray(sobra); sobra = 0; }
        }
      },
    };
  }

  const posible = () => !!(root.navigator && navigator.mediaDevices && navigator.mediaDevices.getUserMedia && root.AudioWorkletNode && root.AudioContext);

  /* `d`: {api, empezar() -> Promise<id>, alCambiar()}. `empezar` crea la reunión cuando el micrófono ya tiene permiso. */
  async function grabar(d) {
    const g = { id: "", nivel: 0, corte: false, aviso: "", cerrando: false, fin: "", get atraso() { return cola.pendientes / HZ; },
      get segundos() { return muestras / HZ; }, // audio de verdad, no tiempo de reloj
      get hueco() { return vivo && t0 ? Math.max(0, (Date.now() - t0) / 1000 - muestras / HZ) : 0; }, // lo que el sistema no dejó grabar
      get despierta() { return !!pantalla; } };
    const cola = crearCola();
    let muestras = 0, t0 = 0;
    let vivo = true, pantalla = null, vaciado = null;
    const Ctx = root.AudioContext;
    const ctx = new Ctx();
    let flujo = null;
    const soltar = () => {
      vivo = false;
      document.removeEventListener("visibilitychange", alVolver);
      if (flujo) flujo.getTracks().forEach((t) => t.stop());
      ctx.close().catch(() => null);
      if (pantalla) pantalla.release().catch(() => null);
      pantalla = null;
    };
    async function pedirPantalla() { // con la pantalla apagada muchos móviles cortan el micrófono
      if (!navigator.wakeLock || pantalla || document.visibilityState !== "visible") return;
      try {
        const w = await navigator.wakeLock.request("screen");
        if (!vivo) { w.release().catch(() => null); return; }
        pantalla = w;
        w.addEventListener("release", () => { pantalla = null; });
      } catch (_) { /* sin permiso o sin batería: se avisa en pantalla */ }
    }
    function alVolver() {
      if (document.visibilityState !== "visible" || !vivo) return;
      if (ctx.state !== "running") ctx.resume().catch(() => null);
      pedirPantalla();
    }
    try {
      // Una sala: sin cancelar el eco ni el ruido, que se comen a quien está lejos.
      flujo = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true } });
      if (ctx.state !== "running") await ctx.resume();
      await ctx.audioWorklet.addModule("/static/voz-pcm.js");
      g.id = await d.empezar();
    } catch (e) { soltar(); throw e; }

    const nodo = new AudioWorkletNode(ctx, "sbn-pcm", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], processorOptions: { lote: LOTE } });
    const mudo = ctx.createGain();
    mudo.gain.value = 0;
    nodo.port.onmessage = (ev) => {
      const x = new Int16Array(ev.data.pcm);
      if (x.length) {
        let s = 0;
        for (let i = 0; i < x.length; i += 4) s += x[i] * x[i];
        g.nivel = Math.min(1, Math.sqrt(s / (x.length / 4)) / 32768 * 6);
        if (!t0) t0 = Date.now() - x.length / HZ * 1000;
        muestras += x.length;
        cola.meter(x);
        if (d.alSonar) d.alSonar(g.nivel);
      }
      if (ev.data.fin && vaciado) vaciado();
    };
    ctx.createMediaStreamSource(flujo).connect(nodo);
    nodo.connect(mudo); mudo.connect(ctx.destination);
    for (const t of flujo.getAudioTracks()) {
      const poner = (v) => () => { if (g.aviso !== v) { g.aviso = v; d.alCambiar(); } };
      t.addEventListener("mute", poner("El móvil ha callado el micrófono (¿una llamada u otra app?). Vuelve aquí para seguir."));
      t.addEventListener("unmute", poner(""));
      t.addEventListener("ended", poner("El sistema ha cortado el micrófono. Pulsa «Parar y guardar»: lo grabado está a salvo."));
    }
    document.addEventListener("visibilitychange", alVolver);
    pedirPantalla();

    const corte = (v) => { if (g.corte !== v) { g.corte = v; d.alCambiar(); } };
    // Un solo envío a la vez, en orden. Termina al vaciar la cola tras parar, o si el servidor ya cerró la reunión.
    // Con mala subida, trozos más cortos: uno que no cabe en el plazo no llegaría nunca por mucho que se repita.
    // Lo que no cupo una vez no se vuelve a probar: repetirlo gastaría más línea de la que ahorra.
    let largo = HZ * 5, techo = MAX;
    const envio = (async () => {
      for (;;) {
        if (!cola.pendientes) { if (g.cerrando) return; await dormir(200); continue; }
        if (!g.cerrando && cola.pendientes < HZ) { await dormir(200); continue; }
        const x = cola.sacar(largo), salio = Date.now();
        try {
          const r = await d.api(`/api/reunion/audio?id=${g.id}&desde=${cola.base}`, { metodo: "POST", bruto: new Blob([x.buffer], { type: "application/octet-stream" }), limiteMs: PLAZO, errorPropio: true });
          cola.confirmar(r.total);
          largo = Math.min(techo, largo * 2);
          corte(false);
        } catch (e) {
          const total = e && e.body && e.body.total;
          if (e && e.status === 409 && Number.isInteger(total) && total > cola.base) { cola.confirmar(total); continue; }
          if (e && [400, 404, 409, 410, 413].includes(e.status)) { g.fin = "cortada"; soltar(); d.alCambiar(); return; }
          corte(true);
          largo = Math.max(MIN, largo >> 1);
          if (Date.now() - salio >= PLAZO * 0.9) techo = largo; // no cupo en el plazo (sin red falla al momento)
          await dormir(3000);
        }
      }
    })();

    /* Suelta el micrófono al momento y espera a que llegue lo que falte. Devuelve false si el servidor ya la había cerrado. */
    g.parar = async () => {
      if (g.cerrando) return envio.then(() => !g.fin);
      if (vivo) {
        await Promise.race([new Promise((ok) => { vaciado = ok; nodo.port.postMessage("vaciar"); }), dormir(600)]);
        soltar();
      }
      g.cerrando = true;
      await envio;
      return !g.fin;
    };
    return g;
  }
  root.SBGRABADORA = { grabar, posible, crearCola };
  if (typeof module !== "undefined") module.exports = root.SBGRABADORA;
})(typeof window !== "undefined" ? window : globalThis);
