// La carta «Reparto semanal» del Feed: validar o cambiar qué parte de las tareas automáticas toca a cada
// proyecto (`cuotas_carta.py`). Lo carga `cartas.js`; sus datos son `reparto_semanal` de `/api/bandeja`.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const nombre = (c, id) => (c.dato.nombres && c.dato.nombres[id]) || id;
    const guardar = (ctx, c, pct, texto) => ({ texto, commit: (s) => ctx.apiSeguro("/api/automaticas/reparto", { metodo: "PUT", cuerpo: { pct }, etiqueta: "Respuesta", seguir: s }) });

    const todoACero = (pct) => Object.values(pct || {}).every((v) => v === 0);

    // Un porcentaje por proyecto; solo se guarda si todos valen y suman 100.
    function cambiar(ctx, J, c) {
      const { h } = ctx;
      ctx.cerrarHoja();
      const ids = Object.keys(c.dato.pct);
      const cajas = ids.map((id) => h("input", { class: "cj-pct", type: "number", min: "0", max: "100", step: "1", inputmode: "numeric", "aria-label": `% de ${nombre(c, id)}`, value: String(c.dato.pct[id]) }));
      const num = (caja) => (caja.value.trim() === "" ? NaN : Number(caja.value));
      const suma = h("p", { class: "cj-hoja-t", role: "status" });
      const enviar = h("button", { class: "cj-r pri", type: "button" }, "Guardar");
      const atras = h("button", { class: "cj-r sec", type: "button", onclick: () => ctx.cerrarHoja() }, "Atrás");
      const valido = () => cajas.every((x) => num(x) >= 0 && num(x) <= 100) && Math.abs(cajas.reduce((a, x) => a + num(x), 0) - 100) < 0.05;
      const refrescar = () => {
        const t = Math.round(cajas.reduce((a, x) => a + (num(x) || 0), 0) * 10) / 10;
        suma.textContent = valido() ? `Suman ${t} %` : `Suman ${t} %: tienen que sumar 100`;
        suma.classList.toggle("cj-mal", !valido());
        enviar.disabled = !valido();
      };
      cajas.forEach((x) => x.addEventListener("input", refrescar));
      enviar.addEventListener("click", () => {
        if (!valido()) return;
        const pct = Object.fromEntries(ids.map((id, i) => [id, num(cajas[i])]));
        ctx.cerrarHoja();
        ctx.resolver(J, c, { id: "cambiar" }, null, pct);
      });
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "Cambiar el reparto" },
        h("p", { class: "cj-hoja-t" }, "Parte de las tareas automáticas por proyecto"),
        h("div", { class: "cj-cuotas" }, ...ids.map((id, i) => h("label", { class: "cj-cuota" }, h("span", {}, nombre(c, id)), cajas[i], h("span", { "aria-hidden": "true" }, "%")))),
        suma, h("div", { class: "cj-hoja-acts" }, atras, enviar));
      J.vista.el.append(hoja);
      J.hoja = hoja; J.hojaDe = null;
      refrescar();
      cajas[0].focus();
    }

    api.tipo({
      id: "cuotas", nombre: "Reparto semanal", sello: "#0f8b8d", detalle: "Qué parte de las tareas automáticas toca a cada proyecto", respuestas: ["Validar", "Cambiar"],
      fuentes: [{ clave: "reparto_semanal", fuente: "cuotas" }],
      carta: (it) => {
        const partes = Object.keys(it.pct || {}).map((id) => ({ k: (it.nombres || {})[id] || id, v: `${it.pct[id]} %` }));
        return {
          titulo: "Reparto de la semana", texto: todoACero(it.pct) ? "Todos están a 0 %: no arranca ninguna tarea automática." : partes.map((p) => `${p.k} ${p.v}`).join(" · "),
          detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null,
        };
      },
      // Con todo a 0 % no hay nada que validar: la API pide que sume 100.
      respuestasDe: (c) => (todoACero(c.dato.pct) ? [{ id: "cambiar", label: "Cambiar", primaria: true }] : [{ id: "validar", label: "Validar", primaria: true }, { id: "cambiar", label: "Cambiar" }]),
      ui: {
        sinComentar: true,
        sinAcciones: true, // se valida o se cambia: no se descarta ni se deja para luego
        izquierda: "El reparto se valida o se cambia.",
        elegir: (ctx, J, c, r) => { if (r.id !== "cambiar") return false; cambiar(ctx, J, c); return true; },
        accion: (ctx, J, c, r, pct) => (r.id === "validar" ? guardar(ctx, c, c.dato.pct, "Reparto validado") : pct ? guardar(ctx, c, pct, "Reparto cambiado") : null),
        descartar: () => null,
        masTarde: () => true,
      },
    });
  });
})();
