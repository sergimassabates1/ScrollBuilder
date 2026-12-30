// Condiciones, encargo, privacidad y aviso legal (borradores de SB-661). Cambiar el texto que se acepta pide
// subir VERSION: cada instalación vuelve a aceptar antes de publicar. Los datos del titular son variables del
// Worker: el repo es público. Sin ellos no se publica nada.
import { pagina } from "./paginas.js";
import { esc } from "./util.js";

export const VERSION = "2026-12-30";
const TITULAR = ["TITULAR_NOMBRE", "TITULAR_NIF", "TITULAR_DOMICILIO", "TITULAR_CORREO", "ABUSO_CORREO", "ORDENES_CORREO"];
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
// Punto de contacto para órdenes de retirada (Reglamento (UE) 2021/784, art. 15): público y en sus idiomas.
const ordenes = (env) => `<h2>Órdenes de retirada de contenido terrorista · Terrorist content removal orders</h2>
<p>Punto de contacto para autoridades competentes (Reglamento (UE) 2021/784, art. 15), por correo y a cualquier hora: <strong>${esc(env.ORDENES_CORREO || "[pendiente]")}</strong>. Idiomas: español o inglés, para la orden y para lo que la siga. No sirve para denuncias de particulares.</p>
<p lang="en">Contact point for competent authorities (Regulation (EU) 2021/784, art. 15), by email at any time: <strong>${esc(env.ORDENES_CORREO || "[pending]")}</strong>. Languages: Spanish or English, for the order and any follow-up. Not for reports from the public.</p>`;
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
  "Pornografía, desnudos sexuales o anuncio de servicios sexuales.",
  "Promoción del suicidio, las autolesiones o los trastornos alimentarios.",
  "Venta de drogas, armas, falsificaciones o artículos robados; juego sin licencia.",
  "Imágenes, vídeos o voces falsas (también hechas con IA) que hagan pasar por real lo que una persona no dijo ni hizo.",
  "Vídeo, audio o descargas grandes, ni usarlo como almacén de ficheros.",
  "Nombres de dirección engañosos o de marcas o personas ajenas.",
  "Recoger pagos con tarjeta en la propia página.",
])}<p>Vale igual si el contenido lo ha generado una IA: tú lo publicas y respondes de él.</p>
<p><strong>Contenido terrorista (Reglamento (UE) 2021/784).</strong> Está prohibido. Cumplimos las órdenes de retirada de las autoridades en una hora como máximo, conservamos lo retirado seis meses sin mostrarlo (más si una autoridad o un juez lo pide) y te informamos, con derecho a pedir los motivos o copia de la orden y a recurrirla. La autoridad puede prohibirnos avisarte durante seis semanas, prorrogables otras seis. No usamos medios automáticos para detectarlo.</p>
<p>Además, valen las condiciones de Cloudflare, que es quien aloja.</p>
<h2>6. Formularios</h2><p>No recibimos ni guardamos lo que escriban tus visitantes. Si pones un formulario de otro servicio, el responsable eres tú, con ese servicio.</p>
<h2>7. Qué podemos hacer</h2><p>No revisamos las webs antes de publicarlas. Con una denuncia, una orden de una autoridad o un riesgo claro podemos dejar de mostrar una web, bloquear tu instalación o cortar el servicio. En los casos graves actuamos de inmediato y sin aviso previo. Te diremos qué, por qué y cómo reclamar, salvo que la ley o una autoridad lo prohíban (<a href="/denunciar">denuncia y retirada</a>). Quien decide es una persona; si algún día se decide de forma automática, se dirá.</p>
<h2>8. Límites</h2><p>Topes de tamaño, número de webs y publicaciones: los que muestra la app. No garantizamos que esté siempre disponible. En lo que la ley permita, no respondemos de lucro cesante ni de pérdidas indirectas. Esto no limita lo que la ley no deja limitar (dolo, daños a las personas, derechos de consumidores).</p>
<h2>9. Cambios, ley y final</h2><p>Los cambios importantes se avisan en la app antes de aplicarse; si no te valen, borra tu web. Ley española. Si eres consumidor, los juzgados de tu domicilio. Puedes borrar y exportar tu web cuando quieras, salvo lo retirado, que no se borra mientras dure su plazo (lo retirado por terrorismo o abuso a menores tampoco se descarga), y una instalación bloqueada, que solo puede leer y exportar.</p>
<h2 id="encargo">Anexo A · Encargo de tratamiento (RGPD, art. 28)</h2><p>Aplica cuando tu web contiene datos personales. Tú eres responsable; nosotros, encargado.</p>${lista([
  "<strong>Objeto y duración:</strong> alojar y servir tu web mientras esté publicada.",
  "<strong>Datos y personas:</strong> los que incluyas en tus ficheros, y datos técnicos de tus visitantes (IP, navegador, hora, página pedida).",
  "<strong>Instrucciones:</strong> solo hacemos lo que pides con la app y estas condiciones. Si la ley nos obliga a otra cosa, te lo decimos salvo prohibición. Esto incluye las salidas de datos fuera de la UE que se describen en «Subencargados». Si creemos que una instrucción es ilegal, te avisamos.",
  "<strong>Confidencialidad y seguridad:</strong> quien acceda está obligado a reserva; cifrado en tránsito, acceso limitado a quien lleva el servicio (cuenta de alojamiento con verificación en dos pasos y panel con clave propia) y ficheros guardados con jurisdicción UE (art. 32). No guardamos registros de las visitas.",
  "<strong>Subencargados:</strong> Cloudflare, Inc. (alojamiento y red), con su acuerdo de datos; puede tratar datos fuera de la UE con las garantías que se explican en la <a href='/privacidad'>privacidad</a>. Los ficheros se guardan con jurisdicción UE. Autorizas este; avisaremos de cambios con 30 días y puedes oponerte borrando tu web.",
  "<strong>Ayuda:</strong> te ayudamos con peticiones de derechos, brechas (te avisamos sin demora) y evaluaciones de impacto.",
  "<strong>Al acabar:</strong> puedes exportar; después borramos, salvo lo que la ley o una orden obliguen a conservar (lo retirado, 6 meses).",
  "<strong>Demostrarlo:</strong> te damos la información necesaria y permitimos auditorías razonables.",
])}
<h2>Aviso legal para tu web (plantilla)</h2><p>«Titular: [nombre o razón social] · NIF [ ] · [domicilio] · [correo] · [datos de registro, si los hay]. Si recoges datos: quién los trata, para qué, con qué base, cuánto tiempo, a quién van y cómo ejercer tus derechos.»</p>`;

// Cada fila dice lo que el código hace de verdad: aquí no se guardan IP ni registros de visitas.
const privacidad = (env) => `<p>Versión ${VERSION}. Responsable: ${titular(env)}.</p>
<p>Esto cubre a quien publica y a quien denuncia.</p>
<table><tr><th>Datos</th><th>Para qué</th><th>Base</th><th>Cuánto</th></tr>${[
  ["Identificador de instalación, tus webs y la hora de cada publicación", "Prestar el servicio", "Contrato (6.1.b)", "Mientras tengas cuenta; el nombre de una web publicada queda reservado después"],
  ["Versión de condiciones aceptada y fecha", "Demostrar la aceptación", "Contrato (6.1.b)", "Mientras tengas cuenta y 3 años más"],
  ["Huella cifrada de tu red (no la IP) para los topes de altas y denuncias", "Seguridad y abuso", "Interés legítimo (6.1.f)", "Hasta el día siguiente"],
  ["Denuncias: nombre, correo, dirección denunciada y texto", "Atenderlas y demostrarlo", "Obligación legal (6.1.c)", "3 años"],
  ["Decisiones de retirada: web, motivo y hechos", "Dar los motivos y demostrarlo", "Obligación legal (6.1.c)", "3 años"],
  ["Web retirada por denuncia o revisión propia", "Resolver reclamaciones y defendernos", "Interés legítimo (6.1.f)", "6 meses, sin mostrarla, aunque borres la cuenta; más si una autoridad manda conservarla"],
  ["Contenido terrorista retirado y sus datos (instalación y registro de publicación)", "Recursos y reclamaciones; prevenir e investigar delitos de terrorismo", "Obligación legal (6.1.c; Reglamento (UE) 2021/784, art. 6)", "6 meses desde la retirada, aunque borres la web; el contenido, más si una autoridad o un juez lo pide"],
].map((f) => `<tr>${f.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>
<p><strong>Visitas a las webs publicadas.</strong> La IP, el navegador y la página pedida los trata Cloudflare para servir la web y protegerla. Para servirla actuamos por encargo de quien publica, que es el responsable (<a href="/condiciones#encargo">anexo A</a>). No guardamos registros de visitas.</p>
<p>Para denunciar hacen falta tu nombre y tu correo (en abuso sexual a menores son opcionales); sin lo demás que pide el formulario no podemos tramitarla. Para publicar hay que aceptar las condiciones.</p>
<p>Destinatarios: Cloudflare (alojamiento, red y envío de correos), el proveedor del buzón de contacto y las autoridades cuando lo exija la ley. Sin decisiones automatizadas ni perfiles.</p>
<p><strong>Datos fuera de la UE.</strong> Cloudflare, Inc. es una empresa de Estados Unidos con una red mundial: tus datos pueden salir del Espacio Económico Europeo. Los ficheros de las webs se guardan con jurisdicción UE, pero eso no impide que su red o su soporte los traten fuera. Para Estados Unidos, Cloudflare declara estar adherida al Marco de Privacidad de Datos UE-EE. UU., que tiene decisión de adecuación de la Comisión (Decisión (UE) 2023/1795). Si esa vía dejara de valer, y para los países sin decisión de adecuación, se aplican las cláusulas contractuales tipo (Decisión (UE) 2021/914). Puedes ver y copiar esas garantías en el <a href="https://www.cloudflare.com/cloudflare-customer-dpa/">acuerdo de datos de Cloudflare</a> (apartado 6) o pedírnoslas.</p>
<p>Puedes pedir acceso, rectificación, supresión, limitación, portabilidad u oponerte en ${buzon(env)}, y reclamar ante la Agencia Española de Protección de Datos.</p>`;

const aviso = (env) => `<p>Titular: ${titular(env)}.</p><p>Contacto para usuarios, denuncias y autoridades: ${buzon(env)}. Lo lee una persona. Idiomas: español e inglés.</p>${ordenes(env)}`;

const PAGINAS = {
  "/condiciones": ["Condiciones de uso", condiciones],
  "/privacidad": ["Privacidad", privacidad],
  "/aviso-legal": ["Aviso legal", aviso],
};
export const legal = (env, ruta) => (Object.hasOwn(PAGINAS, ruta) ? pagina(PAGINAS[ruta][0], PAGINAS[ruta][1](env) + enlaces) : null);
export { enlaces };
