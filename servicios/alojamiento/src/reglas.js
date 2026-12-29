// Qué se admite publicar. Todo lo que no está aquí, no sale.
import { Fallo } from "./util.js";

const MB = 1024 * 1024;
export const topes = (env) => {
  const n = (v, d) => (Number(v) > 0 ? Number(v) : d);
  return {
    ficheros: n(env.MAX_FICHEROS, 500),
    bytesFichero: n(env.MAX_FICHERO, 10 * MB),
    bytesSitio: n(env.MAX_SITIO, 25 * MB),
    sitios: n(env.MAX_SITIOS, 5),
    publicacionesDia: n(env.PUBLICACIONES_DIA, 30),
    versiones: n(env.VERSIONES, 3),
    bytesTotal: n(env.TOPE_TOTAL, 9000 * MB), // de todo el servicio: bajo los 10 GB gratis de R2
  };
};

export const TIPOS = {
  html: "text/html; charset=utf-8", htm: "text/html; charset=utf-8", css: "text/css; charset=utf-8",
  js: "text/javascript; charset=utf-8", mjs: "text/javascript; charset=utf-8", json: "application/json",
  webmanifest: "application/manifest+json", txt: "text/plain; charset=utf-8", md: "text/plain; charset=utf-8",
  csv: "text/csv; charset=utf-8", xml: "application/xml", svg: "image/svg+xml", png: "image/png",
  jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif", webp: "image/webp", avif: "image/avif",
  ico: "image/x-icon", woff: "font/woff", woff2: "font/woff2", ttf: "font/ttf", otf: "font/otf",
  mp3: "audio/mpeg", ogg: "audio/ogg", wav: "audio/wav", mp4: "video/mp4", webm: "video/webm",
  pdf: "application/pdf", wasm: "application/wasm",
};
export const extension = (ruta) => ruta.slice(ruta.lastIndexOf(".") + 1).toLowerCase();

// Programas y comprimidos con nombre cambiado: Windows (MZ), Linux (ELF) y ZIP (también APK y JAR).
export const esPrograma = (b) =>
  (b[0] === 0x4d && b[1] === 0x5a) || (b[0] === 0x7f && b[1] === 0x45 && b[2] === 0x4c && b[3] === 0x46) || (b[0] === 0x50 && b[1] === 0x4b && b[2] === 3 && b[3] === 4);

// Nada de `..`, rutas absolutas, `\`, ocultos (.env, .git), caracteres de control ni formas Unicode distintas.
export function rutaValida(r) {
  if (typeof r !== "string" || !r || r.length > 200 || r !== r.normalize("NFC") || /[\\\u0000-\u001f\u007f]/.test(r)) return false;
  const partes = r.split("/");
  return partes.length <= 12 && partes.every((p) => p && !p.startsWith(".") && p.length <= 100) && partes[0] !== "_sb";
}

const RESERVADOS = new Set(("api www app apps mail smtp imap pop ftp ns ns1 ns2 cdn static assets account accounts cuenta cuentas " +
  "help ayuda abuse abuso denuncia security seguridad status blog billing pago pagos pay checkout root postmaster webmaster localhost test").split(" "));
// Se miran dentro del nombre: marcas, bancos y lo que usa una web falsa para hacerse pasar por nosotros.
const VETADOS = ["scrollbuilder", "paypal", "google", "appleid", "apple-id", "icloud", "microsoft", "office365", "amazon", "facebook", "instagram",
  "whatsapp", "netflix", "cloudflare", "anthropic", "banco", "bank", "santander", "bbva", "caixa", "sabadell", "abanca", "kutxa", "unicaja",
  "bizum", "revolut", "binance", "coinbase", "metamask", "hacienda", "agenciatributaria", "seguridadsocial", "movistar", "vodafone",
  "wallapop", "vinted", "login", "signin", "admin", "soporte", "support", "verify", "secure"];
// Cortos: solo como palabra entera (`correos-envio` no, `recorreos` sí).
const PALABRAS = new Set(["apple", "aeat", "dgt", "correos", "dhl", "seur", "zara", "ing"]);
export function nombreValido(n) {
  return /^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$/.test(n) && !n.includes("--") && !RESERVADOS.has(n) &&
    !VETADOS.some((m) => n.includes(m)) && !n.split("-").some((p) => PALABRAS.has(p));
}

export function manifiesto(env, entrada) {
  const t = topes(env), lista = entrada?.ficheros;
  if (!Array.isArray(lista) || !lista.length) throw new Fallo(422, "sin_ficheros");
  if (lista.length > t.ficheros) throw new Fallo(422, "demasiados_ficheros", { tope: t.ficheros });
  const vistas = new Set();
  let total = 0;
  const limpio = lista.map((f) => {
    const ruta = f?.ruta;
    if (!rutaValida(ruta) || vistas.has(ruta)) throw new Fallo(422, "ruta", { ruta: String(ruta).slice(0, 200) });
    if (!ruta.includes(".") || !Object.hasOwn(TIPOS, extension(ruta))) throw new Fallo(422, "tipo", { ruta });
    if (!Number.isInteger(f.bytes) || f.bytes < 0 || f.bytes > t.bytesFichero) throw new Fallo(422, "fichero_grande", { ruta, tope: t.bytesFichero });
    if (!/^[0-9a-f]{64}$/.test(f.sha256)) throw new Fallo(422, "huella", { ruta });
    vistas.add(ruta);
    total += f.bytes;
    return { ruta, bytes: f.bytes, sha256: f.sha256 };
  });
  if (!vistas.has("index.html")) throw new Fallo(422, "sin_portada");
  if (total > t.bytesSitio) throw new Fallo(422, "web_grande", { tope: t.bytesSitio });
  return { ficheros: limpio, bytes: total };
}
