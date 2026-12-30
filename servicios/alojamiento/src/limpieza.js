import { correr, DIA_MS, filas } from "./util.js";

export const claveDe = (version, i) => `v/${version}/${i}`;

// Borrar es marcar y vaciar. La marca va en una sola sentencia: desde ella nadie publica esa versión, vuelve a
// ella ni le sube ficheros. La que se está viendo no se marca nunca.
export const marcar = (db, donde, ...a) =>
  db.prepare(`UPDATE versiones SET estado = 'borrando' WHERE (${donde}) AND id NOT IN (SELECT version FROM sitios WHERE version IS NOT NULL) RETURNING id`).bind(...a);

// Primero los objetos y después las filas, para que un fallo a medias se pueda repetir.
export async function vaciar(env, marcadas) {
  if (!marcadas.length) return;
  const ids = JSON.stringify(marcadas.map((v) => v.id)), sel = "SELECT value FROM json_each(?)";
  const objetos = await filas(env.DB, `SELECT version, i FROM ficheros WHERE version IN (${sel})`, ids);
  const claves = objetos.map((f) => claveDe(f.version, f.i));
  for (let k = 0; k < claves.length; k += 1000) await env.WEBS.delete(claves.slice(k, k + 1000));
  await env.DB.batch([
    env.DB.prepare(`DELETE FROM ficheros WHERE version IN (${sel})`).bind(ids),
    env.DB.prepare(`DELETE FROM versiones WHERE id IN (${sel})`).bind(ids),
  ]);
}

export const purgar = async (env, donde, ...a) => vaciar(env, (await marcar(env.DB, donde, ...a).all()).results);

// Plazos del dictamen legal (SB-661): lo retirado se guarda 6 meses (Reglamento (UE) 2021/784, art. 6; 184 días
// son los seis meses naturales más largos); denuncias y decisiones, 3 años.
export const RETIRADO_MS = 184 * DIA_MS;
const REGISTRO_MS = 1095 * DIA_MS;

export async function limpiar(env, ahora = Date.now()) {
  await purgar(env, "estado = 'borrador' AND creada < ?", ahora - DIA_MS);
  await purgar(env, "sitio IN (SELECT nombre FROM sitios WHERE estado = 'borrada')");
  // Un nombre que nunca llegó a publicarse vuelve a quedar libre.
  await correr(env.DB, "DELETE FROM sitios WHERE publicada IS NULL AND estado = 'activa' AND creada < ? AND NOT EXISTS (SELECT 1 FROM versiones WHERE sitio = sitios.nombre)", ahora - DIA_MS);
  await correr(env.DB, "DELETE FROM limites WHERE hasta < ?", ahora);
  await correr(env.DB, "DELETE FROM invitaciones WHERE caduca < ?", ahora);
  await correr(env.DB, "UPDATE sitios SET version = NULL WHERE estado = 'retirada' AND conservar IS NULL AND retirada < ?", ahora - RETIRADO_MS);
  await purgar(env, "sitio IN (SELECT nombre FROM sitios WHERE estado = 'retirada' AND conservar IS NULL AND retirada < ?)", ahora - RETIRADO_MS);
  await purgar(env, "estado = 'borrando'"); // lo que un fallo dejó a medias
  // La cuenta borrada que se guardaba por una web retirada se va al vencer su plazo.
  await correr(env.DB, `DELETE FROM instalaciones WHERE hash LIKE 'borrada:%' AND NOT EXISTS (SELECT 1 FROM sitios
    WHERE instalacion = instalaciones.id AND estado = 'retirada' AND (conservar IS NOT NULL OR retirada >= ?))`, ahora - RETIRADO_MS);
  await correr(env.DB, "UPDATE sitios SET instalacion = NULL WHERE instalacion NOT IN (SELECT id FROM instalaciones)");
  await correr(env.DB, "DELETE FROM denuncias WHERE creada < ?", ahora - REGISTRO_MS);
  await correr(env.DB, "DELETE FROM decisiones WHERE actuada < ? AND sitio NOT IN (SELECT nombre FROM sitios WHERE conservar IS NOT NULL)", ahora - REGISTRO_MS);
  await correr(env.DB, "DELETE FROM aceptaciones WHERE fin < ?", ahora - REGISTRO_MS);
}
