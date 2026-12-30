// La API que usa la app (contrato en el README). Cada instalación solo ve y toca lo suyo: toda consulta
// de un sitio va filtrada por su instalación.
import { claveDe, marcar, purgar, vaciar } from "./limpieza.js";
import { esPrograma, manifiesto, nombreValido, topes } from "./reglas.js";
import { completo, VERSION, vigentes } from "./textos.js";
import { azar, cabe, correr, Fallo, fila, filas, redDe, sha } from "./util.js";
import { zip } from "./zip.js";

const MANIFIESTO_MAX = 256 * 1024;
const RESPUESTA = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
export const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { ...RESPUESTA, "content-type": "application/json; charset=utf-8" } });

export async function cuerpo(request, tope) {
  if (Number(request.headers.get("content-length") || 0) > tope) throw new Fallo(413, "grande");
  const trozos = [];
  let n = 0;
  for await (const t of request.body ?? []) {
    if ((n += t.byteLength) > tope) throw new Fallo(413, "grande");
    trozos.push(t);
  }
  return new Uint8Array(await new Blob(trozos).arrayBuffer());
}

async function cuerpoJson(request, tope = 4096) {
  const b = await cuerpo(request, tope);
  try { return (b.length && JSON.parse(new TextDecoder().decode(b))) || {}; } catch { throw new Fallo(400, "json"); }
}

export const cortado = async (env) => (await fila(env.DB, "SELECT valor FROM ajustes WHERE clave = 'corte'"))?.valor === "1";

const credencialNueva = () => `sbp_${azar(32)}`;

async function alta(request, env, ahora) {
  const modo = env.REGISTRO || "invitacion";
  if (modo === "cerrado") throw new Fallo(403, "registro_cerrado");
  const d = await cuerpoJson(request);
  if (modo === "abierto") {
    if (!(await cabe(env, "alta", redDe(request), 3, ahora))) throw new Fallo(429, "demasiadas");
  } else {
    // Un solo uso: se gasta al borrarla.
    const r = await correr(env.DB, "DELETE FROM invitaciones WHERE hash = ? AND caduca > ?", await sha(String(d.invitacion || "")), ahora);
    if (!r.meta.changes) throw new Fallo(403, "invitacion");
  }
  const id = crypto.randomUUID(), credencial = credencialNueva();
  await correr(env.DB, "INSERT INTO instalaciones (id, hash, creada) VALUES (?, ?, ?)", id, await sha(credencial), ahora);
  return json({ instalacion: id, credencial, topes: topes(env) }, 201);
}

async function quien(request, env) {
  const m = /^Bearer (sbp_[\w-]{43})$/.exec(request.headers.get("authorization") || "");
  const i = m && (await fila(env.DB, "SELECT id, revocada FROM instalaciones WHERE hash = ?", await sha(m[1])));
  if (!i) throw new Fallo(401, "credencial");
  // Bloqueada: ya no cambia nada, pero puede leer el motivo y llevarse sus ficheros.
  if (i.revocada && request.method !== "GET") {
    // Con una retirada reservada, tampoco el bloqueo la delata.
    const callada = await fila(env.DB, "SELECT 1 AS x FROM sitios WHERE instalacion = ? AND estado = 'retirada' AND reserva > ?", i.id, Date.now());
    throw new Fallo(403, callada ? "no_disponible" : "instalacion_bloqueada");
  }
  return i.id;
}

// La autoridad prohíbe decir que se ha retirado (Reglamento 2021/784, art. 11.3).
const reservada = (s) => s.estado === "retirada" && s.reserva > Date.now();
const estadoVisible = (s) => (reservada(s) ? "no_disponible" : s.estado);

// Contenido terrorista o de abuso a menores retirado: no se vuelve a entregar, tampoco a quien lo subió.
export const retiradaPor = (env, nombre, donde) => fila(env.DB, `SELECT 1 AS x FROM decisiones d JOIN sitios s ON s.nombre = d.sitio
  WHERE s.nombre = ?1 AND s.estado = 'retirada' AND d.decision = 'retirada' AND (${donde})
  AND d.rowid > COALESCE((SELECT MAX(rowid) FROM decisiones WHERE sitio = ?1 AND decision = 'restaurada'), 0)`, nombre);
async function descargable(env, nombre) {
  if (await retiradaPor(env, nombre, "d.categoria IN ('terrorismo', 'menores')")) throw new Fallo(403, "no_disponible");
}

