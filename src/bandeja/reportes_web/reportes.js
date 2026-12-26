"use strict";
// Vista «Reportes»: un interruptor diario, semanal y mensual por proyecto (apagados de serie) y los reportes hechos.
(function () {
  const { api, h, poner, punto } = BandejaExt;
  const S = { datos: null, error: "", aviso: "", abiertos: new Map(), ocupado: false, huella: "", ultimo: 0 };
  const NOMBRES = { diario: "Diario", semanal: "Semanal", mensual: "Mensual" };
  const nodo = h("div", { class: "rep" });

  const dia = (iso, extra) => new Date(`${iso}T12:00:00`).toLocaleDateString("es-ES", { day: "numeric", month: "short", ...extra });
  const rango = (r) => (r.desde === r.hasta ? dia(r.hasta) : `${dia(r.desde)} – ${dia(r.hasta)}`);
  const numero = (n) => Number(n).toLocaleString("es-ES");

  async function pedir(metodo, ruta, cuerpo) {
    if (S.ocupado) return;
    S.ocupado = true; S.aviso = "";
    try { S.datos = await api(ruta, { metodo, cuerpo }); }
    catch (e) { S.aviso = e.status === 0 ? "Sin conexión con tu ordenador." : e.message || "No se pudo."; }
    S.ocupado = false; pintar();
  }

  function interruptor(p, tipo) {
    return h("button", {
      class: `rep-sw${p[tipo] ? " on" : ""}`, type: "button", role: "switch", "aria-checked": p[tipo] ? "true" : "false",
      "aria-label": `Reporte ${NOMBRES[tipo].toLowerCase()} de ${p.nombre}`,
      onclick: () => pedir("PUT", "/api/informes-ajustes", { scope: p.id, tipo, activo: !p[tipo] }),
    }, h("span", { class: "rep-pista", "aria-hidden": "true" }, h("i")), NOMBRES[tipo]);
  }

  // Encendido y sin nada: por qué está vacío y cuándo llega el primero.
  const CUANDO = { diario: "El diario llega a las 8:00 del día siguiente.", semanal: "El semanal llega el lunes siguiente, desde las 8:00.", mensual: "El mensual llega el día 1 del mes siguiente, desde las 8:00." };
  function sinReportes(proyectos) {
    const puestos = Object.keys(CUANDO).filter((t) => proyectos.some((p) => p[t]));
    if (!puestos.length) return "Aún no hay reportes.";
    return ["Aún no hay reportes: solo salen si en esos días hubo algo cerrado o que ver.", "Cuando cierres algo:", ...puestos.map((t) => CUANDO[t])].join(" ");
  }

  function ajustes() {
    const filas = S.datos.proyectos.map((p) => h("div", { class: "rep-fila" },
      h("span", { class: "rep-nombre" }, punto(p.color), p.nombre),
      Object.keys(NOMBRES).map((t) => interruptor(p, t)),
      h("button", { class: "btn sm", type: "button", "aria-label": `Hacer ahora el reporte de ${p.nombre}`, onclick: () => pedir("POST", "/api/informes", { scope: p.id, tipo: "semanal" }) }, "Hacer uno ahora")));
    const { gasto } = S.datos;
    return h("section", { class: "rep-caja" },
      h("p", { class: "rep-nota" }, "Apagados de serie. Cada reporte gasta una llamada corta a Haiku de tu suscripción. Los automáticos solo salen si hubo algo cerrado o que ver: el diario, hasta 31 al mes por proyecto; el semanal, 4 o 5; el mensual, 1. Con todo en pausa esperan. Al encender uno se prepara ya el último periodo."),
      gasto ? h("p", { class: "rep-nota" }, `El último gastó ${numero(gasto)} tokens.`) : null,
      filas,
      h("p", { class: "rep-nota" }, "El diario sale cada mañana con lo de ayer, el semanal los lunes y el mensual el día 1. «Hacer uno ahora» resume los últimos 7 días."));
  }

  function enlace(v) {
    const seguro = /^(https?:\/\/|\/api\/visuales\/)/.test(v.url);
    if (!seguro) return null;
    return h("a", { class: `rep-ver${v.clase === "imagen" ? " img" : ""}`, href: v.url, target: "_blank", rel: "noopener noreferrer", title: v.titulo },
      v.clase === "imagen" ? h("img", { src: v.url, alt: v.titulo, loading: "lazy" }) : h("span", {}, `${v.titulo || v.url} ↗`));
  }

  function fila(texto, sub, fn) {
    return h("button", { class: "rep-item", type: "button", onclick: fn }, h("span", {}, texto), sub ? h("small", {}, sub) : null);
  }

  // `vistos`: cuántos de `total` se enseñan (un bloque puede meterlos todos en una sola caja).
  function bloque(titulo, total, hijos, vacio, vistos = hijos.length) {
    return h("div", { class: "rep-bloque" },
      h("h4", {}, titulo, total ? h("span", {}, ` ${total}`) : null),
      hijos.length ? hijos : h("p", { class: "rep-nota" }, vacio),
      total > vistos ? h("p", { class: "rep-nota" }, `y ${total - vistos} más`) : null);
  }

  function objetivo(o) {
    const nuevas = o.enPeriodo ? `+${o.enPeriodo} en estos días` : "";
    return h("div", { class: "rep-obj" },
      h("span", {}, o.logrado ? `✓ ${o.titulo}` : o.titulo),
      h("small", {}, [o.total ? `${o.hechas} de ${o.total} tareas` : "Sin tareas", nuevas].filter(Boolean).join(" · ")));
  }

  function consumo(c) {
    const parte = c.parte === null || c.parte === undefined ? "" : c.parte > 0 && c.parte < 1 ? "menos del 1 %" : `${Math.round(c.parte)} %`;
    return h("p", { class: "rep-consumo" }, `Consumo: ${numero(c.tokens)} tokens`, parte ? h("small", {}, ` (${parte} de lo gastado en esos días)`) : null);
  }

  function preguntar(r, p) {
    BandejaExt.hablarDe({
      campo: "informe", id: r.id, scope: r.scope, ruta: `/api/informes/${encodeURIComponent(r.id)}/preguntar`,
      titulo: `${p.nombre} · ${rango(r)}`, cabecera: "Pregunta al reporte",
      vacio: "Pregunta lo que quieras sobre este reporte: Claude lo recibe con tu primer mensaje.",
    });
  }

  function reporte(r, i) {
    const p = S.datos.proyectos.find((x) => x.id === r.scope) || { nombre: r.scope };
    const abierto = S.abiertos.has(r.id) ? S.abiertos.get(r.id) : i === 0;
    const hecho = r.hecho.map((t) => fila(t.titulo, t.detalle, () => BandejaExt.abrirTarea(t.id)));
    const espera = r.espera.map((e) => fila(e.titulo, e.tipo === "tuya" ? "Tarea tuya" : "Te pregunta", () => (e.tipo === "chat" ? BandejaExt.abrirSesion(e.id) : BandejaExt.abrirTarea(e.id))));
    const titular = r.titular || (r.sinNada ? "Sin nada cerrado en estos días" : `${r.hechoTotal} ${r.hechoTotal === 1 ? "tarea cerrada" : "tareas cerradas"}`);
    return h("details", { class: "rep-caja rep-rep", open: abierto, ontoggle: (ev) => S.abiertos.set(r.id, ev.target.open) },
      h("summary", {}, h("small", {}, punto(p.color), `${p.nombre} · ${NOMBRES[r.tipo]} · ${rango(r)}`), h("b", {}, titular)),
      r.frenado ? h("p", { class: "rep-nota" }, "Sin resumen de Claude: el proyecto llegó a su límite semanal de tokens. Sube o quita el límite en «En directo» → «Límites por proyecto» y pulsa «Hacer uno ahora».") : null,
      (r.resumen || []).length ? h("ul", { class: "rep-resumen" }, r.resumen.map((t) => h("li", {}, t))) : null,
      r.consumo ? consumo(r.consumo) : null,
      (r.objetivos || []).length ? bloque("Objetivos", 0, r.objetivos.map(objetivo), "") : null,
      r.ver.length ? bloque("Para ver", r.ver.length, [h("div", { class: "rep-vistas" }, r.ver.map(enlace))], "", r.ver.length) : null,
      bloque("Hecho", r.hechoTotal, hecho, "Nada cerrado."),
      bloque("Te espera", r.esperaTotal, espera, "Nada te esperaba."),
      h("button", { class: "btn sm rep-preguntar", type: "button", onclick: () => preguntar(r, p) }, "Preguntar en un chat"));
  }

  function pintar() {
    if (!S.datos) { poner(nodo, h("div", { class: S.error ? "empty" : "loading" }, S.error || "Cargando…")); return; }
    const { proyectos, preparando, reportes } = S.datos;
    if (!proyectos.length) { poner(nodo, h("p", { class: "empty" }, "Añade un proyecto y aquí podrás encender sus reportes.")); return; }
    poner(nodo, ajustes(),
      S.aviso ? h("p", { class: "rep-aviso", role: "alert" }, S.aviso) : null,
      preparando.length ? h("p", { class: "rep-aviso", role: "status" }, "Preparando el reporte… suele tardar menos de un minuto.") : null,
      reportes.length ? reportes.map(reporte) : h("p", { class: "empty" }, preparando.length ? "" : sinReportes(proyectos)));
  }

  async function cargar() {
    S.ultimo = Date.now();
    try { S.datos = await api("/api/informes"); S.error = ""; }
    catch (e) { S.error = e.status === 0 ? "Sin conexión con tu ordenador." : "No se pudieron cargar los reportes."; }
    const huella = JSON.stringify([S.datos, S.error]);
    if (huella !== S.huella) { S.huella = huella; pintar(); }
  }

  setInterval(() => {
    if (!nodo.isConnected || document.hidden || S.ocupado) return;
    if (Date.now() - S.ultimo >= (S.datos && S.datos.preparando.length ? 3000 : 30000)) cargar();
  }, 1000);

  BandejaExt.vista("reportes", { montar(donde) { if (donde) donde.replaceWith(nodo); S.huella = ""; pintar(); cargar(); } });
})();
