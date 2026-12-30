// HTML mínimo, con los estilos del navegador: el diseño de la denuncia y del panel está por hacer (README).
import { esc } from "./util.js";

const CABECERAS = {
  "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff",
  "referrer-policy": "same-origin", "strict-transport-security": "max-age=31536000",
  "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
};

export const pagina = (titulo, cuerpo, status = 200) => new Response(
  `<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>${esc(titulo)}</title><style>body{font-family:system-ui,sans-serif;max-width:34rem;margin:2rem auto;padding:0 1rem;line-height:1.5}input,select,textarea,button{font:inherit;max-width:100%;padding:.4rem}textarea{width:100%;box-sizing:border-box}table{border-collapse:collapse}td,th{border:1px solid #888;padding:.2rem .4rem;text-align:left;vertical-align:top}</style><h1>${esc(titulo)}</h1>${cuerpo}</html>`,
  { status, headers: CABECERAS });

export const MOTIVOS = {
  suplantacion: "Se hace pasar por otra web o persona (phishing)", estafa: "Estafa o programa malicioso", menores: "Abuso sexual a menores",
  amenazas: "Amenazas, violencia o imágenes íntimas", terrorismo: "Contenido terrorista", ilegal: "Otro contenido ilegal", derechos: "Usa mi obra o mi marca sin permiso", otro: "Incumple las condiciones de uso",
};

// Nombre y correo no se piden para abuso sexual a menores, así que el formulario no los exige: lo comprueba el servidor.
export const denuncia = (env, url, fallo = "") => pagina("Denunciar una web",
  `${fallo ? `<p><strong>${esc(fallo)}</strong></p>` : ""}<form method="post" action="/denunciar">
<p><label>Dirección exacta de la página<br><input name="url" required maxlength="500" value="${esc(url)}" placeholder="https://nombre.${esc(env.DOMINIO)}/pagina"></label></p>
<p><label>Motivo<br><select name="motivo">${Object.entries(MOTIVOS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label></p>
<p><label>Qué pasa y por qué es ilegal o incumple las condiciones (si es tu obra o tu marca, cuál)<br><textarea name="detalle" rows="6" required maxlength="2000"></textarea></label></p>
<p><label>Tu nombre<br><input name="nombre" maxlength="120" autocomplete="name"></label></p>
<p><label>Tu correo<br><input name="correo" type="email" maxlength="254" autocomplete="email"></label></p>
<p><small>Nombre y correo son obligatorios salvo en abuso sexual a menores. Si hay peligro inmediato, llama antes al 112.</small></p>
<p><label><input type="checkbox" name="veraz" value="1" required> Creo de buena fe que lo que cuento es cierto y está completo</label></p>
<p><button>Enviar denuncia</button></p></form>${env.ABUSO_CORREO ? `<p>También por correo: ${esc(env.ABUSO_CORREO)}</p>` : ""}
<p><small>Intentamos actuar en 24 horas con phishing, programas maliciosos, menores, terrorismo, amenazas e imágenes íntimas, y en 72 horas con lo demás. Las órdenes de una autoridad, en el plazo que digan.</small></p>
<p><small><a href="/condiciones">Condiciones</a> · <a href="/privacidad">Privacidad</a> · <a href="/aviso-legal">Aviso legal</a></small></p>`,
  fallo ? 400 : 200);