// Qué se le dice a quien publicó: qué se retiró, por qué, con qué base y cómo reclamar.
async function motivoDe(env, s) {
  if (s.estado !== "retirada" || reservada(s)) return undefined;
  // La que la retiró (la primera desde la última restauración): contestar después otras denuncias no la cambia.
  // Si ha llegado una orden de autoridad, la última: quien publicó tiene derecho a conocerla y recurrirla.
  const d = await fila(env.DB, `SELECT id AS referencia, categoria, alcance, origen, hechos, base, actuada AS fecha FROM decisiones WHERE sitio = ?1 AND decision = 'retirada'
    AND rowid > COALESCE((SELECT MAX(rowid) FROM decisiones WHERE sitio = ?1 AND decision = 'restaurada'), 0) ORDER BY origen != 'orden', CASE WHEN origen = 'orden' THEN -rowid ELSE rowid END LIMIT 1`, s.nombre);
  return { ...d, reclamar: env.ABUSO_CORREO || null, plazo_dias: 30 };
}

// Un nombre ajeno responde igual que uno que no existe: no se dice de quién es ni en qué estado está.
async function miSitio(env, yo, nombre) {
  const s = await fila(env.DB, "SELECT * FROM sitios WHERE nombre = ? AND instalacion = ?", nombre, yo);
  if (!s) throw new Fallo(404, "no_existe");
  return s;
}

const versionesDe = (env, nombre) =>
  filas(env.DB, "SELECT id AS version, bytes, publicada FROM versiones WHERE sitio = ? AND estado = 'lista' ORDER BY publicada DESC, rowid DESC", nombre);

// 18 años, condiciones y encargo, antes de publicar. Se acepta la versión vigente, no «la que haya».
async function aceptar(request, env, yo, ahora, direccion) {
  const d = await cuerpoJson(request);
  if (d.version !== VERSION || d.mayor_de_edad !== true) throw new Fallo(422, "aceptacion", vigentes(env, direccion("api")));
  await correr(env.DB, "INSERT OR IGNORE INTO aceptaciones (instalacion, version, fecha) VALUES (?, ?, ?)", yo, VERSION, ahora);
  return json({ aceptada: VERSION }, 201);
}

// Exportar la web de una vez.
async function comprimido(env, nombre, version) {
  const lista = await filas(env.DB, "SELECT f.i, f.ruta, f.bytes FROM ficheros f JOIN versiones v ON v.id = f.version WHERE v.id = ? AND v.sitio = ? AND v.estado = 'lista' ORDER BY f.i", version, nombre);
  if (!lista.length) throw new Fallo(404, "no_existe");
  const ficheros = lista.map((f) => ({ ruta: f.ruta, bytes: f.bytes, leer: async () => new Uint8Array(await (await env.WEBS.get(claveDe(version, f.i))).arrayBuffer()) }));
  return new Response(zip(ficheros), { headers: { ...RESPUESTA, "content-type": "application/zip", "content-disposition": `attachment; filename="${nombre}.zip"` } });
}

