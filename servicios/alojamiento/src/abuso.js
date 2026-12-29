// Denuncia de cualquiera, sin cuenta, y panel de quien lleva el servicio. Sin cookies: la clave del panel
// viaja en cada formulario, así otra web no puede disparar acciones en su nombre.
import { cortado, cuerpo } from "./api.js";
import { enviar } from "./correo.js";
import { purgar } from "./limpieza.js";
import { denuncia, MOTIVOS, pagina } from "./paginas.js";
import { azar, cabe, correr, DIA_MS, esc, Fallo, fila, filas, iguales, redDe, sha } from "./util.js";

const formulario = async (request) => new URLSearchParams(new TextDecoder().decode(await cuerpo(request, 16384)));
const campo = (d, k, tope) => String(d.get(k) || "").trim().slice(0, tope);
const correoDe = (t) => (/^[^\s@<>",;:\\]+@[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(t) ? t : "");

// El nombre de la web a partir de lo que pegue quien denuncia: la URL, el dominio o solo el nombre.
function sitioDe(env, texto) {
  const t = texto.toLowerCase();
  if (/^[a-z0-9-]{3,40}$/.test(t)) return t;
  try {
    const h = new URL(t.includes("://") ? t : `https://${t}`).hostname;
    return h.endsWith(`.${env.DOMINIO}`) ? h.slice(0, -env.DOMINIO.length - 1) : "";
  } catch { return ""; }
}

export async function denunciar(request, env, ctx, url) {
  if (request.method === "GET") return denuncia(env, url.searchParams.get("url") ?? "");
  if (request.method !== "POST") throw new Fallo(405, "metodo");
  const d = await formulario(request), ahora = Date.now();
  const direccion = campo(d, "url", 500), motivo = d.get("motivo"), detalle = campo(d, "detalle", 2000);
  const nombre = campo(d, "nombre", 120), correo = correoDe(campo(d, "correo", 254));
  if (!Object.hasOwn(MOTIVOS, motivo) || !detalle || d.get("veraz") !== "1" || (motivo !== "menores" && (!nombre || !correo))) return denuncia(env, direccion, "Falta algún dato.");
  const sitio = sitioDe(env, direccion);
  const s = sitio && (await fila(env.DB, "SELECT version FROM sitios WHERE nombre = ?", sitio));
  if (!s) return denuncia(env, direccion, "No hay ninguna web en esa dirección.");
  if (!(await cabe(env, "denuncia", redDe(request), 10, ahora)) || !(await cabe(env, "denuncias", "todas", 500, ahora))) {
    return denuncia(env, direccion, "Hoy no podemos recoger más denuncias desde aquí. Escríbenos por correo.");
  }
  const ref = azar(9);
  await correr(env.DB, "INSERT INTO denuncias (id, sitio, url, version, motivo, detalle, nombre, correo, creada) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
    ref, sitio, direccion, s.version, motivo, detalle, nombre, correo, ahora);
  ctx.waitUntil(Promise.allSettled([
    enviar(env, correo, `Hemos recibido tu denuncia ${ref}`, `Referencia ${ref}. Te diremos qué hemos decidido y cómo reclamar.`),
    enviar(env, env.AVISOS_A, `Denuncia nueva: ${sitio}`, `Motivo: ${MOTIVOS[motivo]}. Está en el panel (${ref}).`),
  ]));
  return pagina("Denuncia recibida", `<p>Tu referencia es <strong>${ref}</strong>. Guárdala.</p><p>Te diremos qué hemos decidido y cómo reclamar.</p>`);
}

// Apunta la decisión y, si vino de una denuncia, se la cuenta a quien denunció.
async function decidir(env, ctx, d, sitio, decision, alcance, ahora) {
  const den = d.get("denuncia") ? await fila(env.DB, "SELECT id, motivo, url, correo, creada FROM denuncias WHERE id = ?", d.get("denuncia")) : null;
  const hechos = campo(d, "hechos", 1000), base = campo(d, "base", 500);
  const categoria = den?.motivo ?? (Object.hasOwn(MOTIVOS, d.get("categoria")) ? d.get("categoria") : "otro");
  const origen = ["denuncia", "orden", "revision"].includes(d.get("origen")) ? d.get("origen") : den ? "denuncia" : "revision";
  await correr(env.DB, "INSERT INTO decisiones (id, sitio, denuncia, recibida, categoria, decision, alcance, origen, hechos, base, actuada) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    azar(9), sitio, den?.id ?? null, den?.creada ?? null, categoria, decision, alcance, origen, hechos, base, ahora);
  if (den?.correo) {
    ctx.waitUntil(enviar(env, den.correo, `Tu denuncia ${den.id}: decisión`,
      `Referencia ${den.id}. ${decision === "retirada" ? "Hemos retirado" : "No hemos retirado"} ${den.url}. Motivo: ${hechos}. Base: ${base}. Puedes reclamar en ${env.ABUSO_CORREO || "este correo"} en 30 días, o acudir a los tribunales.`).catch(() => {}));
  }
}

async function retirar(env, sitio, ahora) {
  return (await correr(env.DB, "UPDATE sitios SET estado = 'retirada', retirada = ? WHERE nombre = ? AND estado != 'retirada'", ahora, sitio)).meta.changes > 0;
}

const COLUMNAS = ["referencia", "denuncia", "recibida", "actuada", "web", "categoria", "decision", "alcance", "origen", "hechos", "base"];
async function csv(env) {
  const lista = await filas(env.DB, "SELECT id AS referencia, denuncia, recibida, actuada, sitio AS web, categoria, decision, alcance, origen, hechos, base FROM decisiones ORDER BY actuada");
  // Un texto que empiece por = + - @ sería una fórmula al abrirlo en una hoja de cálculo.
  const celda = (v) => `"${String(v ?? "").replace(/^([=+\-@\t\r])/, "'$1").replace(/"/g, '""')}"`;
  const fecha = (v) => (v ? new Date(v).toISOString() : "");
  const texto = [COLUMNAS.join(","), ...lista.map((x) => COLUMNAS.map((c) => celda(c === "recibida" || c === "actuada" ? fecha(x[c]) : x[c])).join(","))].join("\r\n");
  return new Response(`\ufeff${texto}\r\n`, { headers: { "content-type": "text/csv; charset=utf-8", "content-disposition": 'attachment; filename="decisiones.csv"', "cache-control": "no-store", "x-content-type-options": "nosniff" } });
}

async function hacer(env, ctx, d, ahora) {
  const sitio = d.get("sitio"), id = d.get("instalacion");
  switch (d.get("accion")) {
    case "cortar": await correr(env.DB, "INSERT OR REPLACE INTO ajustes (clave, valor) VALUES ('corte', '1')"); return "Corte general activado: no se ve ninguna web.";
    case "abrir": await correr(env.DB, "DELETE FROM ajustes WHERE clave = 'corte'"); return "Corte general quitado.";
    case "retirar":
      if (!campo(d, "hechos", 1000) || !campo(d, "base", 500)) return "Escribe los hechos y la base: quien publicó tiene derecho a saberlos.";
      if (!(await retirar(env, sitio, ahora))) return `No existe o ya estaba retirada: ${sitio}`;
      await decidir(env, ctx, d, sitio, "retirada", "web", ahora);
      return `Retirada: ${sitio}`;
    case "descartar":
      if (!campo(d, "hechos", 1000) || !campo(d, "base", 500)) return "Escribe los hechos y la base de la decisión.";
      await decidir(env, ctx, d, sitio, "sin_retirada", "web", ahora);
      return `Apuntado sin retirar: ${sitio}`;
    case "restaurar": {
      const r = await correr(env.DB, "UPDATE sitios SET estado = CASE WHEN version IS NULL THEN 'borrada' ELSE 'activa' END, retirada = NULL WHERE nombre = ? AND estado = 'retirada'", sitio);
      if (!r.meta.changes) return `No estaba retirada: ${sitio}`;
      // Una reclamación aceptada devuelve también el derecho a publicar.
      await correr(env.DB, "UPDATE instalaciones SET revocada = NULL WHERE id = (SELECT instalacion FROM sitios WHERE nombre = ?)", sitio);
      await decidir(env, ctx, d, sitio, "restaurada", "web", ahora);
      return `Restaurada: ${sitio}`;
    }
    case "purgar": // borra antes de plazo los ficheros de una web ya retirada
      if (!(await fila(env.DB, "SELECT 1 AS x FROM sitios WHERE nombre = ? AND estado = 'retirada'", sitio))) return "Retírala antes.";
      await correr(env.DB, "UPDATE sitios SET version = NULL WHERE nombre = ?", sitio);
      await purgar(env, "sitio = ?", sitio);
      return `Ficheros borrados: ${sitio}`;
    case "bloquear": {
      if (!campo(d, "hechos", 1000) || !campo(d, "base", 500)) return "Escribe los hechos y la base.";
      const r = await correr(env.DB, "UPDATE instalaciones SET revocada = ? WHERE id = ?", ahora, id);
      if (!r.meta.changes) return "No existe esa instalación.";
      for (const x of await filas(env.DB, "SELECT nombre FROM sitios WHERE instalacion = ? AND estado = 'activa'", id)) {
        if (await retirar(env, x.nombre, ahora)) await decidir(env, ctx, d, x.nombre, "retirada", "instalacion", ahora);
      }
      return "Instalación bloqueada y sus webs retiradas.";
    }
    case "invitar": {
      const codigo = azar(18);
      await correr(env.DB, "INSERT INTO invitaciones (hash, caduca) VALUES (?, ?)", await sha(codigo), ahora + 7 * DIA_MS);
      return `Invitación (un uso, 7 días): ${codigo}`;
    }
    default: return "";
  }
}

const oculto = (k, v) => `<input type="hidden" name="${k}" value="${esc(v)}">`;
const orden = (clave, campos, dentro) =>
  `<form method="post" action="/admin">${oculto("clave", clave)}${Object.entries(campos).map(([k, v]) => oculto(k, v)).join("")}${dentro}</form>`;
const boton = (accion, texto) => `<button name="accion" value="${accion}">${esc(texto)}</button>`;
// Una retirada es una orden: hechos y base ya vienen escritos y se pueden corregir.
const porque = (hechos) => `<input name="hechos" value="${esc(hechos)}" aria-label="Hechos" placeholder="Hechos"> <input name="base" value="Condiciones de uso" aria-label="Base" placeholder="Base"> `;
const entrada = (fallo = "", status = 200) => pagina("Panel",
  `${fallo}<form method="post" action="/admin"><p><label>Clave<br><input type="password" name="clave" required autocomplete="current-password"></label></p><button>Entrar</button></form>`, status);

export async function admin(request, env, ctx) {
  if (!env.ADMIN || env.ADMIN.length < 24) throw new Fallo(404, "no_existe");
  if (request.method === "GET") return entrada();
  if (request.method !== "POST") throw new Fallo(405, "metodo");
  const d = await formulario(request), clave = d.get("clave"), ahora = Date.now();
  // Contra probar claves protege su largo (24+ al azar), no un contador.
  if (!(await iguales(clave, env.ADMIN))) return entrada("<p><strong>Clave incorrecta.</strong></p>", 401);
  if (d.get("accion") === "csv") return csv(env);
  const hecho = await hacer(env, ctx, d, ahora), corte = await cortado(env);
  const sitios = await filas(env.DB, "SELECT nombre, estado, instalacion FROM sitios ORDER BY creada DESC LIMIT 200");
  const den = await filas(env.DB, "SELECT id, sitio, url, motivo, detalle, nombre, correo, creada FROM denuncias WHERE id NOT IN (SELECT denuncia FROM decisiones WHERE denuncia IS NOT NULL) ORDER BY creada LIMIT 100");
  return pagina("Panel", `${hecho ? `<p><strong>${esc(hecho)}</strong></p>` : ""}
${orden(clave, {}, `<p>Corte general: ${corte ? `ACTIVADO ${boton("abrir", "Quitar el corte")}` : `apagado ${boton("cortar", "Parar todas las webs")}`}</p><p>${boton("invitar", "Crear invitación")} ${boton("csv", "Descargar el registro (CSV)")}</p>`)}
<h2>Retirar por nombre</h2>${orden(clave, {}, `<input name="sitio" required maxlength="40" aria-label="Nombre de la web" placeholder="Nombre de la web"> ${porque("")}${boton("retirar", "Retirar")}`)}
<h2>Denuncias sin decidir (${den.length})</h2>${den.map((x) => `<hr><p><strong>${esc(x.sitio)}</strong> · ${esc(MOTIVOS[x.motivo])} · ${new Date(x.creada).toISOString().slice(0, 16)} · ref. ${x.id}<br>${esc(x.url)}<br>${esc(x.detalle)}<br><small>${esc(x.nombre)} ${esc(x.correo)}</small></p>
${orden(clave, { sitio: x.sitio, denuncia: x.id }, `${porque(MOTIVOS[x.motivo])}${boton("retirar", "Retirar")} ${boton("descartar", "No retirar")}`)}`).join("")}
<h2>Webs (${sitios.length})</h2>${sitios.map((s) => `<hr><p><strong>${esc(s.nombre)}</strong> · ${esc(s.estado)}</p>${s.estado === "retirada"
    ? orden(clave, { sitio: s.nombre }, `${porque("Reclamación aceptada")}${boton("restaurar", "Restaurar")} ${boton("purgar", "Borrar ficheros")}`)
    : orden(clave, { sitio: s.nombre, instalacion: s.instalacion ?? "" }, `${porque("")}${boton("retirar", "Retirar")}${s.instalacion ? ` ${boton("bloquear", "Bloquear su instalación")}` : ""}`)}`).join("")}`);
}
