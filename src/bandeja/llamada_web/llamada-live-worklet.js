"use strict";
// AudioWorklet de la llamada con Gemini Live: recibe el micro a la frecuencia del contexto,
// lo pasa a mono, lo remuestrea a 16 kHz y devuelve trozos PCM 16 bits little-endian de ~40 ms.
// La lógica de la web (llamada-live.js) los convierte a base64 y los manda a Gemini.
class Pcm16k extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.buf = new Float32Array(0);
    this.pos = 0;
    this.out = new Int16Array(640); // 40 ms a 16 kHz
    this.n = 0;
  }

  _agregar(src) {
    const nuevo = new Float32Array(this.buf.length + src.length);
    nuevo.set(this.buf, 0);
    nuevo.set(src, this.buf.length);
    this.buf = nuevo;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input.length || !input[0]) return true;
    const canales = input.length;
    const n = input[0].length;
    const src = new Float32Array(n);
    for (let c = 0; c < canales; c++) {
      const ch = input[c];
      for (let i = 0; i < n; i++) src[i] += ch[i];
    }
    if (canales > 1) for (let i = 0; i < n; i++) src[i] /= canales;
    this._agregar(src);

    while (this.pos + 1 < this.buf.length) {
      const i0 = Math.floor(this.pos);
      const f = this.pos - i0;
      let v = this.buf[i0] * (1 - f) + this.buf[i0 + 1] * f;
      if (v > 1) v = 1;
      else if (v < -1) v = -1;
      this.out[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      this.pos += this.ratio;
      if (this.n >= this.out.length) {
        const copia = this.out.slice(0, this.n);
        this.port.postMessage(copia.buffer, [copia.buffer]);
        this.n = 0;
      }
    }
    // Nunca más de lo que hay: si `pos` pasó del final, la fase sobrante cuenta en el bloque siguiente.
    const quitar = Math.min(Math.floor(this.pos), this.buf.length);
    if (quitar > 0) {
      this.buf = this.buf.slice(quitar);
      this.pos -= quitar;
    }
    return true;
  }
}

registerProcessor("pcm16k", Pcm16k);
