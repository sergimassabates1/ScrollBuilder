"use strict";
// La página que abre el QR: lee el código del fragmento, lo borra del historial y lo canjea por una
// sesión. El código no se guarda en el navegador ni viaja en ninguna dirección.
(function () {
  const codigo = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  const $ = (id) => document.getElementById(id);
  const estado = $("movil-estado"), reintentar = $("movil-reintentar"), entrar = $("movil-entrar");

  function fallo(texto, otraVez) {
    estado.textContent = texto;
    reintentar.hidden = !otraVez;
    entrar.hidden = false;
  }
  const NO_VALE = "Este código ya no vale. En el ordenador, abre Ajustes → Acceso → «Conectar un móvil» y escanea el nuevo.";

  async function canjear() {
    estado.textContent = "Conectando…";
    reintentar.hidden = true;
    entrar.hidden = true;
    let r, cuerpo = {};
    try {
      r = await fetch("/movil/canje", { method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" }, body: JSON.stringify({ codigo }) });
    } catch (_) { fallo("No llego al equipo. Revisa la conexión del móvil.", true); return; }
    try { cuerpo = await r.json(); } catch (_) { /* sin cuerpo */ }
    if (r.ok) {
      try {
        const aviso = r.headers.get("x-movil-aviso");
        if (aviso) localStorage.setItem("sb.movil.visto", aviso); // el aviso es para los demás equipos
      } catch (_) { /* sin almacenamiento */ }
      estado.textContent = "Conectado.";
      location.replace("/");
      return;
    }
    if (r.status === 429) fallo(cuerpo.error || "Demasiados intentos. Prueba en 15 minutos.");
    else if (r.status === 400 || r.status === 401) fallo(NO_VALE);
    else fallo("El equipo no ha podido conectar. Prueba otra vez.", true);
  }

  reintentar.addEventListener("click", canjear);
  if (codigo) canjear(); else fallo(NO_VALE);
})();
