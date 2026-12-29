import { correr, DIA_MS, filas } from "./util.js";

export const claveDe = (version, i) => `v/${version}/${i}`;

// Borra del todo las versiones que cumplan la condición (sobre `versiones`): primero los objetos y después
// las filas, para que un fallo a medias se pueda repetir.
export async function purgar(env, donde, ...a) {
  const sel = `SELECT id FROM versiones WHERE ${donde}`;
  const objetos = await filas(env.DB, `SELECT version, i FROM ficheros WHERE version IN (${sel})`, ...a);
  const claves = objetos.map((f) => claveDe(f.version, f.i));
  for (let k = 0; k < claves.length; k += 1000) await env.WEBS.delete(claves.slice(k, k + 1000));
  await env.DB.batch([
    env.DB.prepare(`DELETE FROM ficheros WHERE version IN (${sel})`).bind(...a),
    env.DB.prepare(`DELETE FROM versiones WHERE ${donde}`).bind(...a),
  ]);
}

// Plazos del dictamen legal (SB-661): lo retirado se guarda 6 meses; denuncias y decisiones, 3 años.
export const RETIRADO_MS = 183 * DIA_MS;
const REGISTRO_MS = 1095 * DIA_MS;

export async function limpiar(env, ahora = Date.now()) {
  await purgar(env, "estado = 'borrador' AND creada < ?", ahora - DIA_MS);
  await purgar(env, "sitio IN (SELECT nombre FROM sitios WHERE estado = 'borrada')");
  // Un nombre que nunca llegó a publicarse vuelve a quedar libre.
  await correr(env.DB, "DELETE FROM sitios WHERE version IS NULL AND estado = 'activa' AND creada < ? AND NOT EXISTS (SELECT 1 FROM versiones WHERE sitio = sitios.nombre)", ahora - DIA_MS);
  await correr(env.DB, "DELETE FROM limites WHERE hasta < ?", ahora);
  await correr(env.DB, "DELETE FROM invitaciones WHERE caduca < ?", ahora);
  await purgar(env, "sitio IN (SELECT nombre FROM sitios WHERE estado = 'retirada' AND retirada < ?)", ahora - RETIRADO_MS);
  await correr(env.DB, "UPDATE sitios SET version = NULL WHERE estado = 'retirada' AND retirada < ?", ahora - RETIRADO_MS);
  await correr(env.DB, "DELETE FROM denuncias WHERE creada < ?", ahora - REGISTRO_MS);
  await correr(env.DB, "DELETE FROM decisiones WHERE actuada < ?", ahora - REGISTRO_MS);
}
