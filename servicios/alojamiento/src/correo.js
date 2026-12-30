// Acuses, decisiones y avisos. Resend (como el servicio de cuentas) o el enlace `CORREO` si existe. Sin
// remitente o sin ninguno de los dos no se envía nada: la referencia sale igualmente en pantalla.
export async function enviar(env, para, subject, text) {
  if (!para || !env.REMITENTE) return;
  if (env.RESEND_CLAVE) {
    const r = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { authorization: `Bearer ${env.RESEND_CLAVE}`, "content-type": "application/json" },
      // Responder al correo es reclamar: llega al buzón, no al remitente.
      body: JSON.stringify({ from: env.REMITENTE, to: [para], subject, text, ...(env.ABUSO_CORREO && { reply_to: env.ABUSO_CORREO }) }),
    });
    if (!r.ok) throw new Error(`Resend responde ${r.status}`);
  } else if (env.CORREO) await env.CORREO.send({ from: env.REMITENTE, to: para, subject, text });
}
