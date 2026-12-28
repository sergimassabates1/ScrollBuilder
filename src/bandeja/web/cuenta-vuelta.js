"use strict";
// La página a la que vuelve el servicio de cuentas: lee el código del fragmento, lo borra del historial y
// lo canjea. Si está encendido en Ajustes → Cuenta, un dispositivo nuevo pide además la contraseña, una sola vez.
(function () {
  const datos = new URLSearchParams(location.hash.slice(1));
  history.replaceState(null, "", location.pathname);
  const $ = (id) => document.getElementById(id);
  const estado = $("cuenta-estado"), error = $("cuenta-error"), seguir = $("cuenta-seguir"), pass = $("cuenta-pass"), campo = pass.querySelector("input");

  const dentro = () => { estado.textContent = "Dentro."; location.replace("/"); };
  function fallo(texto) { estado.textContent = ""; error.textContent = texto; $("cuenta-salir").hidden = false; }

  async function mandar(ruta, cuerpo) {
    const r = await fetch(ruta, { method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" }, body: JSON.stringify(cuerpo) });
    return { status: r.status, ok: r.ok, ...(await r.json().catch(() => ({}))) };
  }

  async function canjear() {
    let r;
    try { r = await mandar("/cuenta/canje", { codigo: datos.get("codigo"), estado: datos.get("estado") }); }
    catch (_) { fallo("No llego al equipo. Revisa la conexión y prueba otra vez."); return; }
    if (!r.ok) { fallo(r.error || "No se ha podido entrar. Prueba otra vez."); return; }
    if (r.falta !== "password") { dentro(); return; }
    estado.textContent = "Es la primera vez que entras desde este dispositivo. Escribe la contraseña de tu Scroll Builder; no te la volverá a pedir aquí.";
    pass.hidden = seguir.hidden = false;
    campo.required = true;
    campo.focus();
  }

  $("cuenta-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (pass.hidden || seguir.disabled) return;
    error.textContent = "";
    seguir.disabled = true;
    try {
      const r = await mandar("/cuenta/confirmar", { password: campo.value });
      if (r.ok) { dentro(); return; }
      if (r.status === 400) { pass.hidden = seguir.hidden = true; fallo(r.error); return; } // caducó: hay que empezar de nuevo
      error.textContent = r.error || "No se ha podido entrar.";
      campo.select();
    } catch (_) { error.textContent = "No llego al equipo. Prueba otra vez."; }
    finally { seguir.disabled = false; }
  });

  if (datos.get("codigo") && datos.get("estado")) canjear();
  else fallo("Esta dirección ya no vale. Vuelve a tu Scroll Builder y entra otra vez.");
})();
