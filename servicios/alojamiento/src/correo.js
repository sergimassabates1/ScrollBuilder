// Acuses, decisiones y avisos, por el envío de correo de Cloudflare (enlace `CORREO`): no entra ningún otro
// encargado. Sin remitente o sin el enlace no se envía nada: la referencia sale igualmente en pantalla.
export async function enviar(env, para, subject, text) {
  if (!para || !env.REMITENTE || !env.CORREO) return;
  // Responder al correo es reclamar: llega al buzón, no al remitente.
  await env.CORREO.send({ from: env.REMITENTE, to: para, subject, text, ...(env.ABUSO_CORREO && { replyTo: env.ABUSO_CORREO }) });
}
