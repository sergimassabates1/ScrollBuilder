// Lo que espera algo de la persona, en el Feed (`bandeja.esperan`): una carta por tarea, ya preparada (`dato.ayuda`): el correo
// escrito, las opciones de una decisión o los pasos con lo que hay que copiar. Debajo, siempre lo mismo: «Comentar», «No ahora» y
// «No la haré». Lo carga `cartas.js`; sus datos son `esperan` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  const HORA = 3600e3;
  const ruta = (id, accion) => `/api/tareas/${encodeURIComponent(id)}/${accion}`;
  const propia = (id, accion) => `/api/esperan/${encodeURIComponent(id)}/${accion}`;
  const correos = new Map(); // tarea → el correo como lo va dejando la persona: repintar la carta no lo pierde
  const comentarios = new Map(); // tarea → lo escrito en «Comentar» sin enviar

  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const PZ = window.SBPIEZAS;
    const abrir = (id) => window.BandejaExt.abrirTarea(id);
    const ayuda = (c) => c.dato.ayuda || null;
    const deClaude = (c) => !!(c.dato.claude && window.SBN.tareasDeClaude());
    const enviar = (ctx, texto, url, opciones) => ({ texto, commit: (s) => ctx.apiSeguro(url, { etiqueta: "Respuesta", seguir: s, ...opciones }) });
    const hecha = (ctx, c) => enviar(ctx, "Hecho", `/api/tareas/${encodeURIComponent(c.dato.id)}`, { metodo: "PATCH", cuerpo: { if_version: c.dato.version, cambios: { status: "done" } } });
    const aClaude = (ctx, c) => enviar(ctx, "Tarea enviada a la IA", ruta(c.dato.id, "quien"), { metodo: "POST", cuerpo: { claude: true, if_version: c.dato.version } });
    // «No ahora» no cancela nada: la carta vuelve mañana.
    const ahoraNo = (ctx, c) => enviar(ctx, "Vuelve mañana", "/api/mazo/posponer", { metodo: "POST", cuerpo: { key: c.key, hasta: new Date(Date.now() + 24 * HORA).toISOString() } });

    // Lo que la persona decide o comenta: queda en la tarea y Claude la sigue con ello.
    function contestar(ctx, J, c, texto, aviso) {
      const a = enviar(ctx, aviso, propia(c.dato.id, "responder"), { metodo: "POST", cuerpo: { if_version: c.dato.version, texto }, texto });
      ctx.decidir(J, c, a.texto, a.commit, "respuesta");
    }
    function comentar(ctx, J, c, v) {
      if (J.hoja || J.ocupada) return;
      const id = c.dato.id;
      ctx.abrirCuadro(J, v, {
        titulo: "Tu comentario", ayuda: "Dilo o escríbelo: Claude sigue con ello", etiqueta: "Tu comentario", enviar: "Enviar",
        clave: `espera:${id}`, leer: () => comentarios.get(id) || "", guardar: (t) => { comentarios.set(id, t); },
        alEnviar: (texto) => {
          if (!texto) return "Escribe o dicta tu comentario.";
          ctx.cerrarHoja();
          comentarios.delete(id);
          contestar(ctx, J, c, texto, "Enviado a Claude");
          return "";
        },
      });
    }

    // «No la haré»: se cancela. Si otras la esperan, antes se dice qué pasa con ellas.
    function cancelar(ctx, J, c, dependientes) {
      const id = c.dato.id;
      ctx.decidir(J, c, "No la harás: tarea cancelada", (s) => ctx.apiSeguro(ruta(id, "cancelar"), { metodo: "POST", cuerpo: { if_version: c.dato.version, dependientes, motivo: "No la voy a hacer" }, etiqueta: "Respuesta", seguir: s }),
        "descartar", () => ctx.api(ruta(id, "descancelar"), { metodo: "POST", cuerpo: {} }));
    }
    function noLaHare(ctx, J, c) {
      if (J.hoja || J.ocupada) return;
      const { h } = ctx;
      const n = c.dato.esperan;
      if (!n) { cancelar(ctx, J, c, "mantener"); return; }
      const opcion = (texto, detalle, que) => h("button", { class: "cj-r", type: "button", "data-que": que, onclick: () => { ctx.cerrarHoja(); cancelar(ctx, J, c, que); } }, h("b", {}, texto), h("small", {}, detalle));
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "No la haré" },
        h("p", { class: "cj-hoja-t" }, n === 1 ? "Otra tarea espera a esta. ¿Qué hacemos con ella?" : /*tr*/`${n} tareas esperan a esta. ¿Qué hacemos con ellas?`),
        h("div", { class: "cj-horas" }, opcion("Seguir sin esta", "Quedan libres de este bloqueo", "quitar"), opcion("Cancelar también", "Se puede deshacer", "cancelar")),
        h("button", { class: "cj-r sec", type: "button", onclick: () => ctx.cerrarHoja() }, "Atrás"));
      J.vista.el.append(hoja);
      J.hoja = hoja; J.hojaDe = null;
      hoja.querySelector("button").focus();
    }

    function pie(ctx, J, c, v) {
      const b = (texto, que, fn) => { const x = ctx.h("button", { class: "cj-link", type: "button", "data-resp": que }, texto); x.addEventListener("click", fn); return x; };
      return ctx.h("div", { class: "esp-pie" },
        b("Comentar", "comentar", () => comentar(ctx, J, c, v)),
        b("No ahora", "luego", () => { if (!J.hoja && !J.ocupada) { const a = ahoraNo(ctx, c); ctx.decidir(J, c, a.texto, a.commit, "mas-tarde"); } }),
        b("No la haré", "no", () => noLaHare(ctx, J, c)));
    }

    function boton(ctx, J, c, r, principal) {
      const b = ctx.h("button", { class: principal ? "cj-r pri" : "cj-r", type: "button", "data-resp": r.id }, r.label);
      b.addEventListener("click", () => ctx.responder(J, c, r, b));
      return b;
    }

    // El correo: a quién, asunto y texto, cada uno con su copiar y editable. Con Gmail conectado sale de aquí; si no, se abre en su correo.
    function correo(ctx, J, c) {
      const { h } = ctx;
      const id = c.dato.id, a = ayuda(c).correo;
      const previo = correos.get(id);
      const d = previo && previo.version === c.dato.version ? previo : { version: c.dato.version, para: a.para.join(", "), asunto: a.asunto, texto: a.texto };
      correos.set(id, d);
      const aviso = h("p", { class: "cj-ta-aviso", role: "status" });
      const campo = (clave, nombre, attrs) => {
        const e = h(clave === "texto" ? "textarea" : "input", { class: "esp-campo", "aria-label": nombre, "data-campo": clave, ...attrs });
        e.value = d[clave];
        const crecer = () => { if (clave === "texto" && e.isConnected) { e.style.height = "auto"; e.style.height = `${e.scrollHeight}px`; } };
        e.addEventListener("input", () => { d[clave] = e.value; aviso.textContent = ""; crecer(); if (abrirlo) abrirlo.href = enlace(); });
        requestAnimationFrame(crecer);
        return h("div", { class: `esp-fila${clave === "texto" ? " alto" : ""}` }, clave === "texto" ? null : h("span", { class: "esp-k", "aria-hidden": "true" }, nombre), e, window.SBPASOS.copiar(/*tr*/`Copiar: ${nombre}`, () => d[clave]));
      };
      const lista = () => d.para.split(/[,;\s]+/).filter(Boolean);
      const enlace = () => `mailto:${lista().map(encodeURIComponent).join(",")}?subject=${encodeURIComponent(d.asunto)}&body=${encodeURIComponent(d.texto)}`;
      const abrirlo = a && ayuda(c).gmail ? null : h("a", { class: "cj-r pri", href: enlace(), "data-resp": "abrir" }, "Abrir en mi correo");
      const caja = h("div", { class: "esp-correo" },
        campo(/*id*/"para", "Para", { type: "text", inputmode: "email", autocomplete: "off", placeholder: "Escribe su dirección" }),
        campo("asunto", "Asunto", { type: "text", autocomplete: "off" }), campo("texto", "Mensaje", { rows: "4" }));
      if (abrirlo) return [caja, h("div", { class: "esp-acts" }, abrirlo, boton(ctx, J, c, { id: "hecho", label: "Ya lo he enviado" }))];
      const mandar = h("button", { class: "cj-r pri", type: "button", "data-resp": "enviar" }, "Enviar");
      mandar.addEventListener("click", () => {
        if (J.hoja || J.ocupada) return;
        const falta = !lista().length ? [/*id*/"para", "Falta a quién se lo envías."] : !d.asunto.trim() ? ["asunto", "Falta el asunto."] : !d.texto.trim() ? ["texto", "El mensaje está vacío."] : null;
        if (falta) { aviso.textContent = falta[1]; caja.querySelector(`[data-campo="${falta[0]}"]`).focus(); return; }
        const cuerpo = { if_version: c.dato.version, para: lista(), asunto: d.asunto.trim(), texto: d.texto };
        ctx.decidir(J, c, /*tr*/`Correo para ${cuerpo.para.join(", ")}`, (s) => ctx.apiSeguro(propia(id, "correo"), { metodo: "POST", cuerpo, etiqueta: "Respuesta", seguir: s }).then((r) => { correos.delete(id); return r; }), "respuesta");
      });
      return [caja, aviso, h("div", { class: "esp-acts" }, mandar)];
    }

    function decision(ctx, J, c, v) {
      const { h } = ctx;
      const filas = ayuda(c).opciones.map((o, k) => {
        const b = PZ.opcion({ letra: String.fromCharCode(65 + k), label: o.label, efecto: o.efecto, rec: o.recomendada, attrs: { "data-resp": /*id*/`o${k}` } });
        b.addEventListener("click", () => { if (!J.hoja && !J.ocupada) contestar(ctx, J, c, o.label, /*tr*/`Decidido: ${o.label.slice(0, 60)}`); });
        return b;
      });
      const otra = PZ.opcion({ letra: "…", label: "Otra respuesta", attrs: { "data-resp": "otra" } });
      otra.addEventListener("click", () => comentar(ctx, J, c, v));
      return [h("div", { class: "esp-ops" }, ...filas, otra)];
    }

    function cuerpo(ctx, J, c, v) {
      const { h } = ctx;
      const a = ayuda(c);
      const claude = { id: "claude", label: "Enviar tarea a la IA" }, hecho = { id: "hecho", label: "Hecho" };
      const ver = () => { const b = h("button", { class: a ? "cj-r pri" : "cj-r", type: "button", "data-resp": "ver" }, "Ver la tarea"); b.addEventListener("click", () => abrir(c.dato.id)); return b; };
      if (!a) return [h("div", { class: "esp-acts" }, boton(ctx, J, c, hecho, true), deClaude(c) ? boton(ctx, J, c, claude) : ver())];
      // Con la tarea sin enseñar entera (o con otro lanzador) no se le da a Claude desde aquí: se abre antes.
      if (a.quien === "claude") return [h("div", { class: "esp-acts" }, deClaude(c) ? boton(ctx, J, c, claude, true) : ver())];
      if (a.tipo === "correo") return correo(ctx, J, c);
      if (a.tipo === "decision") return decision(ctx, J, c, v);
      return [window.SBPASOS.dom(a.pasos.map((p) => ({ texto: p.texto, comando: "", valor: p.copiar }))), h("div", { class: "esp-acts" }, boton(ctx, J, c, hecho, true))];
    }

    api.tipo({
      id: "espera", nombre: "Te espera", sello: "#0f8a8a", detalle: "Tareas que solo avanzan si haces algo", respuestas: ["Hecho", "Enviar tarea a la IA"],
      fuentes: [{ clave: "esperan", fuente: "espera" }],
      carta: (it) => ({
        titulo: it.title, texto: it.texto || "", medios: [], pasos: [], sesion: null, tarea: it.id,
        detalle: [it.ayuda && it.original !== it.title ? it.original : "", it.detalle].filter(Boolean),
        cifras: it.bloquea ? [{ k: "Desbloquea", v: String(it.bloquea) }] : [],
      }),
      respuestasDe: (c) => (c.dato.ayuda && c.dato.ayuda.quien === "claude" ? [] : [{ id: "hecho", label: "Hecho", primaria: true }]).concat(deClaude(c) ? [{ id: "claude", label: "Enviar tarea a la IA" }] : []),
      ui: {
        sinComentar: true, // va al pie, con las otras dos
        compacta: (ctx, J, c, v) => {
          const b = (clase, texto, que, fn) => { const x = ctx.h("button", { class: clase, type: "button", "data-resp": que }, texto); x.addEventListener("click", () => { J.vista = v; fn(); }); return x; };
          return { comentar: b("cj-comentar", "Comentar", "comentar", () => comentar(ctx, J, c, v)), menu: [b("cj-bar-b", "No la haré", "no", () => noLaHare(ctx, J, c))] };
        },
        etiquetas: { descartar: "No ahora" },
        dom: (ctx, J, c, st, v) => {
          const falta = ayuda(c) && ayuda(c).falta;
          return [falta ? ctx.h("p", { class: "esp-falta" }, ctx.h("b", {}, "Falta: "), falta) : null, ...cuerpo(ctx, J, c, v), v.compacto ? null : pie(ctx, J, c, v)].filter(Boolean);
        },
        accion: (ctx, J, c, r) => (r.id === "claude" ? aClaude(ctx, c) : hecha(ctx, c)),
        descartar: (ctx, J, c) => ahoraNo(ctx, c),
      },
    });
  });
})();
