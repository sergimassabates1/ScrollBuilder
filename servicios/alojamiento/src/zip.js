// Un ZIP sin comprimir, fichero a fichero: el tamaño se sabe antes y en memoria solo hay uno.
const TABLA = new Uint32Array(256).map((_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
  return n;
});
export function crc32(b) {
  let c = 0xffffffff;
  for (let i = 0; i < b.length; i++) c = TABLA[(c ^ b[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

const enc = new TextEncoder();
function bloque(campos, nombre) {
  const b = new Uint8Array(campos.reduce((n, [t]) => n + t, 0) + nombre.length), v = new DataView(b.buffer);
  let p = 0;
  for (const [t, x] of campos) { if (t === 2) v.setUint16(p, x, true); else v.setUint32(p, x, true); p += t; }
  b.set(nombre, p);
  return b;
}
// Bit 11: nombres en UTF-8. Fecha fija (1-1-1980): la de publicación ya va en la versión.
const comun = (crc, bytes, nombre) => [[2, 20], [2, 0x800], [2, 0], [2, 0], [2, 33], [4, crc], [4, bytes], [4, bytes], [2, nombre.length], [2, 0]];

// `ficheros`: [{ruta, bytes, leer: () => Promise<Uint8Array>}]
export function zip(ficheros) {
  const nombres = ficheros.map((f) => enc.encode(f.ruta));
  const largo = ficheros.reduce((n, f, i) => n + 30 + 46 + 2 * nombres[i].length + f.bytes, 22);
  const central = [];
  let i = 0, posicion = 0;
  const cuerpo = new ReadableStream({
    async pull(c) {
      if (i < ficheros.length) {
        const datos = await ficheros[i].leer(), nombre = nombres[i++], crc = crc32(datos);
        const local = bloque([[4, 0x04034b50], ...comun(crc, datos.length, nombre)], nombre);
        central.push(bloque([[4, 0x02014b50], [2, 20], ...comun(crc, datos.length, nombre), [2, 0], [2, 0], [2, 0], [4, 0], [4, posicion]], nombre));
        posicion += local.length + datos.length;
        c.enqueue(local);
        if (datos.length) c.enqueue(datos);
        return;
      }
      for (const x of central) c.enqueue(x);
      const tam = central.reduce((n, x) => n + x.length, 0);
      c.enqueue(bloque([[4, 0x06054b50], [2, 0], [2, 0], [2, central.length], [2, central.length], [4, tam], [4, posicion], [2, 0]], new Uint8Array()));
      c.close();
    },
  });
  // Con FixedLengthStream la respuesta lleva Content-Length: una descarga cortada se nota.
  const { readable, writable } = new FixedLengthStream(largo);
  cuerpo.pipeTo(writable).catch((e) => console.error("zip", e?.message));
  return readable;
}
