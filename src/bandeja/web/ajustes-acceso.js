"use strict";
// Vista «Ajustes → Acceso» de la bandeja: por dónde se abre la bandeja
// además de este equipo. Tres filas apiladas, de menos a más esfuerzo: Solo este equipo, Tailscale y
// Cloudflare. Estilo: bordes duros, sin sombras ni degradados; el trazo de la izquierda es de
// puntos mientras el acceso está a medias y se clava sólido cuando la comprobación vuelve entera.
// La idea: «Activo» solo sale con la prueba (responde desde fuera y pide contraseña) y con su hora.
// Todo texto con textContent (CSP). El nodo es persistente: no se repinta al cambiar de vista.
(function () {
  const { api, h, poner } = window.SBN;
  const S = {
    datos: null, error: "", abierta: null, tocada: false, token: "", mostrar: false, host: "", ocupado: null,
    err: null, aviso: "", copiada: "", pasos: {}, rotar: false, nuevoToken: "", cuando: 0, sondeo: null, clava: null,
    emerge: null, cambiando: false,
  };

  const quieto = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const LOCALES = ["localhost", "127.0.0.1", "[::1]", "::1"];
  const hora = (iso) => { const t = new Date(iso); return isNaN(t) ? "" : t.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }); };
  const https = (u) => (/^https:\/\/[^\s]+$/.test(String(u || "")) ? u : null);
  const sinToken = (t) => String(t || "").replace(/eyJ[A-Za-z0-9_=+/.-]{12,}/g, "…");
  const puerto = () => { const m = /:(\d+)/.exec((S.datos && S.datos.local.url) || ""); return m ? m[1] : "8790"; };

  const nodo = h("section", { class: "aj-ac", id: "aj-acceso", "aria-label": "Acceso" });
  const resumen = h("p", { class: "aj-resumen", role: "status" });
  const nota = h("p", { class: "aj-ac-nota" }, "Desde fuera de este equipo te pedirá usuario y contraseña o, si la vinculaste, tu cuenta.");
  const cabeza = h("header", { class: "aj-cab" }, h("div", { class: "aj-cab-t" }, h("h2", {}, "Acceso"), resumen, nota));
  const lista = h("div", { class: "aj-ac-lista" });
  const vivo = h("p", { class: "aj-ac-vivo", role: "status", "aria-live": "polite" });
  const dialogo = h("dialog", { class: "aj-ac-dialogo", "aria-labelledby": "aj-ac-dlg-t" });
  nodo.append(cabeza, lista, vivo, dialogo);

  // --- qué fila es cuál ---------------------------------------------------------------------------

  const comp = () => (S.datos && S.datos.comprobacion) || null;
  const tsViejo = () => !!(S.datos.anterior && S.datos.anterior.modo === "tailscale");
  const cfViejo = () => !!(S.datos.anterior && S.datos.anterior.modo === "cloudflare");

  // Lo que está abierto ahora mismo desde fuera (la cabecera y las filas dicen lo mismo a partir de aquí).
  function abierto() {
    const d = S.datos, cf = d.cloudflare, c = comp();
    if (d.modo === "tailscale") return { k: "tailscale" };
    if (d.modo === "cloudflare") {
      if (cf.temporal) return { k: "temporal" };
      if (cf.host && c && c.estado === "ok") return { k: "cloudflare", host: cf.host };
      if (cf.hostPrevio) return { k: "cloudflare", host: cf.hostPrevio }; // la vieja sigue hasta que la nueva responda
      if (tsViejo()) return { k: "tailscale" };
    }
    return { k: "local" };
  }

  function dondeEstoy() {
    const d = S.datos, aqui = location.hostname;
    if (!d) return null;
    if (LOCALES.includes(aqui)) return "local";
    if (d.tailscale.dns && aqui === d.tailscale.dns && (d.modo === "tailscale" || tsViejo())) return "tailscale";
    if (d.cloudflare.host && aqui === d.cloudflare.host) return "cloudflare";
    if (d.cloudflare.hostPrevio && aqui === d.cloudflare.hostPrevio) return "cloudflare";
    if (d.anterior && d.anterior.host === aqui) return d.anterior.modo;
    return null;
  }

  // El estado de cada fila: etiqueta, rasgo del trazo (sólido / puntos / nada) y si es un error.
  function estadoFila(id) {
    const d = S.datos, c = comp();
    const aqui = dondeEstoy() === id ? " · ESTÁS AQUÍ" : "";
    if (id === "local") return abierto().k === "local" ? { txt: /*tr*/`ACTIVO${aqui}`, trazo: "solido" } : { txt: aqui ? aqui.slice(3) : "", trazo: "" };
    if (id === "tailscale") {
      if (d.modo === "tailscale") {
        if (!c || c.estado === "comprobando") return { txt: /*tr*/"ACTIVANDO", trazo: "puntos" };
        if (c.estado === "ok") return { txt: /*tr*/`ACTIVO${aqui}`, trazo: "solido" };
        return { txt: "ERROR", trazo: "puntos", error: true };
      }
      if (tsViejo()) return { txt: `ACTIVO · SE CAMBIA${aqui}`, trazo: "solido" };
      if (!d.tailscale.instalado) return { txt: "FALTA INSTALAR", trazo: "" };
      if (!d.tailscale.conectado) return { txt: "FALTA INICIAR SESIÓN", trazo: "" };
      return { txt: "LISTO PARA ACTIVAR", trazo: "" };
    }
    // cloudflare
    const cf = d.cloudflare;
    if (d.modo === "cloudflare") {
      const t = cf.tunel;
      if (cf.hostPrevio && !(c && c.estado === "ok")) return { txt: `ACTIVO · SE CAMBIA${aqui}`, trazo: "solido" };
      if (cf.temporal) {
        if (!c || c.estado === "comprobando") return { txt: /*tr*/"CONECTANDO", trazo: "puntos" };
        if (c.estado === "ok") return { txt: `ACTIVO · TEMPORAL${aqui}`, trazo: "solido" };
        return c.codigo === "no-responde" ? { txt: "SIN RESPUESTA", trazo: "puntos" } : { txt: "ERROR", trazo: "puntos", error: true };
      }
      if (!cf.host) return t && t.estado === "error" ? { txt: "ERROR", trazo: "puntos", error: true } : { txt: "A MEDIAS", trazo: "puntos" };
      if (!c || c.estado === "comprobando") return { txt: /*tr*/"CONECTANDO", trazo: "puntos" };
      return c.estado === "ok" ? { txt: /*tr*/`ACTIVO${aqui}`, trazo: "solido" } : { txt: "ERROR", trazo: "puntos", error: true };
    }
    if (cfViejo()) return { txt: `ACTIVO · SE CAMBIA${aqui}`, trazo: "solido" };
    if (!cf.instalado) return { txt: "FALTA INSTALAR", trazo: "" };
    return { txt: "SIN CONFIGURAR", trazo: "" };
  }

  function textoResumen() {
    const a = abierto();
    if (a.k === "tailscale") return "Ahora: desde tu móvil y tus equipos, por Tailscale.";
    if (a.k === "temporal") return "Ahora: con una dirección temporal.";
    if (a.k === "cloudflare") return `Ahora: desde cualquier sitio, en ${a.host}.`;
    return "Ahora: solo desde este equipo.";
  }

  // --- piezas ------------------------------------------------------------------------------------

  const enlace = (url, texto) => { const u = https(url); return u ? h("a", { href: u, target: "_blank", rel: "noopener noreferrer", class: "aj-ac-enlace" }, `${texto} ↗`) : null; };
  const nota_ = (t) => h("p", { class: "aj-ac-t" }, t);

  function boton(texto, onclick, { pri = false, ocupado = false, peligro = false, id = null, pulso: conPulso = false, texto: soloTexto = false } = {}) {
    const b = h("button", { class: `btn sm aj-ac-btn${pri ? " pri" : ""}${peligro ? " peligro" : ""}${soloTexto ? " txt" : ""}`, type: "button", id, "aria-disabled": ocupado ? "true" : null }, texto);
    b.addEventListener("click", (ev) => {
      if (b.getAttribute("aria-disabled") === "true") return;
      if (conPulso) pulso(b);
      onclick(ev);
    });
    return b;
  }

  // El pulso de la firma: una onda fina por el suelo del panel, y se apaga. Sin movimiento, el suelo se marca un instante.
  function pulso(b) {
    const panel = b.closest(".aj-ac-panel");
    if (!panel) return;
    if (quieto()) { panel.classList.add("marcado"); setTimeout(() => panel.classList.remove("marcado"), 300); return; }
    const r = b.getBoundingClientRect(), base = panel.getBoundingClientRect();
    const onda = h("span", { class: "aj-onda", style: `left:${r.left - base.left + r.width / 2}px;top:${r.bottom - base.top}px` });
    const capa = h("span", { class: "aj-ondas", "aria-hidden": "true" }, onda);
    panel.append(capa);
    onda.addEventListener("animationend", () => capa.remove());
  }

  async function copiar(texto, quien) {
    try { await navigator.clipboard.writeText(texto); } catch (_) {
      const t = h("textarea", { style: "position:fixed;opacity:0" }); t.value = texto; document.body.append(t); t.select();
      try { document.execCommand("copy"); } catch (__) { /* sin portapapeles */ }
      t.remove();
    }
    S.copiada = quien; vivo.textContent = "Copiada"; pintar();
    setTimeout(() => { if (S.copiada === quien) { S.copiada = ""; vivo.textContent = ""; pintar(); } }, 2000);
  }
  const botonCopiar = (texto, quien) => boton(S.copiada === quien ? "Copiada" : "Copiar", () => copiar(texto, quien));

  // La dirección activa es lo que se envía al móvil: va grande. Las que solo se enseñan (comandos, local) no.
  function direccion(host, quien, grande = false) {
    return h("div", { class: `aj-ac-dir${grande ? " grande" : ""}` }, h("code", {}, `https://${host}`), botonCopiar(`https://${host}`, quien));
  }

  // La ruta: lo que ha vuelto de verdad, en orden. □ pendiente, ■ vuelto, × falló.
  function ruta(marcas) {
    return h("ol", { class: "aj-ac-ruta", "aria-label": "Comprobación" }, ...marcas.map(([txt, ok]) =>
      h("li", { class: ok === true ? "ok" : ok === false ? "mal" : "" },
        h("span", { class: "aj-ac-marca", "aria-hidden": "true" }, ok === true ? "■" : ok === false ? "×" : "□"),
        txt, h("span", { class: "aj-ac-vh" }, ok === true ? " (hecho)" : ok === false ? " (falló)" : /*tr*/" (pendiente)"))));
  }
  function marcasRuta(primera) {
    const c = comp();
    const hecho = c && c.estado !== "comprobando";
    return [
      [primera[0], primera[1]],
      ["Responde desde fuera", c ? (c.estado === "comprobando" ? null : c.responde ? true : false) : null],
      ["Pide contraseña", hecho && c.responde ? (c.login ? true : false) : null],
    ];
  }
  const sello = () => { const c = comp(); return c && c.estado === "ok" ? h("p", { class: "aj-ac-sello" }, `Responde · Pide contraseña · comprobado a las ${hora(c.at)}`) : null; };

  function errorTexto(codigo, detalle) {
    const d = S.datos, host = (d && (d.cloudflare.host || (d.anterior && d.anterior.host))) || "tu dirección";
    const t = {
      "no-responde": `La dirección no responde todavía. Lo normal es que falte la ruta en Cloudflare o que apunte a otro sitio: revisa que ${host} vaya a http://localhost:${puerto()}. Si la acabas de crear, espera un minuto y pulsa Reintentar.`,
      "otra-cosa": `La dirección responde, pero no es este Scroll Builder. Revisa que la ruta vaya a http://localhost:${puerto()}.`,
      "sin-login": "La dirección abría Scroll Builder sin pedir contraseña. Por seguridad la he cerrado. Avisa a quien mantenga Scroll Builder antes de volver a probar.",
      "token-rechazado": "Cloudflare no acepta este token. Puede que se copiara a medias o que sea de otro túnel. Vuelve a copiarlo desde tu túnel.",
      "sin-conexion": "El túnel no consigue hablar con Cloudflare. Mira que este equipo tenga internet y pulsa Reintentar.",
      parado: "El túnel se ha parado. Pulsa Reintentar para arrancarlo de nuevo.",
    };
    return t[codigo] || detalle || "Algo ha fallado. Vuelve a probar.";
  }
  function bloqueError(e, ...acciones) {
    return h("div", { class: "aj-ac-error", role: "alert", id: e.id || null },
      h("p", {}, errorTexto(e.codigo, e.detalle)),
      e.crudo ? h("details", { class: "aj-ac-det" }, h("summary", {}, `Ver lo que dijo ${e.de}`), h("pre", {}, sinToken(e.crudo))) : null,
      acciones.length ? h("div", { class: "aj-ac-acts" }, ...acciones) : null);
  }

  // --- las filas -----------------------------------------------------------------------------------

  function fila(id, nombre, ayuda, contenido) {
    const e = estadoFila(id), abierta = S.abierta === id;
    const panelId = `aj-ac-p-${id}`;
    const cab = h("button", {
      class: "aj-ac-cab", type: "button", "aria-expanded": abierta ? "true" : "false", "aria-controls": panelId,
      onclick: () => { S.abierta = abierta ? null : id; S.tocada = true; S.err = null; if (!abierta) S.emerge = { fila: id }; pintar(); },
    },
      h("span", { class: "aj-ac-nom" }, h("b", {}, nombre), h("span", { class: "aj-ac-ayuda" }, ayuda)),
      h("span", { class: `aj-ac-est${e.error ? " mal" : ""}` }, e.txt || " "));
    const panel = h("div", { class: "aj-ac-panel", id: panelId, hidden: abierta ? null : "" }, ...(abierta ? contenido() : []));
    return h("div", { class: `aj-ac-fila${abierta ? " abierta" : ""}${S.emerge && abierta && (S.emerge.todo || S.emerge.fila === id) && !quieto() ? " entra" : ""}${S.clava === id && !quieto() ? " clava" : ""}`, "data-fila": id },
      cab, panel, h("span", { class: `aj-ac-trazo ${e.trazo}`, "aria-hidden": "true" }), h("span", { class: "aj-suelo", "aria-hidden": "true" }));
  }

  function panelLocal() {
    const d = S.datos;
    const out = [h("div", { class: "aj-ac-dir" }, h("code", {}, d.local.url))];
    if (d.modo !== "local") out.push(h("div", { class: "aj-ac-acts" }, boton("Volver a solo este equipo", () => pedirCierre(/*id*/"este equipo"), { peligro: true })));
    return out;
  }

  function panelTailscale() {
    const d = S.datos, ts = d.tailscale, c = comp(), e = S.err && S.err.fila === "tailscale" ? S.err : null;
    const out = [];
    const comprobarYa = boton("Ya lo tengo · Comprobar", () => recargar(true));
    if (d.modo === "tailscale" || tsViejo()) {
      if (d.modo === "tailscale") {
        out.push(direccion(ts.dns, "ts", !!(c && c.estado === "ok")));
        out.push(ruta(marcasRuta(["Dirección pedida", true])));
        if (c && c.estado === "comprobando") out.push(h("p", { class: "aj-ac-t" }, "Lo compruebo desde fuera: puede tardar hasta un minuto."),
          h("div", { class: "aj-ac-acts" }, boton("Activando…", () => {}, { pri: true, ocupado: true })));
        if (c && c.estado === "ok") out.push(nota_("Ábrela en el móvil con la app de Tailscale encendida."), sello());
        if (c && c.estado === "error") out.push(bloqueError({ codigo: c.codigo, detalle: c.detalle, crudo: c.detalle, de: "Tailscale" }, boton("Reintentar", () => hacer("comprobar", "/api/acceso/comprobar", {}))));
      } else {
        out.push(nota_("Sigue abierto hasta que el acceso nuevo funcione; entonces lo apago."));
      }
      out.push(h("div", { class: "aj-ac-acts" }, boton(d.modo === "tailscale" ? "Desactivar Tailscale" : "Cancelar el cambio", () => (d.modo === "tailscale" ? pedirCierre("Tailscale") : hacer("cancelar", "/api/acceso/cancelar", {})), { peligro: true })));
      return out;
    }
    if (!ts.instalado) {
      out.push(nota_("Tailscale no está instalado en este equipo. Instálalo, inicia sesión y vuelve aquí."), h("div", { class: "aj-ac-acts" }, enlace(ts.enlace, "Descargar Tailscale"), comprobarYa));
      return out;
    }
    if (!ts.conectado) {
      out.push(nota_("Tailscale está instalado, pero falta iniciar sesión. Ábrelo en este equipo, entra con tu cuenta y pulsa Comprobar."), h("div", { class: "aj-ac-acts" }, boton("Comprobar", () => recargar(true))));
      return out;
    }
    if (e && e.codigo === "tailscale-permiso") {
      out.push(nota_("Tailscale necesita un permiso, solo esta vez: activar direcciones seguras (HTTPS) en tu red."),
        h("div", { class: "aj-ac-acts" }, enlace(e.enlace, "Dar permiso en Tailscale"), boton("Ya está · Seguir", () => activarTailscale(), { pri: true, ocupado: !!S.ocupado })));
      return out;
    }
    if (e && e.codigo === "tailscale-operador") {
      out.push(nota_("Tailscale no me deja publicar Scroll Builder. Abre una terminal en este equipo, escribe esto y pulsa Seguir:"),
        h("div", { class: "aj-ac-dir" }, h("code", {}, "sudo tailscale set --operator=$USER"), botonCopiar("sudo tailscale set --operator=$USER", "op")),
        h("div", { class: "aj-ac-acts" }, boton("Seguir", () => activarTailscale(), { pri: true, ocupado: !!S.ocupado })));
      return out;
    }
    out.push(nota_("Scroll Builder tendrá una dirección privada que solo abren tus equipos con Tailscale encendido."));
    if (e) out.push(h("div", { class: "aj-ac-error", role: "alert" }, h("p", {}, e.detalle || "Tailscale no ha podido activar la dirección. Vuelve a probar.")));
    out.push(h("div", { class: "aj-ac-acts" }, boton(S.ocupado === "tailscale" ? "Activando…" : "Activar Tailscale", () => activarTailscale(), { pri: true, ocupado: !!S.ocupado, pulso: true })));
    return out;
  }

  const INSTALAR = {
    darwin: ["macOS", "brew install cloudflared"],
    win32: ["Windows", "winget install --id Cloudflare.cloudflared"],
  };

  // Un paso: su cabecera siempre visible y su cuerpo abierto solo si toca (o si se pulsa para volver a él).
  function paso(n, titulo, porDefecto, st, ...cuerpo) {
    const abierto = S.pasos[n] !== undefined ? S.pasos[n] : porDefecto;
    const cab = h("button", { class: "aj-ac-paso-cab", type: "button", "aria-expanded": abierto ? "true" : "false", onclick: () => { S.pasos[n] = !abierto; if (!abierto) S.emerge = { paso: n }; pintar(); } },
      h("span", { class: "aj-ac-n" }, st.hecho ? "✓" : String(n)), h("b", {}, titulo),
      st.resumen ? h("span", { class: "aj-ac-res" }, st.resumen) : null);
    return h("li", { class: `aj-ac-paso${st.hecho ? " hecho" : ""}${st.espera ? " espera" : ""}${S.emerge && S.emerge.paso === n && abierto && !quieto() ? " entra" : ""}` }, cab,
      h("div", { class: "aj-ac-paso-cuerpo", hidden: abierto ? null : "" }, ...cuerpo));
  }

  // Una dirección temporal tarda: se dice desde el principio, con el último intento y «Comprobar».
  // Comprobar pregunta por la misma dirección; pedir otra volvería a empezar la espera.
  function esperaTemporal(c) {
    if (!c || c.estado === "ok") return [];
    const comprobar = h("div", { class: "aj-ac-acts" }, boton(S.ocupado === "comprobar" ? "Comprobando…" : "Comprobar", () => hacer("comprobar", "/api/acceso/comprobar", {}), { ocupado: !!S.ocupado }));
    if (c.estado === "comprobando") return [
      nota_("Puede tardar varios minutos (a veces más de 15) en empezar a responder. La sigo comprobando durante media hora: puedes irte y volver."),
      nota_(c.ultimo ? `Último intento a las ${hora(c.ultimo)}: todavía no responde.` : "Comprobando ahora…"),
      comprobar,
    ];
    if (c.codigo === "no-responde") return [
      nota_("Todavía no responde. Puede tardar varios minutos: espera un poco y pulsa Comprobar."),
      h("details", { class: "aj-ac-det" }, h("summary", {}, "Ver lo que dijo cloudflared"), h("pre", {}, sinToken(c.detalle))),
      comprobar,
    ];
    return [bloqueError({ codigo: c.codigo, detalle: c.detalle, crudo: c.detalle, de: "cloudflared" }, boton("Reintentar", () => hacer("comprobar", "/api/acceso/comprobar", {})))];
  }

  function panelCloudflare() {
    const d = S.datos, cf = d.cloudflare, c = comp(), e = S.err && S.err.fila === "cloudflare" ? S.err : null;
    const out = [];
    const activoOtro = d.modo !== "cloudflare";
    if (!cf.instalado) {
      const [sis, cmd] = INSTALAR[d.sistema] || [null, null];
      out.push(nota_("Falta un programa pequeño de Cloudflare en este equipo (se llama cloudflared)." + (cmd ? ` En ${sis}, abre una terminal y escribe:` : " Sigue los pasos para tu sistema:")));
      if (cmd) out.push(h("div", { class: "aj-ac-dir" }, h("code", {}, cmd), botonCopiar(cmd, "inst")));
      out.push(h("div", { class: "aj-ac-acts" }, enlace(cf.enlace, cmd ? "Otros sistemas" : "Instalar cloudflared"), boton("Ya lo he instalado · Comprobar", () => recargar(true))));
      return out;
    }
    if (d.modo === "cloudflare" && cf.temporal) {
      out.push(...(cf.host ? [direccion(cf.host, "cf", !!(c && c.estado === "ok"))] : []), ruta(marcasRuta(["Dirección temporal", !!cf.host])));
      out.push(h("p", { class: "aj-ac-t aj-ac-temporal" }, "Dirección de prueba: cambia cada vez que se reinicia Scroll Builder o el equipo, y el chat en directo puede ir con retraso (Cloudflare no lo permite en estas direcciones). Para quedarte, usa tu dominio."));
      if (c && c.estado === "ok") out.push(sello());
      out.push(...esperaTemporal(c));
      out.push(h("div", { class: "aj-ac-acts" }, boton("Desactivar la dirección temporal", () => pedirCierre("la dirección temporal"), { peligro: true })));
      return out;
    }
    if (d.modo === "cloudflare" && cf.host && c && c.estado === "ok" && !S.cambiando) return out.concat(panelCloudflareActivo());
    if (activoOtro && !cfViejo()) {
      out.push(h("div", { class: "aj-ac-temp" }, h("span", {}, "¿Sin dominio en Cloudflare? La dirección de prueba puede tardar varios minutos en responder."),
        boton(S.ocupado === "temporal" ? "Conectando…" : "Probar sin cuenta", () => hacer("temporal", "/api/acceso", { modo: "temporal" }), { ocupado: !!S.ocupado, pulso: true })));
    }
    // Los tres pasos, en el orden real de Cloudflare: el túnel, su token y, ya conectado, la dirección.
    const t = cf.tunel, guardado = !!cf.tokenFin, conectado = !!(t && t.estado === "conectado");
    const tunelError = guardado && !!t && t.estado === "error";
    const dirError = !!(d.modo === "cloudflare" && cf.host && c && c.estado === "error");
    const comprobando = !!(d.modo === "cloudflare" && cf.host && c && c.estado === "comprobando");
    const campoToken = h("input", {
      id: "aj-ac-token", type: S.mostrar ? "text" : "password", autocomplete: "off", spellcheck: "false", autocapitalize: "none",
      class: "aj-ac-campo", value: S.token, "aria-describedby": (e && e.paso === 2) || tunelError ? "aj-ac-token-ayuda aj-ac-token-err" : "aj-ac-token-ayuda",
      "aria-invalid": (e && e.paso === 2) || tunelError ? "true" : null,
    });
    campoToken.addEventListener("input", () => { S.token = campoToken.value; });
    const campoHost = h("input", {
      id: "aj-ac-host", type: "text", inputmode: "url", autocomplete: "off", spellcheck: "false", autocapitalize: "none",
      class: "aj-ac-campo", value: S.host || cf.host || "", placeholder: "bandeja.tudominio.com", disabled: conectado ? null : "",
      "aria-invalid": (e && e.paso === 3) || dirError ? "true" : null,
      "aria-describedby": (e && e.paso === 3) || dirError ? "aj-ac-host-err" : null,
    });
    campoHost.addEventListener("input", () => { S.host = campoHost.value; });
    const pedirToken = !guardado || tunelError; // con el token rechazado se vuelve a pedir uno, sin salir del paso
    let pasosUno;
    if (!pedirToken) {
      // Hechos los pasos 1 y 2: una sola línea, que se abre si se quiere volver a ellos.
      pasosUno = [paso(2, "Túnel creado", false, { hecho: true, resumen: conectado ? /*tr*/`…${cf.tokenFin} · conectado` : /*tr*/`…${cf.tokenFin} · arrancando…` },
        nota_("En Cloudflare, ve a Networking → Tunnels → Create a tunnel. Ponle un nombre, por ejemplo «bandeja»."),
        h("div", { class: "aj-ac-acts" }, enlace(cf.panel, "Abrir Cloudflare")),
        h("p", { class: "aj-ac-t" }, `Token guardado · acaba en ${cf.tokenFin}`))];
    } else {
      pasosUno = [
        paso(1, "Crea el túnel", !guardado, { hecho: false },
          nota_("En Cloudflare, ve a Networking → Tunnels → Create a tunnel. Ponle un nombre, por ejemplo «bandeja»."),
          h("div", { class: "aj-ac-acts" }, enlace(cf.panel, "Abrir Cloudflare"))),
        paso(2, "Pega el token", true, { hecho: false },
          h("p", { class: "aj-ac-t", id: "aj-ac-token-ayuda" }, "Cloudflare te enseña un comando para instalar. Cópialo entero y pégalo aquí: ya saco yo el token. No lo ejecutes: lo arranco yo."),
          h("label", { class: "aj-ac-et", for: "aj-ac-token" }, "Token del túnel"),
          h("div", { class: "aj-ac-fila-campo" }, campoToken, boton(S.mostrar ? "Ocultar" : "Mostrar", () => { S.mostrar = !S.mostrar; pintar(); })),
          tunelError ? bloqueError({ id: "aj-ac-token-err", codigo: t.codigo, detalle: t.detalle, crudo: t.detalle, de: "cloudflared" })
            : e && e.paso === 2 ? bloqueError({ ...e, id: "aj-ac-token-err" }) : null,
          h("div", { class: "aj-ac-acts" }, boton(S.ocupado === "tunel" ? "Arrancando…" : "Arrancar túnel", () => arrancarTunel(), { pri: true, ocupado: !!S.ocupado }))),
      ];
    }
    const p3 = paso(3, "Añade tu dirección", conectado, { hecho: false, espera: !conectado },
      dirError ? null : nota_(conectado ? "En Cloudflare ya puedes pulsar Continue. Luego, en tu túnel: Routes → Add route → Published application. Elige subdominio y dominio, y como servicio pon:" : "Primero el paso 2: el túnel tiene que estar conectado."),
      conectado && !dirError ? h("div", { class: "aj-ac-dir" }, h("code", {}, `http://localhost:${puerto()}`), botonCopiar(`http://localhost:${puerto()}`, "ruta")) : null,
      h("label", { class: "aj-ac-et", for: "aj-ac-host" }, "Tu dirección"), campoHost,
      e && e.paso === 3 ? bloqueError({ ...e, id: "aj-ac-host-err" }) : null,
      cf.hostPrevio ? h("p", { class: "aj-ac-t" }, `La dirección anterior (${cf.hostPrevio}) sigue abierta hasta que esta responda.`) : null,
      h("div", { class: "aj-ac-acts" },
        boton(S.ocupado === "host" || comprobando ? "Conectando…" : dirError ? "Reintentar" : "Conectar", () => ponerDireccion(), { pri: true, ocupado: !!S.ocupado || !conectado || comprobando, pulso: true }),
        comprobando ? boton("Cancelar", cancelarDireccion) : S.cambiando ? boton("Cancelar", () => { S.cambiando = false; S.host = ""; pintar(); })
          : dirError && cf.hostPrevio ? boton("Cancelar el cambio", cancelarDireccion) : null));
    out.push(h("ol", { class: "aj-ac-pasos" }, ...pasosUno, p3));
    if (d.modo === "cloudflare" && cf.host) {
      out.push(ruta([["Túnel conectado", conectado], ...marcasRuta(["", true]).slice(1)]));
      if (comprobando) out.push(h("p", { class: "aj-ac-t" }, "Lo compruebo desde fuera: puede tardar hasta un minuto."));
      if (dirError) out.push(bloqueError({ id: "aj-ac-host-err", codigo: c.codigo, detalle: c.detalle, crudo: c.detalle, de: "cloudflared" }));
    }
    // Si hay algo abierto desde fuera, quitar el túnel lo corta: pasa por el diálogo. Mientras se cambia la dirección, no sale.
    const hayFuera = !!(c && c.estado === "ok") || !!cf.hostPrevio;
    if (cfViejo()) out.push(h("div", { class: "aj-ac-acts" }, boton("Cancelar el cambio", () => hacer("cancelar", "/api/acceso/cancelar", {}), { peligro: true, texto: true })));
    else if (d.modo === "cloudflare" && !S.cambiando) out.push(h("div", { class: "aj-ac-acts" }, boton("Quitar este túnel", () => (hayFuera ? pedirCierre("Cloudflare") : hacer("cancelar", "/api/acceso/cancelar", {})), { peligro: true, texto: true })));
    if (d.modo === "tailscale") out.push(h("p", { class: "aj-ac-t" }, "Cuando Cloudflare funcione, apagaré Tailscale. Abre la nueva dirección en el móvil."));
    return out;
  }

  function panelCloudflareActivo() {
    const d = S.datos, cf = d.cloudflare, out = [];
    out.push(direccion(cf.host, "cf", true), ruta([["Túnel conectado", !!(cf.tunel && cf.tunel.estado === "conectado")], ...marcasRuta(["", true]).slice(1)]), sello());
    out.push(h("p", { class: "aj-ac-t" }, `Token guardado · acaba en ${cf.tokenFin}`));
    if (S.rotar) {
      const campo = h("input", { id: "aj-ac-nuevo", type: "password", autocomplete: "off", spellcheck: "false", class: "aj-ac-campo", value: S.nuevoToken, "aria-describedby": "aj-ac-rot-ayuda" });
      campo.addEventListener("input", () => { S.nuevoToken = campo.value; });
      out.push(h("div", { class: "aj-ac-rotar" },
        h("p", { class: "aj-ac-t", id: "aj-ac-rot-ayuda" }, "Rota el token si crees que alguien lo ha visto: quien lo tenga puede abrir tu túnel. En Cloudflare, abre tu túnel y pide un token nuevo; así el viejo deja de valer. Pégalo aquí."),
        h("label", { class: "aj-ac-et", for: "aj-ac-nuevo" }, "Token nuevo"), campo,
        S.err && S.err.paso === "rotar" ? bloqueError(S.err) : null,
        S.ocupado === "rotar" ? h("p", { class: "aj-ac-t" }, "Cambiando el token: la conexión se corta unos segundos.") : null,
        h("div", { class: "aj-ac-acts" }, boton(S.ocupado === "rotar" ? "Cambiando el token…" : "Cambiar token", () => rotarToken(), { pri: true, ocupado: !!S.ocupado }), boton("Cancelar", () => { S.rotar = false; S.nuevoToken = ""; S.err = null; pintar(); }))));
    }
    out.push(h("div", { class: "aj-ac-acts" },
      S.rotar ? null : boton("Rotar token", () => { S.rotar = true; S.err = null; pintar(); setTimeout(() => { const f = nodo.querySelector("#aj-ac-nuevo"); if (f) f.focus(); }, 0); }),
      boton("Cambiar dirección", () => { S.cambiando = true; S.host = cf.host; S.pasos[3] = true; S.emerge = { paso: 3 }; pintar(); enfocarCampo("aj-ac-host"); }),
      boton("Desactivar Cloudflare", () => pedirCierre("Cloudflare"), { peligro: true })));
    return out;
  }

  // --- acciones -------------------------------------------------------------------------------------

  async function hacer(quien, url, cuerpo, { paso = null, fila: f = null } = {}) {
    if (S.ocupado) return null;
    S.ocupado = quien; S.err = null; pintar();
    try {
      S.datos = await api(url, { metodo: "POST", cuerpo });
      S.cuando = Date.now(); S.pasos = {}; // al avanzar, cada paso vuelve a abrirse como toca
      return S.datos;
    } catch (e) {
      const b = (e && e.body) || {};
      S.err = { fila: f || S.abierta, paso, codigo: b.codigo || null, detalle: b.detalle || e.message || "No se pudo.", enlace: b.enlace || null };
      if (e.status === 0) S.err.detalle = "Sin conexión con el PC: no se pudo cambiar.";
      return null;
    } finally {
      S.ocupado = null; pintar(); sondear();
    }
  }

  async function activarTailscale() {
    const r = await hacer("tailscale", "/api/acceso", { modo: "tailscale" }, { fila: "tailscale" });
    if (r) { S.clava = "tailscale"; pintar(); S.clava = null; enfocar("tailscale"); }
  }
  // Cancela solo la dirección que se conecta: el túnel y su token se quedan y lo escrito se conserva; si había una dirección vieja, vuelve a ella.
  async function cancelarDireccion() { S.host = S.datos.cloudflare.hostPrevio ? "" : (S.datos.cloudflare.host || S.host); await hacer("cancelar", "/api/acceso/cancelar", { direccion: true }); }
  async function arrancarTunel() {
    if (!S.token.trim()) { S.err = { fila: "cloudflare", paso: 2, codigo: "token-invalido", detalle: "Pega el token del túnel (o el comando entero que te da Cloudflare)." }; pintar(); enfocarCampo("aj-ac-token"); return; }
    const r = await hacer("tunel", "/api/acceso", { modo: "cloudflare", token: S.token }, { paso: 2, fila: "cloudflare" });
    if (r) S.token = ""; else enfocarCampo("aj-ac-token");
  }
  async function ponerDireccion() {
    const r = await hacer("host", "/api/acceso", { modo: "cloudflare", host: S.host || (S.datos.cloudflare.host || "") }, { paso: 3, fila: "cloudflare" });
    if (r) { S.cambiando = false; S.host = ""; S.clava = "cloudflare"; pintar(); S.clava = null; } else enfocarCampo("aj-ac-host");
  }
  async function rotarToken() {
    const r = await hacer("rotar", "/api/acceso/token", { token: S.nuevoToken }, { paso: "rotar", fila: "cloudflare" });
    if (r) { S.rotar = false; S.nuevoToken = ""; S.aviso = "Token nuevo guardado."; vivo.textContent = `Token nuevo guardado · acaba en ${r.cloudflare.tokenFin || ""}`; pintar(); } else enfocarCampo("aj-ac-nuevo");
  }
  function enfocar(fila) {
    setTimeout(() => { const b = nodo.querySelector(`.aj-ac-panel[id="aj-ac-p-${fila}"] .aj-ac-dir button`); if (b) b.focus(); }, 0);
  }
  function enfocarCampo(id) { setTimeout(() => { const f = nodo.querySelector(`#${id}`); if (f) f.focus(); }, 0); }

  // Volver a «Solo este equipo» (o apagar un acceso) corta el móvil: se confirma, con el foco en Cancelar.
  function pedirCierre(que) {
    const aqui = dondeEstoy() && dondeEstoy() !== "local";
    const disparo = document.activeElement;
    const cancelar = h("button", { class: "btn sm aj-ac-btn", type: "button", value: "cancelar" }, "Cancelar");
    const cerrar = h("button", { class: "btn sm aj-ac-btn peligro", type: "button", value: "cerrar" }, "Cerrar el acceso");
    poner(dialogo,
      h("h3", { id: "aj-ac-dlg-t" }, "¿Cerrar el acceso desde fuera?"),
      h("p", {}, "Tu móvil y cualquier otro equipo dejarán de poder abrir Scroll Builder. Podrás volver a abrirlo desde este ordenador."),
      aqui ? h("p", { class: "aj-ac-dlg-aqui" }, h("b", {}, "Estás usando esta conexión ahora mismo: esta página dejará de responder y, para volver a abrir Scroll Builder, tendrás que estar delante del ordenador.")) : null,
      h("div", { class: "aj-ac-acts" }, cerrar, cancelar));
    const fin = () => { if (dialogo.open) dialogo.close(); if (disparo && disparo.focus) disparo.focus(); };
    cancelar.addEventListener("click", fin);
    cerrar.addEventListener("click", async () => {
      fin();
      if (aqui) { S.aviso = "Cerrando… Esta página dejará de responder en unos segundos."; vivo.textContent = S.aviso; }
      const r = await hacer("local", "/api/acceso", { modo: "local" });
      if (r) { S.aviso = "Listo: Scroll Builder ya solo se abre en este equipo."; vivo.textContent = S.aviso; S.abierta = "local"; pintar(); }
    });
    if (dialogo.showModal) { dialogo.showModal(); cancelar.focus(); } else if (window.confirm("¿Cerrar el acceso desde fuera?")) cerrar.click();
  }

  // --- pintar y cargar ---------------------------------------------------------------------------

  function pintar(primera) {
    if (!S.datos) {
      poner(resumen);
      poner(lista, S.error
        ? h("div", { class: "aj-error" }, h("p", {}, S.error), h("button", { class: "btn sm", type: "button", onclick: () => { S.error = ""; pintar(); recargar(); } }, "Reintentar"))
        : h("div", { class: "loading local" }, "Cargando el acceso…"));
      return;
    }
    if (!S.tocada) S.abierta = S.datos.modo === "tailscale" ? "tailscale" : S.datos.modo === "cloudflare" ? "cloudflare" : "local";
    const act = document.activeElement, id = act && nodo.contains(act) ? act.id : "";
    const pos = id && act.selectionStart != null ? [act.selectionStart, act.selectionEnd] : null;
    S.emerge = primera ? { todo: true } : S.emerge;
    resumen.textContent = textoResumen();
    poner(lista,
      fila("local", "Solo este equipo", "Solo se abre en este ordenador. Nadie más puede entrar, tampoco tu móvil.", panelLocal),
      fila("tailscale", "Tailscale", "Tu móvil y tus equipos, en una red privada tuya. Sin dominio. En el móvil necesitas la app de Tailscale.", panelTailscale),
      fila("cloudflare", "Cloudflare", "Tu propio dominio, desde cualquier navegador. Necesitas una cuenta de Cloudflare con tu dominio.", panelCloudflare));
    S.emerge = null;
    if (window.SBMOVIL) { // movil.js: «Conectar un móvil», encima de las tres filas
      if (!nodo.contains(window.SBMOVIL.nodo)) nodo.insertBefore(window.SBMOVIL.nodo, lista);
      window.SBMOVIL.pintar(S.datos, () => { S.abierta = "tailscale"; S.tocada = true; S.emerge = { fila: "tailscale" }; pintar(); nodo.querySelector('[data-fila="tailscale"] .aj-ac-cab').focus(); });
    }
    if (id) { const f = nodo.querySelector(`#${id}`); if (f) { f.focus(); if (pos && f.setSelectionRange) try { f.setSelectionRange(pos[0], pos[1]); } catch (_) { /* tipo sin selección */ } } }
  }

  async function cargarUna() {
    try {
      S.datos = await api("/api/acceso");
      S.error = ""; S.cuando = Date.now();
    } catch (e) {
      if (!S.datos) S.error = e.status === 0 ? "Sin conexión con el PC: no se pudo cargar el acceso." : "No se pudo cargar el acceso.";
    }
  }
  async function recargar(pintarYa) {
    const primera = !S.datos;
    await cargarUna();
    if (!S.ocupado) pintar(primera);
    if (pintarYa) vivo.textContent = "Comprobado.";
    sondear();
  }

  // Cada marca de la ruta se dice en voz alta cuando vuelve (región aria-live).
  function anunciarMarcas(c) {
    const m = [`Responde desde fuera: ${c.responde ? "hecho" : /*tr*/"falló"}.`];
    if (c.responde) m.push(`Pide contraseña: ${c.login ? "hecho" : /*tr*/"falló"}.`);
    vivo.textContent = m.join(" ");
  }

  // Mientras algo se está comprobando o el túnel arranca, se vuelve a preguntar cada poco.
  function pendiente() {
    const d = S.datos;
    if (!d) return false;
    const c = d.comprobacion, t = d.cloudflare && d.cloudflare.tunel;
    return !!((c && c.estado === "comprobando") || (d.modo === "cloudflare" && t && t.estado === "arrancando"));
  }
  function sondear() {
    if (S.sondeo) clearTimeout(S.sondeo);
    S.sondeo = null;
    if (!pendiente() || !nodo.isConnected) return;
    S.sondeo = setTimeout(async () => {
      S.sondeo = null;
      const antes = comp() && comp().estado, tunelAntes = S.datos.cloudflare && S.datos.cloudflare.tunel && S.datos.cloudflare.tunel.estado;
      await cargarUna();
      const tunelAhora = S.datos.cloudflare && S.datos.cloudflare.tunel && S.datos.cloudflare.tunel.estado;
      if (tunelAntes === "arrancando" && tunelAhora === "conectado") vivo.textContent = "Túnel conectado.";
      if (!S.ocupado) pintar();
      const ahora = comp() && comp().estado;
      if (antes === "comprobando" && ahora && ahora !== "comprobando") anunciarMarcas(comp());
      if (antes === "comprobando" && ahora === "ok") { S.clava = S.datos.modo; pintar(); S.clava = null; vivo.textContent += ` Activo · comprobado a las ${hora(comp().at)}`; }
      sondear();
    }, S.datos.cloudflare && S.datos.cloudflare.temporal ? 5000 : 1500);
  }

  window.SBAC = {
    nodo,
    montar() {
      pintar(!S.datos);
      if (window.SBN.dentro() && (!S.datos || Date.now() - S.cuando > 30000)) recargar();
      else sondear();
    },
    cambios(lista_) {
      if (lista_.some(([c, id]) => c === "config" && id === "acceso") && !S.ocupado) recargar();
    },
  };
})();
