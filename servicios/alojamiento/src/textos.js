// Condiciones, encargo, privacidad y aviso legal (borradores de SB-661). Cambiar el texto que se acepta pide
// subir VERSION: cada instalación vuelve a aceptar antes de publicar. Los datos del titular son variables del
// Worker: el repo es público. Sin ellos no se publica nada.
import { pagina } from "./paginas.js";
import { esc } from "./util.js";

export const VERSION = "2026-12-29";
const TITULAR = ["TITULAR_NOMBRE", "TITULAR_NIF", "TITULAR_DOMICILIO", "TITULAR_CORREO", "ABUSO_CORREO"];
export const completo = (env) => TITULAR.every((v) => String(env[v] || "").trim());

export const vigentes = (env, api) => ({
  version: VERSION, condiciones: `${api}/condiciones`, encargo: `${api}/condiciones#encargo`,
  privacidad: `${api}/privacidad`, aviso_legal: `${api}/aviso-legal`, edad_minima: 18, cierre: env.CIERRE || null,
});

const lista = (l) => `<ul>${l.map((x) => `<li>${x}</li>`).join("")}</ul>`;
const titular = (env) => {
  const v = (k) => esc(env[k] || "[pendiente]");
  return `${v("TITULAR_NOMBRE")}, NIF ${v("TITULAR_NIF")}, ${v("TITULAR_DOMICILIO")}, ${v("TITULAR_CORREO")}`;
};
const buzon = (env) => esc(env.ABUSO_CORREO || "[pendiente]");
const enlaces = `<hr><p><a href="/condiciones">Condiciones</a> · <a href="/privacidad">Privacidad</a> · <a href="/aviso-legal">Aviso legal</a> · <a href="/denunciar">Denunciar una web</a></p>`;

const condiciones = (env) => `<p>Versión ${VERSION}</p>
<h2>1. Quién responde</h2><p>${titular(env)}. Contacto para ti, para quien denuncie y para autoridades: ${buzon(env)}. Lo lee una persona. Idiomas: español e inglés.</p>
<h2>2. Qué es</h2><p>Una beta gratuita que aloja la web que tú publicas: solo ficheros estáticos. Tu código sigue en tu equipo. Puede fallar, cambiar o cerrarse. Si la cerramos, te avisamos en la app con 30 días, salvo que la ley o nuestro proveedor obliguen a antes. Guarda tu propia copia.</p>
<h2>3. Quién puede usarlo</h2><p>Mayores de 18 años. Si publicas para una empresa, tienes permiso para aceptar en su nombre.</p>
<h2>4. Tu web es tuya, y tuya la responsabilidad</h2><p>Conservas tus derechos. Nos das permiso, solo para alojarla y mostrarla, para guardar, copiar y servir tus ficheros. Garantizas que puedes publicarlos. Si tu web es una actividad económica, pones tu aviso legal y tu aviso de privacidad.</p>
<h2>5. Qué no se puede publicar</h2>${lista([
  "Nada ilegal, ni contenido de abuso sexual infantil, trata, terrorismo, violencia o amenazas.",
  "Nada que se haga pasar por otra persona, empresa, banco o administración; ni páginas que pidan contraseñas, tarjetas o claves de otros.",
  "Programas maliciosos, descargas trampa, minado, ataques o envío masivo.",
  "Obras, marcas o fotos de otros sin permiso.",
  "Datos personales de terceros sin base legal; y en ningún caso datos de salud, religión, orientación sexual, ideología, biometría o de menores.",
  "Imágenes íntimas sin consentimiento, acoso, odio o difamación.",
  "Vídeo, audio o descargas grandes, ni usarlo como almacén de ficheros.",
  "Nombres de dirección engañosos o de marcas o personas ajenas.",
  "Recoger pagos con tarjeta en la propia página.",
])}<p>Además, valen las condiciones de Cloudflare, que es quien aloja.</p>
<h2>6. Formularios</h2><p>No recibimos ni guardamos lo que escriban tus visitantes. Si pones un formulario de otro servicio, el responsable eres tú, con ese servicio.</p>
<h2>7. Qué podemos hacer</h2><p>No revisamos las webs antes de publicarlas. Con una denuncia, una orden de una autoridad o un riesgo claro podemos dejar de mostrar una web, bloquear tu instalación o cortar el servicio. Te diremos qué, por qué y cómo reclamar (<a href="/denunciar">denuncia y retirada</a>). Quien decide es una persona; si algún día se decide de forma automática, se dirá.</p>
<h2>8. Límites</h2><p>Topes de tamaño, número de webs y publicaciones: los que muestra la app. No garantizamos que esté siempre disponible. En lo que la ley permita, no respondemos de lucro cesante ni de pérdidas indirectas. Esto no limita lo que la ley no deja limitar (dolo, daños a las personas, derechos de consumidores).</p>
<h2>9. Cambios, ley y final</h2><p>Los cambios importantes se avisan en la app antes de aplicarse; si no te valen, borra tu web. Ley española. Si eres consumidor, los juzgados de tu domicilio. Puedes borrar y exportar tu web cuando quieras.</p>
<h2 id="encargo">Anexo A · Encargo de tratamiento (RGPD, art. 28)</h2><p>Aplica cuando tu web contiene datos personales. Tú eres responsable; nosotros, encargado.</p>${lista([
  "<strong>Objeto y duración:</strong> alojar y servir tu web mientras esté publicada.",
  "<strong>Datos y personas:</strong> los que incluyas en tus ficheros, y datos técnicos de tus visitantes (IP, navegador, hora, página pedida).",
  "<strong>Instrucciones:</strong> solo hacemos lo que pides con la app y estas condiciones. Si la ley nos obliga a otra cosa, te lo decimos salvo prohibición. Si creemos que una instrucción es ilegal, te avisamos.",
  "<strong>Confidencialidad y seguridad:</strong> quien acceda está obligado a reserva; cifrado en tránsito, acceso limitado y registro (art. 32).",
  "<strong>Subencargados:</strong> Cloudflare, Inc. (alojamiento y red), con su acuerdo de datos; puede tratar datos fuera de la UE con las garantías que allí se describen. Los ficheros se guardan con jurisdicción UE. Autorizas este; avisaremos de cambios con 30 días y puedes oponerte borrando tu web.",
  "<strong>Ayuda:</strong> te ayudamos con peticiones de derechos, brechas (te avisamos sin demora) y evaluaciones de impacto.",
  "<strong>Al acabar:</strong> puedes exportar; después borramos, salvo lo que la ley o una orden obliguen a conservar.",
  "<strong>Demostrarlo:</strong> te damos la información necesaria y permitimos auditorías razonables.",
])}
<h2>Aviso legal para tu web (plantilla)</h2><p>«Titular: [nombre o razón social] · NIF [ ] · [domicilio] · [correo] · [datos de registro, si los hay]. Si recoges datos: quién los trata, para qué, con qué base, cuánto tiempo, a quién van y cómo ejercer tus derechos.»</p>`;

