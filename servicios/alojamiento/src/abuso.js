// Denuncia de cualquiera, sin cuenta, y panel de quien lleva el servicio. Sin cookies: la clave del panel
// viaja en cada formulario, así otra web no puede disparar acciones en su nombre.
import { cortado, cuerpo, retiradaPor } from "./api.js";
import { enviar } from "./correo.js";
import { purgar, RETIRADO_MS } from "./limpieza.js";
import { denuncia, MOTIVOS, pagina } from "./paginas.js";
import { enlaces } from "./textos.js";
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
  // El cupo común de lo demás no puede dejar fuera un aviso de abuso a menores: va aparte.
  if (!(await cabe(env, "denuncia", redDe(request), 10, ahora)) || !(await cabe(env, motivo === "menores" ? "denuncias-menores" : "denuncias", "todas", 500, ahora))) {
    return denuncia(env, direccion, "Hoy no podemos recoger más denuncias desde aquí. Escríbenos por correo.");
  }
  const ref = azar(9);
  await correr(env.DB, "INSERT INTO denuncias (id, sitio, url, version, motivo, detalle, nombre, correo, creada) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
    ref, sitio, direccion, s.version, motivo, detalle, nombre, correo, ahora);
  ctx.waitUntil(Promise.allSettled([
    enviar(env, correo, `Hemos recibido tu denuncia ${ref}`, `Referencia ${ref}. Te diremos qué hemos decidido y cómo reclamar.`),
    enviar(env, env.AVISOS_A, `Denuncia nueva: ${sitio}`, `Motivo: ${MOTIVOS[motivo]}. Está en el panel (${ref}).`),
  ]));
  return pagina("Denuncia recibida", `<p>Tu referencia es <strong>${ref}</strong>. Guárdala.</p><p>Te diremos qué hemos decidido y cómo reclamar.</p>${enlaces}`);
}

const CONTESTADA = "Esa denuncia ya está contestada: no se ha apuntado ni enviado nada. Para actuar sobre la web, búscala por su nombre.";
const contestada = (env, id) => id && fila(env.DB, "SELECT 1 AS x FROM decisiones WHERE denuncia = ?", id);

// Apunta la decisión y, si vino de una denuncia, se la cuenta a quien denunció. Cada denuncia se contesta una
// vez: la comprobación va en la misma sentencia que apunta (dos envíos a la vez). Si no queda contestada aquí,
// devuelve false y no escribe a nadie. `sale`: esta petición acaba de retirar la web, y eso se apunta siempre.
async function decidir(env, ctx, d, sitio, decision, alcance, ahora, sale = false) {
  const den = d.get("denuncia") ? await fila(env.DB, "SELECT id, motivo, url, correo, creada FROM denuncias WHERE id = ?", d.get("denuncia")) : null;
  const hechos = campo(d, "hechos", 1000), base = campo(d, "base", 500);
  const frase = (t) => t.replace(/[.\s]+$/, ""); // en el correo el punto ya va puesto
  const categoria = Object.hasOwn(MOTIVOS, d.get("categoria")) ? d.get("categoria") : den?.motivo ?? "otro";
  const origen = ["denuncia", "orden", "revision"].includes(d.get("origen")) ? d.get("origen") : den ? "denuncia" : "revision";
  const apuntar = async (ref, libre) => (await correr(env.DB, `INSERT INTO decisiones (id, sitio, denuncia, recibida, url, categoria, decision, alcance, origen, hechos, base, actuada)
    SELECT ?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12 WHERE NOT EXISTS (SELECT 1 FROM decisiones WHERE denuncia = ?13 AND (?14 = '' OR decision = ?14))`,
    azar(9), sitio, ref, den?.creada ?? null, den?.url ?? `https://${sitio}.${env.DOMINIO}/`, categoria, decision, alcance, origen, hechos, base, ahora, den?.id ?? null, libre)).meta.changes > 0;
  if (!(await apuntar(den?.id ?? null, ""))) {
    // A la vez que un «No retirar»: la denuncia ya tiene respuesta, pero la retirada no puede quedar sin apuntar.
    if (sale) await apuntar(null, "retirada");
    return false;
  }
  const callar = await fila(env.DB, "SELECT 1 AS x FROM sitios WHERE nombre = ? AND reserva > ?", sitio, ahora);
  if (den?.correo && !callar) {
    ctx.waitUntil(enviar(env, den.correo, `Tu denuncia ${den.id}: decisión`,
      `Referencia ${den.id}. ${decision === "retirada" ? "Hemos retirado" : "No hemos retirado"} ${den.url}. Motivo: ${frase(hechos)}. Base: ${frase(base)}. Se decidió sin medios automáticos. Puedes reclamar en ${env.ABUSO_CORREO || "este correo"} en 30 días, o acudir a los tribunales.`).catch(() => {}));
  }
  return true;
}

