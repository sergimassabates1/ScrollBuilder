// Mismas piezas que el servicio de cuentas (azar, hash de secretos, topes por red), copiadas para que
// este servicio se despliegue solo.
const enc = new TextEncoder();
export const b64url = (b) => btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
export const azar = (n = 32) => b64url(crypto.getRandomValues(new Uint8Array(n)));
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
export const sha = async (t) => hex(await crypto.subtle.digest("SHA-256", enc.encode(t)));
export const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export async function iguales(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || !b) return false;
  const [x, y] = await Promise.all([sha(a), sha(b)]);
  let r = 0;
  for (let i = 0; i < x.length; i++) r |= x.charCodeAt(i) ^ y.charCodeAt(i);
  return r === 0;
}

async function hmac(clave, t) {
  if (!clave) throw new Error("falta PIMIENTA");
  const k = await crypto.subtle.importKey("raw", enc.encode(clave), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", k, enc.encode(t)));
}

// IPv6 por /64: una casa o un servidor suele tener la /64 entera.
export function redDe(request) {
  const ip = request.headers.get("cf-connecting-ip") || "?";
  if (!ip.includes(":")) return ip;
  const [a, b = ""] = ip.toLowerCase().split("::");
  const izq = a ? a.split(":") : [], der = b ? b.split(":") : [];
  const todo = ip.includes("::") ? [...izq, ...Array(Math.max(0, 8 - izq.length - der.length)).fill("0"), ...der] : izq;
  return todo.slice(0, 4).map((x) => x.replace(/^0+(?=.)/, "")).join(":");
}

export const fila = (db, sql, ...a) => db.prepare(sql).bind(...a).first();
export const filas = async (db, sql, ...a) => (await db.prepare(sql).bind(...a).all()).results;
export const correr = (db, sql, ...a) => db.prepare(sql).bind(...a).run();

export const DIA_MS = 86400_000;

// ¿Cabe otro intento hoy? Lo cuenta solo si cabe: el contador no pasa del tope. El dato (una red, una
// instalación) no se guarda, solo su HMAC.
export async function cabe(env, tipo, dato, tope, ahora) {
  const clave = await hmac(env.PIMIENTA, `${tipo}:${dato}`);
  const v = Math.floor(ahora / DIA_MS);
  const r = await fila(env.DB, "INSERT INTO limites (clave, ventana, n, hasta) VALUES (?, ?, 1, ?) ON CONFLICT (clave, ventana) DO UPDATE SET n = n + 1 WHERE n < ? RETURNING n", clave, v, (v + 1) * DIA_MS, tope);
  return Boolean(r);
}

export class Fallo extends Error {
  constructor(status, codigo, mas = {}) { super(codigo); this.status = status; this.codigo = codigo; this.mas = mas; }
}
