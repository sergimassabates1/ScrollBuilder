// El Worker en el simulador de Cloudflare (workerd, D1 y R2 de miniflare), sin cuenta ni red. Datos inventados.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";
import { convertV4MiniflareOptions, Miniflare } from "miniflare";

const raiz = fileURLToPath(new URL("..", import.meta.url));
export const ADMIN = "clave-de-prueba-del-panel-0123456789";
export const sha = (b) => createHash("sha256").update(b).digest("hex");

export const TITULAR = { TITULAR_NOMBRE: "Titular de Ejemplo", TITULAR_NIF: "00000000T", TITULAR_DOMICILIO: "Calle de Ejemplo 1", TITULAR_CORREO: "titular@example.com" };
export const PIE = /\n<div data-sb-pie [^]*<\/div>$/;

export async function crearEsquema(db) {
  const sql = readFileSync(`${raiz}/schema.sql`, "utf8").replace(/--.*$/gm, "");
  for (const s of sql.split(/;\s*$/m).filter((x) => x.trim())) await db.prepare(s).run();
}

// Un solo fichero, como lo sube wrangler.
const empaquetar = async (script) => (await build({ entryPoints: [`${raiz}/${script}`], bundle: true, format: "esm", write: false })).outputFiles[0].text;

export async function entorno(vars = {}, { script = "src/index.js", ...mas } = {}) {
  const mf = new Miniflare(convertV4MiniflareOptions({
    modules: true, script: await empaquetar(script),
    compatibilityDate: "2026-12-01", d1Databases: { DB: "pruebas" }, r2Buckets: { WEBS: "pruebas" },
    bindings: { DOMINIO: "sitios.test", ADMIN, PIMIENTA: "pimienta-de-prueba", REGISTRO: "abierto", ABUSO_CORREO: "denuncias@example.com", ORDENES_CORREO: "ordenes@example.com", ...TITULAR, ...vars },
    ...mas,
  }));
  const db = await mf.getD1Database("DB"), r2 = await mf.getR2Bucket("WEBS");
  await crearEsquema(db);

  const pedir = (host, ruta, opciones = {}) => mf.dispatchFetch(`http://${host}.sitios.test${ruta}`, { redirect: "manual", ...opciones });
  const api = async (credencial, metodo, ruta, cuerpo, cabeceras = {}) => {
    const esJson = cuerpo !== undefined && !(cuerpo instanceof Uint8Array);
    const r = await pedir("api", ruta, {
      method: metodo, body: esJson ? JSON.stringify(cuerpo) : cuerpo,
      headers: { ...(credencial && { authorization: `Bearer ${credencial}` }), ...cabeceras },
    });
    const texto = await r.text();
    let datos = texto;
    try { datos = JSON.parse(texto); } catch { /* fichero o HTML */ }
    return { status: r.status, datos };
  };
  let n = 0;
  const instalacion = async ({ aceptar = true } = {}) => {
    const r = await api(null, "POST", "/v1/instalaciones", {}, { "cf-connecting-ip": `192.0.2.${++n}` });
    if (r.status !== 201) throw new Error(`alta: ${r.status} ${JSON.stringify(r.datos)}`);
    if (aceptar) {
      const { datos } = await api(null, "GET", "/v1/condiciones");
      await api(r.datos.credencial, "POST", "/v1/instalacion/aceptacion", { version: datos.version, mayor_de_edad: true });
    }
    return r.datos.credencial;
  };
  const manifiesto = (ficheros) => ({ ficheros: Object.entries(ficheros).map(([ruta, c]) => ({ ruta, bytes: Buffer.byteLength(c), sha256: sha(c) })) });
  // Publica una web entera y devuelve la versión; falla si cualquier paso no sale.
  const publicar = async (cred, nombre, ficheros) => {
    const b = await api(cred, "POST", `/v1/sitios/${nombre}/versiones`, manifiesto(ficheros));
    if (b.status !== 201) throw new Error(`borrador: ${b.status} ${JSON.stringify(b.datos)}`);
    for (const { i, ruta } of b.datos.subir) {
      const r = await api(cred, "PUT", `/v1/sitios/${nombre}/versiones/${b.datos.version}/ficheros/${i}`, new Uint8Array(Buffer.from(ficheros[ruta])));
      if (r.status !== 200) throw new Error(`subir ${ruta}: ${r.status} ${JSON.stringify(r.datos)}`);
    }
    const r = await api(cred, "POST", `/v1/sitios/${nombre}/versiones/${b.datos.version}/publicar`);
    if (r.status !== 200) throw new Error(`publicar: ${r.status} ${JSON.stringify(r.datos)}`);
    return b.datos.version;
  };
  const formulario = async (ruta, campos, cabeceras = {}) => {
    const r = await pedir("api", ruta, { method: "POST", body: new URLSearchParams(campos).toString(), headers: { "content-type": "application/x-www-form-urlencoded", ...cabeceras } });
    return { status: r.status, texto: await r.text() };
  };
  const panel = (campos) => formulario("/admin", { clave: ADMIN, ...campos });
  const objetos = async () => (await r2.list()).objects.length;
  const web = async (nombre, ruta = "/", opciones) => {
    const r = await pedir(nombre, ruta, opciones);
    const entero = await r.text();
    return { status: r.status, headers: r.headers, texto: entero.replace(PIE, ""), entero };
  };
  return { mf, db, r2, pedir, api, instalacion, manifiesto, publicar, formulario, panel, objetos, web, cerrar: () => mf.dispose() };
}