async function retirar(env, sitio, ahora) {
  return (await correr(env.DB, "UPDATE sitios SET estado = 'retirada', retirada = ? WHERE nombre = ? AND estado != 'retirada'", ahora, sitio)).meta.changes > 0;
}

// Una denuncia sin contestar de una web que ya no se ve (por otra denuncia o por un bloqueo).
const pendienteDeRetirada = (env, id, sitio) => fila(env.DB, `SELECT 1 AS x FROM denuncias WHERE id = ?1 AND sitio = ?2
  AND EXISTS (SELECT 1 FROM sitios WHERE nombre = ?2 AND estado = 'retirada') AND NOT EXISTS (SELECT 1 FROM decisiones WHERE denuncia = ?1)`, id, sitio);

const RESERVA_MS = 42 * DIA_MS; // seis semanas; cada prórroga de la autoridad, otras seis
const reservar = async (env, sitio, ahora) => (await correr(env.DB, "UPDATE sitios SET reserva = MIN(MAX(COALESCE(reserva, 0), ?1) + ?2, retirada + 2 * ?2) WHERE nombre = ?3 AND estado = 'retirada' AND retirada + 2 * ?2 > ?1 AND COALESCE(reserva, 0) < retirada + 2 * ?2", ahora, RESERVA_MS, sitio)).meta.changes > 0;

