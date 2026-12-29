// Servir una web publicada: una consulta a D1 (decide qué se ve, así una retirada vale al momento) y, como
// mucho, una lectura de R2. La caché guarda solo los bytes, que no cambian: la clave lleva la versión.
import { claveDe } from "./limpieza.js";
import { pagina } from "./paginas.js";
import { extension, TIPOS } from "./reglas.js";
import { filas } from "./util.js";

const SEGURIDAD = {
  "x-content-type-options": "nosniff", "referrer-policy": "strict-origin-when-cross-origin",
  "strict-transport-security": "max-age=31536000", "origin-agent-cluster": "?1",
};

const aviso = (status, titulo, texto) => {
  const r = pagina(titulo, `<p>${texto}</p><p><a href="/_sb/denunciar">Denunciar esta dirección</a></p>`, status);
  if (status === 503) r.headers.set("retry-after", "3600");
  return r;
};

// La ruta pedida como está en el manifiesto, o null si trae trucos (`%2f`, `%2e%2e`, `\`…).
export function rutaPedida(pathname) {
  const partes = [];
  for (const p of pathname.slice(1).split("/")) {
    let d;
    try { d = decodeURIComponent(p); } catch { return null; }
    if (d === "." || d === ".." || /[\\/\u0000-\u001f\u007f]/.test(d)) return null;
    partes.push(d);
  }
  return partes.join("/");
}

function trozo(cabecera, bytes) {
  const m = /^bytes=(\d*)-(\d*)$/.exec(cabecera || "");
  if (!m || (!m[1] && !m[2])) return null; // sin rango, o varios: la respuesta entera
  const desde = m[1] ? Number(m[1]) : Math.max(0, bytes - Number(m[2]));
  const hasta = m[1] && m[2] ? Math.min(Number(m[2]), bytes - 1) : bytes - 1;
  return desde <= hasta && desde < bytes ? { desde, hasta } : "fuera";
}

export async function visitar(request, env, ctx, url, nombre, api) {
  if (!["GET", "HEAD"].includes(request.method)) return new Response(null, { status: 405, headers: { allow: "GET, HEAD" } });
  // Un service worker seguiría sirviendo la web en el navegador de la visita después de retirarla.
  if (request.headers.has("service-worker")) return new Response(null, { status: 403, headers: SEGURIDAD });
  if (url.pathname === "/_sb/denunciar") return Response.redirect(`${api}/denunciar?url=${encodeURIComponent(`${url.protocol}//${url.host}/`)}`, 302);
  const no = () => aviso(404, "No hay nada aquí", "Esta página no existe.");
  const ruta = /^[a-z0-9-]{3,40}$/.test(nombre) ? rutaPedida(url.pathname) : null;
  if (ruta === null) return no();
  const carpeta = !ruta || ruta.endsWith("/");
  const quiero = carpeta ? [`${ruta}index.html`] : [ruta, `${ruta}.html`, `${ruta}/index.html`];
  const todas = [...quiero, "404.html"];
  const encontradas = await filas(env.DB,
    `SELECT s.estado, s.version, f.ruta, f.i, f.bytes, f.sha256, (SELECT valor FROM ajustes WHERE clave = 'corte') AS corte
     FROM sitios s LEFT JOIN ficheros f ON f.version = s.version AND f.ruta IN (${todas.map(() => "?").join(", ")}) WHERE s.nombre = ?`,
    ...todas, nombre);
  const s = encontradas[0];
  if (s?.corte === "1") return aviso(503, "Servicio parado", "Las webs publicadas están paradas por ahora.");
  if (s?.estado === "retirada") return aviso(410, "Web retirada", "Esta web se ha retirado.");
  if (!s?.version || s.estado !== "activa") return no();
  let f = null, status = 200;
  for (const q of quiero) if ((f = encontradas.find((x) => x.ruta === q))) break;
  if (f && !carpeta && f.ruta === `${ruta}/index.html`) {
    return new Response(null, { status: 301, headers: { ...SEGURIDAD, location: `${url.pathname}/${url.search}`, "cache-control": "no-cache" } });
  }
  if (!f) {
    if (!(f = encontradas.find((x) => x.ruta === "404.html"))) return no();
    status = 404;
  }

  const etag = `"${f.sha256}"`;
  const h = new Headers({ ...SEGURIDAD, "content-type": TIPOS[extension(f.ruta)], "cache-control": "no-cache", etag, "x-version": s.version, "accept-ranges": "bytes" });
  if (status === 200 && request.headers.get("if-none-match")?.replace(/^W\//, "") === etag) return new Response(null, { status: 304, headers: h });
  const rango = status === 200 && request.method === "GET" ? trozo(request.headers.get("range"), f.bytes) : null;
  if (rango === "fuera") return new Response(null, { status: 416, headers: { ...SEGURIDAD, "content-range": `bytes */${f.bytes}` } });
  h.set("content-length", String(rango ? rango.hasta - rango.desde + 1 : f.bytes));
  if (rango) h.set("content-range", `bytes ${rango.desde}-${rango.hasta}/${f.bytes}`);
  if (request.method === "HEAD") return new Response(null, { status, headers: h });

  const clave = claveDe(s.version, f.i);
  if (rango) {
    const o = await env.WEBS.get(clave, { range: { offset: rango.desde, length: rango.hasta - rango.desde + 1 } });
    return o ? new Response(o.body, { status: 206, headers: h }) : no();
  }
  const enCache = new Request(`https://cache.interno/${clave}`);
  const guardado = await caches.default.match(enCache);
  if (guardado) return new Response(guardado.body, { status, headers: h });
  const o = await env.WEBS.get(clave);
  if (!o) return no();
  const [a, b] = o.body.tee();
  ctx.waitUntil(caches.default.put(enCache, new Response(b, { headers: { "cache-control": "max-age=86400", "content-length": String(f.bytes) } })));
  return new Response(a, { status, headers: h });
}
