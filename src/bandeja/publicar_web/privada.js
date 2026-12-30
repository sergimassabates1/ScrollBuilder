"use strict";
// El marco de una web privada (`/w/<proyecto>/…`). La web va dentro, aislada; cada página la pide este marco, que es
// quien lleva la sesión. Ella solo puede pedir tres cosas: ir a otra página suya, abrir un enlace de fuera y el título.
(function () {
  const sitio = document.getElementById("marco");
  const base = /^\/w\/[^/]+\//.exec(location.pathname)[0];
  let marco = null, turno = 0;

  // Instalada como app no hay barra del navegador: sin esto, desde la web no se vuelve.
  if (navigator.standalone || matchMedia("(display-mode: standalone), (display-mode: fullscreen), (display-mode: minimal-ui)").matches) {
    const nav = document.createElement("nav"), a = document.createElement("a");
    nav.className = "marco-barra";
    a.href = "/"; a.textContent = "‹ Scroll Builder";
    nav.append(a);
    document.body.classList.add("instalada");
    document.body.prepend(nav);
  }

  function avisar(titulo, texto, salida) {
    marco = null;
    const h = document.createElement("h1"), p = document.createElement("p");
    h.textContent = titulo; p.textContent = texto;
    const caja = document.createElement("div");
    caja.className = "marco-aviso"; caja.append(h, p, salida || aLaApp("/"));
    sitio.replaceChildren(caja);
  }
  function aLaApp(href) {
    const a = document.createElement("a");
    a.className = "btn pri"; a.href = href; a.textContent = "Abrir Scroll Builder";
    return a;
  }
  function boton(texto, fn) {
    const b = document.createElement("button");
    b.className = "btn pri"; b.type = "button"; b.textContent = texto;
    b.addEventListener("click", () => fn(b));
    return b;
  }
  // La página pedida no se puede enseñar: se sale por el inicio de la web o, si es el inicio, por la app.
  function sinPagina(titulo, texto) {
    if (location.pathname === base) return avisar(titulo, texto);
    avisar(titulo, texto, boton("Ir al inicio de tu web", () => { history.pushState(null, "", base); ver(); }));
  }

  // La web no abre nada sola: la dirección va en la pantalla y sale con el toque de la persona, aquí.
  function preguntar(u) {
    if (document.querySelector("dialog.marco-salir")) return;
    const d = document.createElement("dialog"), h = document.createElement("h2"), p = document.createElement("p");
    d.className = "marco-salir";
    h.textContent = "Este enlace sale de tu web";
    p.textContent = u.href.length > 160 ? `${u.href.slice(0, 160)}…` : u.href;
    const abrir = document.createElement("a"), no = document.createElement("button");
    // La web elige cuándo sale esto: el foco va a «Cancelar» y «Abrir» tarda en valer, para que no lo acepte un
    // Enter o un segundo clic que iban para ella.
    setTimeout(() => { abrir.href = u.href; }, 800);
    no.autofocus = true;
    abrir.className = "btn pri"; abrir.target = "_blank"; abrir.rel = "noopener noreferrer"; abrir.textContent = "Abrir";
    no.className = "btn"; no.type = "button"; no.textContent = "Cancelar";
    abrir.addEventListener("click", () => setTimeout(() => d.close()));
    no.addEventListener("click", () => d.close());
    d.addEventListener("close", () => d.remove());
    d.append(h, p, abrir, no);
    document.body.append(d);
    d.showModal();
  }

  async function ver() {
    const este = ++turno, ruta = location.pathname.slice(base.length), ancla = location.hash;
    let r = null;
    try { r = await fetch(`${base}_estado`, { cache: "no-store", signal: AbortSignal.timeout(15000) }); } catch (_) { /* sin red */ }
    if (este !== turno) return;
    if (!r || r.status >= 500) {
      return avisar("Tu ordenador no contesta", "Enciéndelo y vuelve a probar.", boton("Reintentar", (b) => { b.disabled = true; b.textContent = "Probando…"; ver(); }));
    }
    // La app, al entrar, vuelve aquí (`volver`).
    if (r.status === 401) return avisar("Entra para verla", "Esta web es privada. Entra en tu Scroll Builder y se abre sola.", aLaApp(`/?volver=${encodeURIComponent(location.pathname + location.hash)}`));
    if (!r.ok) return avisar("Aquí no hay nada", "Esta web aún no tiene enlace.");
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
    else if (d.sb === "falta") sinPagina("Esta página no está en tu web", "Puede que el enlace sea de una versión anterior.");
    else if (d.sb === "pesa") sinPagina("Esta página pesa demasiado", "Pasa de 40 MB y aquí no se abre.");
    else if (d.sb === "ir") {
      // Nunca fuera de `/w/<proyecto>/`, venga lo que venga de la web.
      const u = new URL(base + String(d.ruta || "").replace(/^\/+/, ""), location.origin);
      u.hash = String(d.ancla || "");
      if (u.origin !== location.origin || !u.pathname.startsWith(base)) return;
      history.pushState(null, "", u.href);
      ver();
    } else if (d.sb === "fuera") {
      let u;
      try { u = new URL(String(d.url)); } catch (_) { return; }
      if (["https:", "http:", "mailto:", "tel:"].includes(u.protocol) && u.origin !== location.origin) preguntar(u);
    }
  });
  addEventListener("popstate", ver);
  ver();
})();