const COLUMNAS = ["referencia", "denuncia", "recibida", "actuada", "web", "direccion", "categoria", "decision", "alcance", "origen", "hechos", "base"];
async function csv(env) {
  const lista = await filas(env.DB, "SELECT id AS referencia, denuncia, recibida, actuada, sitio AS web, url AS direccion, categoria, decision, alcance, origen, hechos, base FROM decisiones ORDER BY actuada");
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
    case "retirar": {
      if (!campo(d, "hechos", 1000) || !campo(d, "base", 500)) return "Escribe los hechos y la base: quien publicó tiene derecho a saberlos.";
      if (await contestada(env, d.get("denuncia"))) return CONTESTADA;
      const ahoraSale = await retirar(env, sitio, ahora);
      if (ahoraSale && d.get("reservar")) await reservar(env, sitio, ahora);
      // Una orden sobre algo ya retirado también se apunta, y su plazo de conservación empieza de nuevo.
      const orden = !ahoraSale && d.get("origen") === "orden" &&
        (await correr(env.DB, "UPDATE sitios SET retirada = ? WHERE nombre = ? AND estado = 'retirada'", ahora, sitio)).meta.changes > 0;
      if (!ahoraSale && !orden && !(await pendienteDeRetirada(env, d.get("denuncia"), sitio))) return `No existe o ya estaba retirada: ${sitio}`;
      if (!ahoraSale && d.get("reservar")) await reservar(env, sitio, ahora);
      if (!(await decidir(env, ctx, d, sitio, "retirada", "web", ahora, ahoraSale)) && !ahoraSale) return CONTESTADA;
      return ahoraSale ? `Retirada: ${sitio}` : orden ? `Ya estaba retirada; orden apuntada: ${sitio}` : `Ya estaba retirada; denuncia contestada: ${sitio}`;
    }
    case "descartar":
      if (!campo(d, "hechos", 1000) || !campo(d, "base", 500)) return "Escribe los hechos y la base de la decisión.";
      if (await contestada(env, d.get("denuncia"))) return CONTESTADA;
      // «No hemos retirado» sería mentira.
      if (await pendienteDeRetirada(env, d.get("denuncia"), sitio)) return `${sitio} ya está retirada: contesta la denuncia con «Retirar».`;
      if (!(await decidir(env, ctx, d, sitio, "sin_retirada", "web", ahora))) return CONTESTADA;
      return `Apuntado sin retirar: ${sitio}`;
    case "restaurar": {
      const r = await correr(env.DB, `UPDATE sitios SET estado = CASE WHEN version IS NULL OR instalacion IS NULL
        OR instalacion IN (SELECT id FROM instalaciones WHERE hash LIKE 'borrada:%') THEN 'borrada' ELSE 'activa' END,
        version = CASE WHEN instalacion IS NULL OR instalacion IN (SELECT id FROM instalaciones WHERE hash LIKE 'borrada:%') THEN NULL ELSE version END, retirada = NULL, reserva = NULL WHERE nombre = ? AND estado = 'retirada' AND conservar IS NULL`, sitio);
      // Restaurada, quien publicó podría borrar los ficheros (o se borrarían solos, sin cuenta): antes se levanta la orden.
      if (!r.meta.changes) return (await fila(env.DB, "SELECT 1 AS x FROM sitios WHERE nombre = ? AND estado = 'retirada'", sitio))
        ? `No se restaura: una autoridad manda conservarla. Si ya ha levantado la orden, pulsa antes «Levantar Conservar»: ${sitio}` : `No estaba retirada: ${sitio}`;
      // Una reclamación aceptada devuelve también el derecho a publicar.
      await correr(env.DB, "UPDATE instalaciones SET revocada = NULL WHERE id = (SELECT instalacion FROM sitios WHERE nombre = ?)", sitio);
      await decidir(env, ctx, d, sitio, "restaurada", "web", ahora);
      return `Restaurada: ${sitio}`;
    }
    case "purgar": // borra antes de plazo los ficheros de una web ya retirada
      if (!(await fila(env.DB, "SELECT 1 AS x FROM sitios WHERE nombre = ? AND estado = 'retirada' AND conservar IS NULL", sitio))) return "Retírala antes. Si hay que conservarla, no se borra.";
      if (await retiradaPor(env, sitio, "d.categoria = 'terrorismo' OR d.origen = 'orden'")) return "Por orden o contenido terrorista se conserva 6 meses: no se borra antes.";
      await correr(env.DB, "UPDATE sitios SET version = NULL WHERE nombre = ?", sitio);
      await purgar(env, "sitio = ?", sitio);
      return `Ficheros borrados: ${sitio}`;
    case "conservar": // una autoridad manda guardarla: no se borra al vencer el plazo ni a mano
      if (!(await correr(env.DB, "UPDATE sitios SET conservar = 1 WHERE nombre = ? AND estado = 'retirada'", sitio)).meta.changes) return "Retírala antes.";
      return `Se conserva: ${sitio}`;
    case "soltar": // la autoridad levanta la orden: vuelven los plazos de siempre
      if (!(await correr(env.DB, "UPDATE sitios SET conservar = NULL WHERE nombre = ? AND conservar IS NOT NULL", sitio)).meta.changes) return `No se conservaba: ${sitio}`;
      return (await fila(env.DB, "SELECT 1 AS x FROM sitios WHERE nombre = ? AND retirada < ?", sitio, ahora - RETIRADO_MS))
        ? `Ya no se conserva y su plazo ha vencido: los ficheros se borran en la próxima limpieza (cada noche): ${sitio}`
        : `Ya no se conserva; los ficheros se borran al cumplirse 6 meses de la retirada: ${sitio}`;
    case "reservar":
      return (await reservar(env, sitio, ahora)) ? `Sin avisar seis semanas más: ${sitio}` : "No se puede: no está retirada o ya se han agotado las seis semanas y su prórroga.";
    case "bloquear": {
      if (!campo(d, "hechos", 1000) || !campo(d, "base", 500)) return "Escribe los hechos y la base.";
      const r = await correr(env.DB, "UPDATE instalaciones SET revocada = ? WHERE id = ?", ahora, id);
      if (!r.meta.changes) return "No existe esa instalación.";
      for (const x of await filas(env.DB, "SELECT nombre FROM sitios WHERE instalacion = ? AND estado = 'activa'", id)) {
        if (!(await retirar(env, x.nombre, ahora))) continue;
        if (d.get("reservar")) await reservar(env, x.nombre, ahora);
        await decidir(env, ctx, d, x.nombre, "retirada", "instalacion", ahora);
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
const esOrden = '<label><input type="checkbox" name="origen" value="orden"> Orden de autoridad</label> ';
const noAvisar = '<label><input type="checkbox" name="reservar" value="1"> La autoridad prohíbe avisar</label> ';
const categoria = (elegida = "otro") => `<select name="categoria" aria-label="Motivo">${Object.entries(MOTIVOS).map(([k, v]) => `<option value="${k}"${k === elegida ? " selected" : ""}>${esc(v)}</option>`).join("")}</select> `;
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
  const buscada = campo(d, "buscar", 40).toLowerCase(), desde = Math.max(0, Number(d.get("desde")) || 0);
  const COLS = "SELECT nombre, estado, instalacion, conservar FROM sitios";
  const una = buscada ? await filas(env.DB, `${COLS} WHERE nombre = ?`, buscada) : [];
  const retiradas = await filas(env.DB, `${COLS} WHERE estado = 'retirada' ORDER BY retirada DESC LIMIT 200`);
  const sitios = await filas(env.DB, `${COLS} WHERE estado != 'retirada' ORDER BY creada DESC LIMIT 100`);
  const sinDecidir = "FROM denuncias WHERE id NOT IN (SELECT denuncia FROM decisiones WHERE denuncia IS NOT NULL) AND (?1 = '' OR sitio = ?1)";
  const total = (await fila(env.DB, `SELECT COUNT(*) AS n ${sinDecidir}`, buscada)).n;
  const den = await filas(env.DB, `SELECT id, sitio, url, motivo, detalle, nombre, correo, creada ${sinDecidir}
    ORDER BY CASE motivo WHEN 'menores' THEN 0 WHEN 'terrorismo' THEN 0 WHEN 'amenazas' THEN 1 WHEN 'suplantacion' THEN 2 WHEN 'estafa' THEN 2 ELSE 3 END, creada LIMIT 100 OFFSET ?2`, buscada, desde);
  const web = (s) => `<hr><p><strong>${esc(s.nombre)}</strong> · ${esc(s.estado)}${s.conservar ? " · se conserva por orden de autoridad" : ""}</p>${s.estado === "retirada"
    ? orden(clave, { sitio: s.nombre }, `${porque("Reclamación aceptada")}${boton("restaurar", "Restaurar")} ${boton("purgar", "Borrar ficheros")} ${s.conservar ? boton("soltar", "Levantar Conservar (orden terminada)") : boton("conservar", "Conservar (orden de autoridad)")} ${boton("reservar", "No avisar (6 semanas; una prórroga)")}`) +
      orden(clave, { sitio: s.nombre, origen: "orden" }, `${porque("")}${categoria()}${noAvisar}${boton("retirar", "Apuntar orden de autoridad")}`)
    : orden(clave, { sitio: s.nombre, instalacion: s.instalacion ?? "" }, `${porque("")}${categoria()}${esOrden}${noAvisar}${boton("retirar", "Retirar")}${s.instalacion ? ` ${boton("bloquear", "Bloquear su instalación")}` : ""}`)}`;
  return pagina("Panel", `${hecho ? `<p><strong>${esc(hecho)}</strong></p>` : ""}
${orden(clave, {}, `<p>Corte general: ${corte ? `ACTIVADO ${boton("abrir", "Quitar el corte")}` : `apagado ${boton("cortar", "Parar todas las webs")}`}</p><p>${boton("invitar", "Crear invitación")} ${boton("csv", "Descargar el registro (CSV)")}</p>`)}
<h2>Buscar una web</h2>${orden(clave, {}, `<input name="buscar" required maxlength="40" value="${esc(buscada)}" aria-label="Nombre de la web" placeholder="Nombre de la web"> <button>Buscar</button>`)}
${buscada ? una.map(web).join("") || "<p>No hay ninguna con ese nombre.</p>" : ""}
<h2>Denuncias sin decidir (${total})</h2>${den.map((x) => `<hr><p><strong>${esc(x.sitio)}</strong> · ${esc(MOTIVOS[x.motivo])} · ${new Date(x.creada).toISOString().slice(0, 16)} · ref. ${x.id}<br>${esc(x.url)}<br>${esc(x.detalle)}<br><small>${esc(x.nombre)} ${esc(x.correo)}</small></p>
${orden(clave, { sitio: x.sitio, denuncia: x.id }, `${porque(MOTIVOS[x.motivo])}${categoria(x.motivo)}${esOrden}${noAvisar}${boton("retirar", "Retirar")} ${boton("descartar", "No retirar")}`)}`).join("")}
${total > desde + den.length ? orden(clave, { desde: desde + 100, buscar: buscada }, "<p><button>Siguientes denuncias</button></p>") : ""}
<h2>Retiradas (${retiradas.length})</h2>${retiradas.map(web).join("")}
<h2>Últimas webs (${sitios.length})</h2>${sitios.map(web).join("")}`);
}
