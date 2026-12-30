"use strict";
// Conectar una red social y publicar en ella. Es de la Bandeja, no del plugin: un plugin (o «Integraciones») solo pide
// que se abra esta hoja. Lo que se ve aquí lo da el servidor, y nada sale sin el toque de la persona.
// `SBRedes.conectar(red)` → cuando se cierra. `SBRedes.publicar(plugin, propuesta, sello)` → {estado, url…} o {estado: "cancelado"}.
(function () {
  if (window.SBRedes) return;
  const { h, poner, api } = BandejaExt;
  document.head.append(h("link", { rel: "stylesheet", href: "/ext/integraciones/redes.css" }));
  const pedir = (ruta, cuerpo) => api(ruta, cuerpo === undefined ? { errorPropio: true } : { metodo: "POST", cuerpo, errorPropio: true });
  const motivo = (e) => (e && e.body && e.body.detalle) || (e && e.status ? "No se pudo. Vuelve a intentarlo." : "No llega el ordenador. Vuelve a intentarlo.");
  const boton = (texto, fn, clase) => h("button", { class: `btn ${clase || ""}`, type: "button", onclick: fn }, texto);
  const dolares = (v) => `${Number(v).toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 3 })} $`;
  const dia = (s) => new Date(s).toLocaleDateString("es-ES", { day: "numeric", month: "long" });
  const espera = (ms) => new Promise((ok) => setTimeout(ok, ms));

  // Una hoja a la vez. Devuelve {cuerpo, cerrar, abierta()}; `alCerrar` se llama una sola vez.
  let actual = null;
  let capa = null; // la entrada del historial de la hoja: la hereda la que sustituye a otra
  function hoja(titulo, alCerrar) {
    if (actual) actual.cerrar(true);
    const antes = document.activeElement, cuerpo = h("div", { class: "rd-cuerpo" });
    let viva = true;
    const caja = h("div", { class: "rd-hoja", role: "dialog", "aria-modal": "true", "aria-label": titulo, tabindex: "-1" },
      h("header", { class: "rd-cab" }, h("button", { class: "rd-x sb-volver", type: "button", "aria-label": "Cerrar", onclick: () => cerrar() }, "‹"), h("h2", {}, titulo)), cuerpo);
    const velo = h("div", { class: "rd-velo", onclick: (e) => { if (e.target === velo) cerrar(); } }, caja);
    const inertes = [...document.body.children].filter((c) => !c.inert);
    const tecla = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cerrar(); } };
    function cerrar(porAtras) {
      if (!viva) return;
      viva = false; actual = null;
      if (porAtras !== true && capa) { capa.soltar(); capa = null; }
      velo.remove();
      for (const c of inertes) c.inert = false;
      document.removeEventListener("keydown", tecla, true);
      if (antes && antes.isConnected && antes.focus) antes.focus({ preventScroll: true });
      alCerrar();
    }
    for (const c of inertes) c.inert = true;
    document.body.append(velo);
    if (!capa && window.SBVolver) capa = window.SBVolver.capa(() => { capa = null; if (actual) actual.cerrar(true); }); // atrás la cierra
    document.addEventListener("keydown", tecla, true);
    caja.focus({ preventScroll: true });
    actual = { cuerpo, cerrar, abierta: () => viva };
    return actual;
  }

  // --- conectar ---------------------------------------------------------------------------------------
  const vuelta = (f) => `${location.origin.replace("//localhost", "//127.0.0.1")}${f.vuelta}`;
  function copiable(texto) {
    const b = boton("Copiar", async () => {
      try { await navigator.clipboard.writeText(texto); b.textContent = "Copiada"; } catch (_) { getSelection().selectAllChildren(c); b.textContent = "Selecciónala y cópiala"; }
    }, "sm");
    const c = h("code", {}, texto);
    return h("div", { class: "rd-copia" }, c, b);
  }

  function conectar(id) {
    return new Promise((fin) => {
      let f = null, abiertaRed = false, cambiar = false;
      const s = hoja("Conectar una red", () => { window.removeEventListener("focus", volver); fin(f ? f.cuentas.length : 0); });
      const res = h("p", { class: "rd-res", role: "status" });
      const di = (t, mal) => { res.textContent = t || ""; res.classList.toggle("mal", !!mal); };
      const cargar = async () => { f = await pedir(`/api/redes/${encodeURIComponent(id)}`); };
      const con = async (b, fn) => {
        b.disabled = true;
        try { await fn(); } catch (e) { di(motivo(e), true); } finally { b.disabled = false; }
      };
      // El permiso se da en otra pestaña: al volver, se mira si ya está.
      async function volver() {
        if (!abiertaRed || !s.abierta()) return;
        const habia = JSON.stringify(f.cuentas);
        for (let i = 0; i < 4 && s.abierta(); i++) {
          try { await cargar(); } catch (_) { /* se prueba otra vez */ }
          if (JSON.stringify(f.cuentas) !== habia) { abiertaRed = false; pintar(); di("Cuenta conectada."); return; }
          await espera(1500);
        }
      }
      async function dar(b) {
        // La pestaña se abre con el toque; si no, el navegador la bloquea.
        const w = window.open("", "_blank");
        if (w) w.opener = null;
        await con(b, async () => {
          try {
            const r = await pedir(`/api/redes/${encodeURIComponent(id)}/conectar`, { origen: location.origin });
            if (!/^https:\/\//.test(r.url)) throw new Error("url");
            abiertaRed = true;
            if (w) { w.location.replace(r.url); di(`Da permiso en ${f.nombre} y vuelve aquí.`); } else {
              poner(res, h("a", { href: r.url, target: "_blank", rel: "noopener noreferrer" }, `Abrir ${f.nombre} ↗`));
            }
          } catch (e) { if (w) w.close(); throw e; }
        });
      }
      function formulario() {
        const campo = (nombre, valor, tipo) => {
          const e = h("input", { type: tipo, autocomplete: "off", spellcheck: "false", autocapitalize: "none", value: valor || "", placeholder: tipo === "password" && f.clave ? `Guardado ${f.clave}` : "" });
          return [e, h("label", { class: "rd-campo" }, h("span", {}, nombre), e)];
        };
        const [cliente, uno] = campo("Client ID", f.cliente, "text"), [clave, otro] = campo("Client Secret", "", "password");
        const b = boton(`Guardar y abrir ${f.nombre}`, () => {
          if (!cliente.value.trim() || (!clave.value.trim() && !(f.clave && cliente.value.trim() === f.cliente))) { di("Pega el Client ID y el Client Secret.", true); return; }
          const w = window.open("", "_blank"); // con el toque, antes de guardar
          if (w) w.opener = null;
          con(b, async () => {
            try {
              f = await api(`/api/integraciones/${encodeURIComponent(id)}`, { metodo: "POST", cuerpo: { cliente: cliente.value, clave: clave.value }, errorPropio: true });
              const r = await pedir(`/api/redes/${encodeURIComponent(id)}/conectar`, { origen: location.origin });
              if (!/^https:\/\//.test(r.url)) throw new Error("url");
              abiertaRed = true; cambiar = false;
              if (w) w.location.replace(r.url);
              pintar();
              if (w) di(`Da permiso en ${f.nombre} y vuelve aquí.`); else di("Guardado. Pulsa «Conectar una cuenta».");
            } catch (e) { if (w) w.close(); throw e; }
          });
        }, "pri");
        const pasos = f.alta.map((p, n) => h("li", {}, h("span", { class: "rd-num", "aria-hidden": "true" }, String(n + 1)), h("div", {},
          h("p", {}, p.texto),
          p.enlace && /^https:\/\//.test(p.enlace) ? h("a", { href: p.enlace, target: "_blank", rel: "noopener noreferrer" }, `${p.enlace.replace(/^https:\/\//, "")} ↗`) : null,
          n === f.alta.length - 2 ? copiable(vuelta(f)) : null,
          n === f.alta.length - 1 ? h("div", { class: "rd-campos" }, uno, otro) : null)));
        return [h("ol", { class: "rd-pasos" }, ...pasos), h("p", { class: "rd-sutil" }, "Se guardan solo en este ordenador. Los plugins no las ven."), h("div", { class: "rd-acts" }, b)];
      }
      function cuenta(c) {
        let armado = 0;
        const quitar = h("button", { class: "rd-enlace", type: "button", "aria-label": `Desconectar ${c.usuario}`, onclick: () => {
          if (!armado) { quitar.textContent = "¿Seguro?"; armado = setTimeout(() => { armado = 0; quitar.textContent = "Desconectar"; }, 4000); return; }
          clearTimeout(armado); armado = 0;
          con(quitar, async () => { f = await pedir(`/api/redes/${encodeURIComponent(id)}/desconectar`, { cuenta: c.id }); pintar(); di("Cuenta desconectada."); });
        } }, "Desconectar");
        return h("li", {}, h("div", {}, h("b", {}, c.usuario),
          c.reconectar ? h("span", { class: "mal" }, "Ha caducado: conéctala otra vez.") : c.caduca ? h("span", { class: c.pronto ? "mal" : "" }, `Hay que renovarla antes del ${dia(c.caduca)}`) : null), quitar);
      }
      function pintar() {
        if (!s.abierta()) return;
        di("");
        const titulo = h("p", { class: "rd-lead" }, f.descripcion);
        if (!f.cliente || cambiar) { poner(s.cuerpo, titulo, ...formulario(), res); return; }
        const b = boton(f.cuentas.length ? "Conectar otra cuenta" : "Conectar una cuenta", () => dar(b), f.cuentas.length ? "" : "pri");
        // La dirección de vuelta sigue a la vista con la app guardada: si no es idéntica, la red no deja volver.
        poner(s.cuerpo, titulo,
          f.cuentas.length ? h("ul", { class: "rd-cuentas" }, ...f.cuentas.map(cuenta)) : h("p", {}, `Falta dar permiso a una cuenta en ${f.nombre}.`),
          h("div", { class: "rd-vuelta" }, h("p", { class: "rd-sutil" }, "Dirección de vuelta: tiene que estar en tu app, idéntica. Cambia según la dirección con la que abras Scroll Builder."), copiable(vuelta(f))),
          f.publicadasMes ? h("p", { class: "rd-sutil" }, `Este mes: ${f.publicadasMes} ${f.publicadasMes === 1 ? /*tr*/"publicación" : /*tr*/"publicaciones"}${f.usdMes ? `, unos ${dolares(f.usdMes)}` : ""}.`) : null,
          h("p", { class: "rd-sutil" }, "Nada sale solo: cada publicación la confirmas tú."),
          f.cuentas.length && /^https:\/\//.test(f.revocar || "") ? h("p", { class: "rd-sutil" }, "Desconectar borra la cuenta de este ordenador. El permiso se quita aparte: ", h("a", { href: f.revocar, target: "_blank", rel: "noopener noreferrer" }, "quitarlo en LinkedIn ↗")) : null,
          h("div", { class: "rd-acts" }, b, h("button", { class: "rd-enlace", type: "button", onclick: () => { cambiar = true; pintar(); } }, "Cambiar la app"), quitarTodo()), res);
      }
      function quitarTodo() {
        let armado = 0;
        const b = h("button", { class: "rd-enlace", type: "button", onclick: () => {
          if (!armado) { b.textContent = "¿Seguro? Se borran las claves"; armado = setTimeout(() => { armado = 0; b.textContent = "Quitar la integración"; }, 4000); return; }
          clearTimeout(armado);
          con(b, async () => { f = await api(`/api/integraciones/${encodeURIComponent(id)}`, { metodo: "DELETE", errorPropio: true }); s.cerrar(); });
        } }, "Quitar la integración");
        return b;
      }
      window.addEventListener("focus", volver);
      poner(s.cuerpo, h("p", { class: "rd-sutil", role: "status" }, "Cargando…"));
      cargar().then(() => { if (s.abierta()) { s.cuerpo.parentElement.querySelector("h2").textContent = f.nombre; pintar(); } })
        .catch((e) => poner(s.cuerpo, h("p", { class: "rd-res mal", role: "alert" }, motivo(e))));
    });
  }

  // --- publicar ----------------------------------------------------------------------------------------
  const FASE = { subiendo: "Subiendo… Puedes cerrar: sigue solo.", enviando: "Publicando…" };
  function publicar(plugin, propuesta, sello) {
    return new Promise((fin) => {
      let final = { estado: "cancelado" };
      const s = hoja("Publicar", () => fin(final));
      const cuerpo = { red: propuesta.red, cuenta: propuesta.cuenta, texto: propuesta.texto, medio: propuesta.medio || null, ref: propuesta.ref };
      const pie = h("div", { class: "rd-pie" }), res = h("p", { class: "rd-res", role: "status" });
      // El sello de la pantalla que lo pidió: si en ese id hay ya otro plugin, no sale nada.
      const delPlugin = (resto) => `/api/plugins/${plugin}/${resto}?sello=${encodeURIComponent(sello || "")}`;
      const di = (t, mal) => { res.textContent = t || ""; res.classList.toggle("mal", !!mal); };

      function acaba(e) {
        final = e;
        if (!s.abierta()) return;
        const cerrar = boton("Cerrar", () => s.cerrar());
        if (e.estado === "publicado") {
          di("Publicado.");
          poner(pie, cerrar, /^https:\/\//.test(e.url || "") ? h("a", { class: "btn pri", href: e.url, target: "_blank", rel: "noopener noreferrer" }, "Verlo ↗") : null);
        } else if (e.estado === "incierto") {
          di("La red no ha contestado: puede que haya salido. Míralo en tu cuenta antes de repetir.", true);
          poner(pie, cerrar);
        } else {
          di(`No se ha publicado. ${e.motivo || ""}`, true);
          poner(pie, cerrar, e.error === "reconectar" ? boton("Conectar otra vez", () => { s.cerrar(); conectar(cuerpo.red); }, "pri") : boton("Probar otra vez", mirar, "pri"));
        }
        const b = pie.querySelector(".btn");
        if (b) b.focus({ preventScroll: true });
      }
      async function seguir(e) {
        final = e;
        poner(pie);
        while (s.abierta() && FASE[e.estado]) {
          di(FASE[e.estado]);
          await espera(1500);
          try { e = await pedir(`/api/redes/envios/${e.id}`); final = e; } catch (_) { di("Sin conexión con el ordenador. El envío sigue allí."); }
        }
        if (!FASE[e.estado]) acaba(e);
      }
      async function enviar(p, otra) {
        poner(pie);
        di("Enviando…");
        try { await seguir(await pedir(delPlugin("redes/publicar"), { ...cuerpo, huella: p.huella, otra_vez: otra })); } catch (e) {
          const b = (e && e.body) || {};
          if (b.previo) { await seguir(b.previo); return; }
          // Sin respuesta no se sabe si el ordenador lo recibió: se mira antes de ofrecer repetir.
          // Un error que no es del servidor (el túnel, un corte) tampoco lo dice.
          if (b.error && b.error !== "cambiado") { acaba({ estado: "fallido", motivo: motivo(e), error: b.error }); return; }
          if (!b.error) final = { estado: "incierto" };
          di(b.error ? motivo(e) : "No se sabe si ha llegado al ordenador. Vuelve a mirar antes de repetir.", true);
          poner(pie, boton("Volver a mirar", mirar, "pri"));
        }
      }
      async function mirar() {
        if (!s.abierta()) return;
        di("");
        poner(pie);
        poner(s.cuerpo, h("p", { class: "rd-sutil", role: "status" }, "Preparando…"));
        let p;
        try { p = await pedir(delPlugin("redes/preparar"), cuerpo); } catch (e) {
          final = { estado: "error", error: (e.body && e.body.error) || "error" };
          if (!s.abierta()) return;
          const reconecta = e.body && ["reconectar", "sin_cuenta"].includes(e.body.error);
          poner(s.cuerpo, h("p", { class: "rd-res mal", role: "alert" }, motivo(e)), h("div", { class: "rd-pie" }, boton("Cerrar", () => s.cerrar()), reconecta ? boton("Conectar", () => { s.cerrar(); conectar(cuerpo.red); }, "pri") : null));
          return;
        }
        if (!s.abierta()) return;
        final = { estado: "cancelado" };
        s.cuerpo.parentElement.querySelector("h2").textContent = `Publicar en ${p.nombre}`;
        const visto = h("div", { class: "rd-post" }, h("b", {}, p.usuario), p.texto ? h("p", { class: "rd-texto" }, p.texto) : null);
        if (p.medio) {
          const src = delPlugin(`medios/${p.medio.nombre}`), hueco = h("div", { class: "rd-medio" });
          const v = p.medio.tipo.startsWith("video/");
          const m = v ? h("video", { src, controls: true, playsinline: true, preload: "metadata", "aria-label": "El vídeo que se publica" }) : h("img", { src, alt: "La imagen que se publica" });
          m.addEventListener("error", () => poner(hueco, h("span", { class: "rd-sutil" }, `Este navegador no puede enseñar ${p.medio.nombre}. Se publicará igual.`)));
          hueco.append(m); visto.append(hueco);
        }
        const previo = p.previo;
        poner(s.cuerpo, visto, ...p.avisos.map((a) => h("p", { class: "rd-aviso" }, a)),
          h("p", { class: "rd-coste" }, p.usd ? h("span", {}, "Coste en tu cuenta de X: ", h("b", {}, `unos ${dolares(p.usd)}`), p.usd > 0.1 ? /*tr*/" (lleva un enlace; sin él, unos 0,015 $)" : "") : "Sin coste."), res, pie);
        if (previo && previo.estado !== "incierto") { await seguir(previo); return; }
        if (previo) di("Un envío anterior quedó sin confirmar. Mira en tu cuenta que no haya salido antes de repetir.", true);
        // Recién abierta no responde: un doble toque dentro del plugin no puede publicar.
        const b = boton(previo ? "No salió: publicar" : "Publicar ahora", () => { if (!b.disabled) enviar(p, !!previo); }, "pri");
        b.disabled = true;
        setTimeout(() => { b.disabled = false; }, 1000);
        poner(pie, boton("Cancelar", () => s.cerrar()), b);
      }
      mirar();
    });
  }

  window.SBRedes = { conectar, publicar, abierta: () => !!actual };
})();