async function nuevaVersion(request, env, yo, nombre, ahora, direccion) {
  const t = topes(env);
  if (!nombreValido(nombre)) throw new Fallo(422, "nombre");
  if (await cortado(env)) throw new Fallo(503, "parado");
  if (!completo(env)) throw new Fallo(503, "sin_textos");
  if (!(await fila(env.DB, "SELECT 1 AS x FROM aceptaciones WHERE instalacion = ? AND version = ?", yo, VERSION))) throw new Fallo(403, "condiciones", vigentes(env, direccion("api")));
  const m = manifiesto(env, await cuerpoJson(request, MANIFIESTO_MAX));
  let s = await fila(env.DB, "SELECT instalacion, estado FROM sitios WHERE nombre = ?", nombre);
  if (s && s.instalacion !== yo) throw new Fallo(409, "nombre_ocupado");
  if (s?.estado === "retirada") throw new Fallo(403, (await fila(env.DB, "SELECT 1 AS x FROM sitios WHERE nombre = ? AND reserva > ?", nombre, ahora)) ? "no_disponible" : "retirada");
  if (!(await cabe(env, "publicar", yo, t.publicacionesDia, ahora))) throw new Fallo(429, "demasiadas_publicaciones", { tope: t.publicacionesDia });
  if (!s || s.estado === "borrada") {
    // La cuenta y el alta van en la misma sentencia: dos peticiones a la vez no pasan el tope.
    const r = await correr(env.DB,
      `INSERT INTO sitios (nombre, instalacion, creada) SELECT ?1, ?2, ?3
       WHERE EXISTS (SELECT 1 FROM instalaciones WHERE id = ?2 AND revocada IS NULL)
         AND (SELECT COUNT(*) FROM sitios WHERE instalacion = ?2 AND estado != 'borrada') < ?4
         AND (SELECT COUNT(*) FROM sitios WHERE instalacion = ?2 AND nombre != ?1) < ?5
       ON CONFLICT (nombre) DO UPDATE SET estado = 'activa', creada = ?3 WHERE sitios.instalacion = ?2 AND sitios.estado = 'borrada'`,
      nombre, yo, ahora, t.sitios, t.nombres);
    if (!r.meta.changes) {
      s = await fila(env.DB, "SELECT instalacion, estado FROM sitios WHERE nombre = ?", nombre);
      if (s && s.instalacion !== yo) throw new Fallo(409, "nombre_ocupado");
      if (s?.estado !== "activa") {
        const n = (await fila(env.DB, "SELECT COUNT(*) AS n FROM sitios WHERE instalacion = ? AND nombre != ?", yo, nombre)).n;
        throw n >= t.nombres ? new Fallo(403, "demasiados_nombres", { tope: t.nombres }) : new Fallo(403, "demasiadas_webs", { tope: t.sitios });
      }
    }
  }
  // En una sola transacción: se tira el borrador anterior (uno por web) y entra el nuevo solo si cabe.
  const id = azar(12);
  const [viejas, alta] = await env.DB.batch([
    marcar(env.DB, "sitio = ? AND estado = 'borrador'", nombre),
    env.DB.prepare(`INSERT INTO versiones (id, sitio, creada, bytes) SELECT ?1, ?2, ?3, ?4
      WHERE (SELECT COALESCE(SUM(bytes), 0) FROM versiones WHERE estado != 'borrando') + ?4 <= ?5
        AND EXISTS (SELECT 1 FROM sitios WHERE nombre = ?2 AND instalacion = ?6 AND estado = 'activa')`).bind(id, nombre, ahora, m.bytes, t.bytesTotal, yo),
    env.DB.prepare(`INSERT INTO ficheros (version, ruta, i, bytes, sha256) SELECT ?1, value ->> 'ruta', key, value ->> 'bytes', value ->> 'sha256' FROM json_each(?2)
      WHERE EXISTS (SELECT 1 FROM versiones WHERE id = ?1)`).bind(id, JSON.stringify(m.ficheros)),
  ]);
  await vaciar(env, viejas.results);
  if (!alta.meta.changes) throw new Fallo(507, "servicio_lleno");
  return json({ version: id, subir: m.ficheros.map((f, i) => ({ i, ruta: f.ruta })) }, 201);
}

async function subir(request, env, nombre, version, i) {
  if (await cortado(env)) throw new Fallo(503, "parado");
  const f = await fila(env.DB, "SELECT f.bytes, f.sha256, f.subido FROM ficheros f JOIN versiones v ON v.id = f.version WHERE v.id = ? AND v.sitio = ? AND v.estado = 'borrador' AND f.i = ?", version, nombre, i);
  if (!f) throw new Fallo(404, "no_existe");
  if (f.subido) return json({ i, subido: true }); // repetir no vuelve a escribir
  const b = await cuerpo(request, f.bytes);
  if (b.length !== f.bytes) throw new Fallo(422, "tamano");
  if (esPrograma(b)) throw new Fallo(422, "tipo");
  const clave = claveDe(version, i);
  try {
    await env.WEBS.put(clave, b, { sha256: f.sha256 }); // R2 rechaza lo que no coincide con la huella
  } catch (e) {
    if (/checksum|SHA-?256|did not match/i.test(String(e?.message))) throw new Fallo(422, "huella");
    throw e;
  }
  const r = await correr(env.DB, "UPDATE ficheros SET subido = 1 WHERE version = ?1 AND i = ?2 AND EXISTS (SELECT 1 FROM versiones WHERE id = ?1 AND estado != 'borrando')", version, i);
  if (!r.meta.changes) { // la versión se está borrando o ya no existe
    await env.WEBS.delete(clave);
    throw new Fallo(404, "no_existe");
  }
  return json({ i, subido: true });
}

