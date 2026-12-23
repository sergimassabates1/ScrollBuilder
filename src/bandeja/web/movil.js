"use strict";
// «Conectar un móvil»: el bloque con el QR en Ajustes → Acceso y el aviso de que un móvil se ha
// conectado. El código solo vive en memoria mientras el QR está en pantalla.
(function () {
  const { api, h, poner } = window.SBN;
  const M = { datos: null, abrirTailscale: null, qr: null, ocupado: false, error: "", hecho: false, reloj: null, sondeo: null, visto: "" };
  const nodo = h("div", { class: "mv", id: "aj-movil" });
  const aviso = h("div", { class: "mv-aviso", role: "status", hidden: "" });
  document.body.append(aviso);

  const yaVisto = (id) => { try { return M.visto === id || localStorage.getItem("sb.movil.visto") === id; } catch (_) { return M.visto === id; } };
  const boton = (texto, onclick, pri) => h("button", { class: `btn sm${pri ? " pri" : ""}`, type: "button", onclick }, texto);
  const texto = (t) => h("p", { class: "mv-t" }, t);
  const quedan = () => Math.max(0, Math.round((M.qr.caduca - Date.now()) / 1000));
  const reloj = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

  function parar() {
    clearInterval(M.reloj); clearInterval(M.sondeo);
    M.reloj = M.sondeo = null;
  }
  function cerrar() { parar(); M.qr = null; M.hecho = false; M.error = ""; pintar(); }

  async function generar() {
    if (M.ocupado) return;
    M.ocupado = true; M.error = ""; M.hecho = false; parar(); M.qr = null; pintar();
    try {
      const antes = await api("/api/movil");
      const r = await api("/api/movil", { metodo: "POST", cuerpo: {} });
      M.qr = { img: r.qr, host: r.host, caduca: Date.now() + r.quedan * 1000, previo: antes.conectado ? antes.conectado.id : "" };
      M.reloj = setInterval(tic, 1000);
      M.sondeo = setInterval(mirar, 3000);
    } catch (e) {
      M.error = e.status === 0 ? "Sin conexión con el PC: no se pudo crear el código." : (e.body && e.body.detalle) || "No se pudo crear el código.";
    } finally { M.ocupado = false; pintar(); }
  }

  function tic() {
    if (!M.qr) return;
    const s = quedan(), el = nodo.querySelector(".mv-quedan");
    if (el) el.textContent = reloj(s);
    if (!s) { parar(); pintar(); }
  }

  // ¿Se ha canjeado algún código? Pone el aviso y, si el QR está en pantalla, lo da por hecho.
  async function mirar() {
    if (!window.SBN.dentro()) return;
    let r;
    try { r = await api("/api/movil"); } catch (_) { return; }
    const c = r.conectado;
    if (!c) { aviso.hidden = true; return; }
    if (M.qr && c.id !== M.qr.previo) { parar(); M.qr = null; M.hecho = true; pintar(); }
    if (yaVisto(c.id)) { aviso.hidden = true; return; }
    const hora = new Date(c.at * 1000).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
    poner(aviso,
      h("span", {}, `Se ha conectado un móvil${c.aparato ? ` (${c.aparato})` : ""} a las ${hora}.`),
      boton("Entendido", async () => {
        M.visto = c.id; aviso.hidden = true;
        try { await api("/api/movil/visto", { metodo: "POST", cuerpo: { id: c.id } }); } catch (_) { /* vuelve a salir al recargar */ }
      }));
    aviso.hidden = false;
  }

  function contenido() {
    const d = M.datos;
    if (!d) return [];
    if (d.modo === "local") {
      return [texto("Para conectar un móvil, primero activa un acceso desde fuera; lo más fácil es Tailscale."),
        boton("Ver Tailscale", () => M.abrirTailscale())];
    }
    if (!d.hostMovil) return [texto("Cuando el acceso esté comprobado podrás conectar un móvil con un QR.")];
    if (M.qr && M.qr.host !== d.hostMovil) { parar(); M.qr = null; } // cambió la dirección: ese QR no sirve
    if (M.qr && quedan()) {
      return [
        h("img", { class: "mv-qr", src: M.qr.img, alt: "Código QR para conectar el móvil" }),
        h("div", { class: "mv-pie" },
          texto(d.modo === "tailscale" ? "Enciende Tailscale en el móvil y escanéalo con la cámara." : "Escanéalo con la cámara del móvil."),
          h("p", { class: "mv-t" }, "Caduca en ", h("span", { class: "mv-quedan" }, reloj(quedan())), ". Vale una sola vez: no lo compartas."),
          boton("Ocultar", cerrar)),
      ];
    }
    const out = [];
    if (M.hecho) out.push(texto("Móvil conectado."));
    else if (M.qr) out.push(texto("El código ha caducado."));
    if (M.error) out.push(h("p", { class: "mv-t mv-error", role: "alert" }, M.error));
    out.push(boton(M.ocupado ? "Creando el código…" : M.hecho ? "Conectar otro móvil" : M.qr ? "Generar otro" : "Conectar un móvil", generar, !M.hecho));
    return out;
  }
  function pintar() { poner(nodo, ...contenido()); }

  window.SBN.cada("movil", 15000, mirar);
  setTimeout(mirar, 2500);

  window.SBMOVIL = {
    nodo,
    // Lo llama ajustes-acceso.js con el estado del acceso y cómo abrir la fila de Tailscale.
    pintar(datos, abrirTailscale) { M.datos = datos; M.abrirTailscale = abrirTailscale; pintar(); },
  };
})();