// Cada fila dice lo que el código hace de verdad: aquí no se guardan IP ni registros de visitas.
const privacidad = (env) => `<p>Versión ${VERSION}. Responsable: ${titular(env)}.</p>
<table><tr><th>Datos</th><th>Para qué</th><th>Base</th><th>Cuánto</th></tr>${[
  ["Identificador de instalación, tus webs y la hora de cada publicación", "Prestar el servicio", "Contrato (6.1.b)", "Mientras haya web"],
  ["Huella cifrada de tu red (no la IP) para los topes de altas y denuncias", "Seguridad y abuso", "Interés legítimo (6.1.f)", "Un día"],
  ["Visitas a las webs (IP, navegador, página): las trata Cloudflare para servirlas y protegerlas; no guardamos registros propios", "Servir la web y seguridad", "Interés legítimo (6.1.f)", "Lo que fije Cloudflare"],
  ["Denuncias: nombre, correo, texto y decisión", "Atenderlas y demostrarlo", "Obligación legal (6.1.c)", "3 años"],
  ["Versión de condiciones aceptada y fecha", "Demostrar la aceptación", "Contrato", "Mientras haya web y 3 años"],
].map((f) => `<tr>${f.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>
<p>Destinatarios: Cloudflare${env.RESEND_CLAVE ? ", Resend (envío de correos)" : ""} y las autoridades cuando lo exija la ley. Sin decisiones automatizadas ni perfiles. Puedes pedir acceso, rectificación, supresión, limitación, portabilidad u oponerte en ${buzon(env)}, y reclamar ante la Agencia Española de Protección de Datos.</p>`;

const aviso = (env) => `<p>Titular: ${titular(env)}.</p><p>Contacto para usuarios, denuncias y autoridades: ${buzon(env)}. Lo lee una persona. Idiomas: español e inglés.</p>`;

const PAGINAS = {
  "/condiciones": ["Condiciones de uso", condiciones],
  "/privacidad": ["Privacidad", privacidad],
  "/aviso-legal": ["Aviso legal", aviso],
};
export const legal = (env, ruta) => (Object.hasOwn(PAGINAS, ruta) ? pagina(PAGINAS[ruta][0], PAGINAS[ruta][1](env) + enlaces) : null);
export { enlaces };
