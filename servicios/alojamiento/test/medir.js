// Operaciones medidas por visita y por publicación en el simulador, y la factura mensual que sale de ellas.
// Precios de la documentación de Cloudflare del 29-12-2026 (USD). Uso: npm run medir
import { entorno } from "./entorno.js";

const e = await entorno({}, { script: "test/medir-worker.js" });
// Una web pequeña de las de prueba: portada, estilo, guion e imágenes. 600 KB en total.
const foto = (n) => "x".repeat(n * 1024);
const ficheros = { "index.html": "<h1>Panadería Luna</h1>".padEnd(8 * 1024, " "), "estilo.css": foto(20), "guion.js": foto(40),
  "logo.svg": foto(4), "a.jpg": foto(130), "b.jpg": foto(130), "c.jpg": foto(130), "d.jpg": foto(130) };
const bytes = Object.values(ficheros).reduce((s, c) => s + Buffer.byteLength(c), 0);
await e.publicar(await e.instalacion(), "panaderia-luna", ficheros);

const rutas = ["/", ...Object.keys(ficheros).filter((r) => r !== "index.html").map((r) => `/${r}`)];
const cero = () => ({ peticiones: 0, d1: 0, filasLeidas: 0, filasEscritas: 0, r2A: 0, r2B: 0 });
const visita = async (etags) => {
  const t = cero();
  for (const ruta of rutas) {
    const r = await e.pedir("panaderia-luna", ruta, etags ? { headers: { "if-none-match": etags[ruta] } } : {});
    await r.arrayBuffer();
    if (etags === undefined) cabeceras[ruta] = r.headers.get("etag");
    t.peticiones++;
    for (const [k, v] of Object.entries(JSON.parse(r.headers.get("x-medida")))) t[k] += v;
  }
  return t;
};
const cabeceras = {};
const fria = await visita(), caliente = await visita(), repetida = await visita(cabeceras);
console.log(`Web de prueba: ${rutas.length} ficheros, ${(bytes / 1024).toFixed(0)} KB\n`);
console.table({ "primera visita (caché vacía)": fria, "visita nueva (caché llena)": caliente, "quien repite (304)": repetida });

// Peor caso para R2: ningún acierto de caché (cada centro de datos tiene la suya).
const VISITAS = 2000;
console.log(`\nFactura mensual con ${VISITAS} visitas por web, 3 versiones guardadas y sin ningún acierto de caché (USD):`);
const sobre = (n, incluido, porMillon) => (Math.max(0, n - incluido) / 1e6) * porMillon;
const filas = {};
for (const webs of [100, 1000, 3000]) {
  const v = webs * VISITAS, pet = v * fria.peticiones, gb = (webs * 3 * bytes) / 1e9, publicaciones = webs * 8 * rutas.length;
  const c = {
    "peticiones (M)": +(pet / 1e6).toFixed(1),
    plan: 5,
    "peticiones extra": sobre(pet, 10e6, 0.3),
    "CPU extra (supuesto 3 ms)": sobre(pet * 3, 30e6, 0.02),
    "R2 lecturas": sobre(v * fria.r2B, 10e6, 0.36),
    "R2 escrituras": sobre(publicaciones, 1e6, 4.5),
    "R2 espacio": Math.max(0, gb - 10) * 0.0185,
    "D1": sobre(v * fria.filasLeidas, 25e9, 0.001),
  };
  c.total = Object.entries(c).filter(([k]) => k !== "peticiones (M)").reduce((s, [, x]) => s + x, 0);
  filas[`${webs} webs`] = Object.fromEntries(Object.entries(c).map(([k, x]) => [k, +x.toFixed(2)]));
}
console.table(filas);
await e.cerrar();
