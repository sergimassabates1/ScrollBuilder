"use strict";
// El marco de una web privada (`/w/<proyecto>/…`). La web va dentro, aislada; cada página la pide este marco, que es
// quien lleva la sesión. Ella solo puede pedir tres cosas: ir a otra página suya, abrir un enlace de fuera y el título.
(function () {
  const sitio = document.getElementById("marco");
  const base = /^\/w\/[^/]+\//.exec(location.pathname)[0];
  let marco = null, turno = 0;

  function avisar(titulo, texto) {
    marco = null;
    const h = document.createElement("h1"), p = document.createElement("p"), a = document.createElement("a");
    h.textContent = titulo; p.textContent = texto;
    a.className = "btn pri"; a.href = "/"; a.textContent = "Abrir Scroll Builder";
    const caja = document.createElement("div");
    caja.className = "marco-aviso"; caja.append(h, p, a);
    sitio.replaceChildren(caja);
  }

  async function ver() {
    const este = ++turno, ruta = location.pathname.slice(base.length), ancla = location.hash;
    let r = null;
    try { r = await fetch(`${base}_estado`, { cache: "no-store" }); } catch (_) { /* sin red */ }
    if (este !== turno) return;
    if (!r || r.status >= 500) return avisar("Tu ordenador no contesta", "Enciéndelo y vuelve a probar.");
    if (r.status === 401) return avisar("Entra para verla", "Esta web es privada. Entra en tu Scroll Builder y abre otra vez este enlace.");
    if (!r.ok) return avisar("Aquí no hay nada", "Esta web aún no está publicada.");
    // Un marco nuevo cada vez: así «atrás» del navegador no recorre además el historial de dentro.
    const nuevo = document.createElement("iframe");
    nuevo.setAttribute("sandbox", "allow-scripts");
    nuevo.title = "Tu web";
    nuevo.src = `${base}_pagina?f=${encodeURIComponent(ruta)}${ancla}`;
    marco = nuevo;
    sitio.replaceChildren(nuevo);
  }

  addEventListener("message", (e) => {
    if (!marco || e.source !== marco.contentWindow || !e.data) return;
    const d = e.data;
    if (d.sb === "titulo" && d.titulo) document.title = String(d.titulo).slice(0, 80);
    else if (d.sb === "ir") {
      // Nunca fuera de `/w/<proyecto>/`, venga lo que venga de la web.
      const u = new URL(base + String(d.ruta || "").replace(/^\/+/, ""), location.origin);
      if (!u.pathname.startsWith(base)) return;
      history.pushState(null, "", u.pathname + String(d.ancla || ""));
      ver();
    } else if (d.sb === "fuera") {
      let u;
      try { u = new URL(String(d.url)); } catch (_) { return; }
      if (["https:", "http:", "mailto:", "tel:"].includes(u.protocol) && u.origin !== location.origin) window.open(u.href, "_blank", "noopener,noreferrer");
    }
  });
  addEventListener("popstate", ver);
  ver();
})();