// Todo o nada: la web cambia en una sola transacción y solo si no falta ningún fichero.
async function publicar(env, yo, nombre, version, ahora) {
  if (await cortado(env)) throw new Fallo(503, "parado");
  const [, r] = await env.DB.batch([
    env.DB.prepare(`UPDATE versiones SET estado = 'lista', publicada = ? WHERE id = ? AND sitio = ? AND estado = 'borrador'
      AND NOT EXISTS (SELECT 1 FROM ficheros WHERE version = versiones.id AND subido = 0)
      AND EXISTS (SELECT 1 FROM sitios WHERE nombre = versiones.sitio AND instalacion = ? AND estado = 'activa')`).bind(ahora, version, nombre, yo),
    env.DB.prepare(`UPDATE sitios SET version = ?, publicada = 1 WHERE nombre = ? AND instalacion = ? AND estado = 'activa'
      AND EXISTS (SELECT 1 FROM versiones WHERE id = ? AND sitio = sitios.nombre AND estado = 'lista')`).bind(version, nombre, yo, version),
  ]);
  if (!r.meta.changes) {
    const falta = await filas(env.DB, "SELECT f.i, f.ruta FROM ficheros f JOIN versiones v ON v.id = f.version WHERE v.id = ? AND v.sitio = ? AND f.subido = 0", version, nombre);
    throw falta.length ? new Fallo(409, "faltan_ficheros", { subir: falta }) : new Fallo(404, "no_existe");
  }
  // Se guardan la que se ve y las últimas; el resto se borra.
  const resto = topes(env).versiones - 1;
  await purgar(env, "sitio = ?1 AND estado = 'lista' AND id != ?2 AND id NOT IN (SELECT id FROM versiones WHERE sitio = ?1 AND estado = 'lista' AND id != ?2 ORDER BY publicada DESC, rowid DESC LIMIT ?3)", nombre, version, resto);
}

async function volver(request, env, s) {
  if (await cortado(env)) throw new Fallo(503, "parado");
  if (s.estado !== "activa") throw new Fallo(403, estadoVisible(s));
  const { version } = await cuerpoJson(request);
  const lista = await versionesDe(env, s.nombre);
  const actual = lista.findIndex((v) => v.version === s.version);
  const destino = version ? lista.find((v) => v.version === version) : actual < 0 ? undefined : lista[actual + 1];
  if (!destino) throw new Fallo(409, "sin_version_anterior");
  const r = await correr(env.DB, "UPDATE sitios SET version = ? WHERE nombre = ? AND instalacion = ? AND estado = 'activa' AND EXISTS (SELECT 1 FROM versiones WHERE id = ? AND sitio = sitios.nombre AND estado = 'lista')",
    destino.version, s.nombre, s.instalacion, destino.version);
  if (!r.meta.changes) throw new Fallo(409, "cambio_a_la_vez");
  return destino.version;
}

// Borrar del todo: deja de verse ya y se van sus ficheros. Queda el nombre, para que no lo ocupe otra persona.
// Lo retirado no lo borra quien publicó: se guarda 6 meses (`limpieza.js`) por si hay reclamación u orden.
async function borrar(env, donde, a) {
  await correr(env.DB, `UPDATE sitios SET version = NULL, estado = 'borrada' WHERE ${donde} AND estado != 'retirada'`, a);
  await purgar(env, `sitio IN (SELECT nombre FROM sitios WHERE ${donde} AND estado != 'retirada')`, a);
}

