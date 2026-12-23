"use strict";
// AudioWorklet del texto en vivo por conexión continua. Corre en el hilo de audio: recoge lo que oye el
// micro, lo lleva a 16 kHz (filtro paso bajo y una muestra de cada 2,7-3) y lo entrega a la página en
// trozos de `lote` muestras (por defecto 1600 = 100 ms) como enteros de 16 bits, que la web manda tal cual al núcleo.
// Con el MediaRecorder cada trozo tarda ~300 ms en salir y el núcleo tiene que decodificarlo; así salen cada 100 ms y
// ya son PCM. El audio que se guarda en el móvil sigue siendo el del MediaRecorder: esto solo es el camino rápido del
// texto en vivo. «vaciar» entrega lo que quede (menos de un lote) y avisa con `fin`.
class SbnPcm extends AudioWorkletProcessor {
  constructor(opciones) {
    super();
    const o = (opciones && opciones.processorOptions) || {};
    this.lote = o.lote || 1600;
    this.salida = new Int16Array(this.lote);
    this.k = 0;
    this.fase = 0;
    // Filtro paso bajo antes de quedarse con 1 de cada 2,7-3 muestras (sinc con ventana de Hamming, 7,2 kHz de corte): sin
    // él, lo que pasa de 8 kHz se pliega sobre la voz, y el oído lo nota. A 16 kHz no hace falta.
    this.n = sampleRate > 16000 ? 81 : 1;
    this.taps = new Float32Array(this.n);
    if (this.n > 1) {
      const fc = 7200 / sampleRate, m = (this.n - 1) / 2;
      let suma = 0;
      for (let i = 0; i < this.n; i++) {
        const x = i - m;
        const sinc = x === 0 ? 2 * fc : Math.sin(2 * Math.PI * fc * x) / (Math.PI * x);
        this.taps[i] = sinc * (0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (this.n - 1)));
        suma += this.taps[i];
      }
      for (let i = 0; i < this.n; i++) this.taps[i] /= suma;
    } else this.taps[0] = 1;
    this.hist = new Float32Array(this.n); // las últimas `n` muestras, en círculo
    this.pos = 0;
    this.port.onmessage = (ev) => { if (ev.data === "vaciar") this.entregar(true); };
  }
  entregar(fin) {
    const buf = this.salida.slice(0, this.k).buffer;
    this.k = 0;
    this.port.postMessage({ pcm: buf, fin }, [buf]);
  }
  process(entradas) {
    const canal = entradas[0] && entradas[0][0];
    if (!canal) return true;
    const n = this.n, hist = this.hist, taps = this.taps;
    for (let i = 0; i < canal.length; i++) {
      hist[this.pos] = canal[i];
      this.pos = this.pos + 1 === n ? 0 : this.pos + 1;
      this.fase += 16000;
      if (this.fase >= sampleRate) {
        this.fase -= sampleRate;
        // La salida es el producto del filtro con las `n` últimas muestras (la más antigua está en `this.pos`).
        let acc = 0, j = this.pos;
        for (let t = 0; t < n; t++) { acc += taps[t] * hist[j]; j = j + 1 === n ? 0 : j + 1; }
        const v = acc > 1 ? 1 : acc < -1 ? -1 : acc;
        this.salida[this.k++] = v < 0 ? v * 32768 : v * 32767;
        if (this.k === this.lote) this.entregar(false);
      }
    }
    return true;
  }
}
registerProcessor("sbn-pcm", SbnPcm);