export async function api(request, env, url, direccion) {
  const ahora = Date.now(), metodo = request.method, p = url.pathname.split("/").slice(2);
  if (metodo === "POST" && url.pathname === "/v1/instalaciones") return alta(request, env, ahora);
  if (metodo === "GET" && url.pathname === "/v1/condiciones") return json(vigentes(env, direccion("api"))); // se leen antes del alta
  const yo = await quien(request, env);

  if (p[0] === "instalacion") {
    if (metodo === "GET" && p.length === 1) { // exportar: todo lo que el servicio sabe de esta instalación
      const sitios = await filas(env.DB, "SELECT nombre, estado, version, creada, reserva FROM sitios WHERE instalacion = ?", yo);
      const cuenta = await fila(env.DB, "SELECT id AS instalacion, creada FROM instalaciones WHERE id = ?", yo);
      const aceptaciones = await filas(env.DB, "SELECT version, fecha FROM aceptaciones WHERE instalacion = ? ORDER BY fecha", yo);
      return json({ ...cuenta, cierre: env.CIERRE || null, aceptaciones, topes: topes(env), sitios: await Promise.all(sitios.map(async ({ reserva, ...s }) => ({ ...s, estado: estadoVisible({ ...s, reserva }), direccion: direccion(s.nombre), retirada: await motivoDe(env, { ...s, reserva }), versiones: await versionesDe(env, s.nombre) }))) });
    }
    if (metodo === "POST" && p[1] === "aceptacion") return aceptar(request, env, yo, ahora, direccion);
    if (metodo === "POST" && p[1] === "credencial") {
      const credencial = credencialNueva();
      await correr(env.DB, "UPDATE instalaciones SET hash = ? WHERE id = ?", await sha(credencial), yo);
      return json({ credencial }, 201);
    }
    if (metodo === "DELETE" && p.length === 1) {
      await borrar(env, "instalacion = ?", yo);
      // Lo retirado sigue unido a su instalación mientras dure su plazo (datos conexos, art. 6 del Reglamento
      // 2021/784): la cuenta queda sin clave que valga y la limpieza la borra al vencer.
      await env.DB.batch([
        env.DB.prepare("UPDATE sitios SET instalacion = NULL WHERE instalacion = ? AND estado != 'retirada'").bind(yo),
        env.DB.prepare("DELETE FROM instalaciones WHERE id = ?1 AND NOT EXISTS (SELECT 1 FROM sitios WHERE instalacion = ?1)").bind(yo),
        env.DB.prepare("UPDATE instalaciones SET hash = 'borrada:' || id, revocada = COALESCE(revocada, ?2) WHERE id = ?1").bind(yo, ahora),
        env.DB.prepare("UPDATE aceptaciones SET fin = ? WHERE instalacion = ?").bind(ahora, yo),
      ]);
      return json({ borrada: true });
    }
  }

  if (p[0] !== "sitios" || !p[1]) throw new Fallo(404, "no_existe");
  const nombre = p[1];
  if (metodo === "POST" && p.length === 3 && p[2] === "versiones") return nuevaVersion(request, env, yo, nombre, ahora, direccion);
  const s = await miSitio(env, yo, nombre);
  const responder = (version) => json({ nombre, version, direccion: direccion(nombre) });

  if (p.length === 2 && metodo === "GET") return json({ nombre, estado: estadoVisible(s), version: s.version, direccion: direccion(nombre), retirada: await motivoDe(env, s), versiones: await versionesDe(env, nombre) });
  if (p.length === 2 && metodo === "DELETE") {
    if (s.estado === "retirada") throw new Fallo(403, reservada(s) ? "no_disponible" : "retirada");
    await borrar(env, "nombre = ?", nombre);
    return json({ borrada: true });
  }
  if (p.length === 3 && p[2] === "volver" && metodo === "POST") return responder(await volver(request, env, s));

  if (p[2] === "versiones" && p[3]) {
    const version = p[3], i = Number(p[5]);
    if (p.length === 5 && p[4] === "publicar" && metodo === "POST") {
      if (s.estado !== "activa") throw new Fallo(403, estadoVisible(s));
      await publicar(env, yo, nombre, version, ahora);
      return responder(version);
    }
    if (p.length === 5 && p[4] === "zip" && metodo === "GET") {
      await descargable(env, nombre);
      return comprimido(env, nombre, version);
    }
    const esFichero = p.length === 6 && p[4] === "ficheros" && /^\d{1,4}$/.test(p[5]);
    if (esFichero && metodo === "PUT") {
      if (s.estado !== "activa") throw new Fallo(403, estadoVisible(s));
      return subir(request, env, nombre, version, i);
    }
    if (p.length === 4 && metodo === "GET") { // exportar: el manifiesto de una versión
      const lista = await filas(env.DB, "SELECT f.i, f.ruta, f.bytes, f.sha256 FROM ficheros f JOIN versiones v ON v.id = f.version WHERE v.id = ? AND v.sitio = ? ORDER BY f.i", version, nombre);
      if (!lista.length) throw new Fallo(404, "no_existe");
      return json({ nombre, version, ficheros: lista });
    }
    if (esFichero && metodo === "GET") {
      await descargable(env, nombre);
      const f = await fila(env.DB, "SELECT f.i FROM ficheros f JOIN versiones v ON v.id = f.version WHERE v.id = ? AND v.sitio = ? AND f.i = ? AND f.subido = 1", version, nombre, i);
      const o = f && (await env.WEBS.get(claveDe(version, i)));
      if (!o) throw new Fallo(404, "no_existe");
      return new Response(o.body, { headers: { ...RESPUESTA, "content-type": "application/octet-stream", "content-disposition": "attachment" } });
    }
  }
  throw new Fallo(404, "no_existe");
}
