"use strict";
// Vista «Reportes»: un interruptor semanal y otro mensual por proyecto (apagados de serie) y los reportes hechos.
(function () {
  const { api, h, poner, punto } = BandejaExt;
  const S = { datos: null, error: "", aviso: "", abiertos: new Map(), ocupado: false, huella: "", ultimo: 0 };
  const NOMBRES = { semanal: "Semanal", mensual: "Mensual" };
  const nodo = h("div", { class: "rep" });

  const dia = (iso, extra) => new Date(`${iso}T12:00:00`).toLocaleDateString("es-ES", { day: "numeric", month: "short", ...extra });
  const rango = (r) => `${dia(r.desde)} – ${dia(r.hasta)}`;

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
      "aria-label": `Reporte ${tipo} de ${p.nombre}`,
      onclick: () => pedir("PUT", "/api/informes-ajustes", { scope: p.id, tipo, activo: !p[tipo] }),
    }, h("span", { class: "rep-pista", "aria-hidden": "true" }, h("i")), NOMBRES[tipo]);
  }

  function ajustes() {
    const filas = S.datos.proyectos.map((p) => h("div", { class: "rep-fila" },
      h("span", { class: "rep-nombre" }, punto(p.color), p.nombre),
      interruptor(p, "semanal"), interruptor(p, "mensual"),
      h("button", { class: "btn sm", type: "button", "aria-label": `Hacer ahora el reporte de ${p.nombre}`, onclick: () => pedir("POST", "/api/informes", { scope: p.id, tipo: "semanal" }) }, "Hacer uno ahora")));
    return h("section", { class: "rep-caja" }, filas,
      h("p", { class: "rep-nota" }, "Apagados de serie. El semanal sale los lunes y el mensual el día 1; cada uno gasta una llamada corta de tu suscripción. «Hacer uno ahora» resume los últimos 7 días."));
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
      r.ver.length ? bloque("Para ver", r.ver.length, [h("div", { class: "rep-vistas" }, r.ver.map(enlace))], "", r.ver.length) : null,
      bloque("Hecho", r.hechoTotal, hecho, "Nada cerrado."),
      bloque("Te espera", r.esperaTotal, espera, "Nada te esperaba."));
  }

  function pintar() {
    if (!S.datos) { poner(nodo, h("div", { class: S.error ? "empty" : "loading" }, S.error || "Cargando…")); return; }
    const { proyectos, preparando, reportes } = S.datos;
    if (!proyectos.length) { poner(nodo, h("p", { class: "empty" }, "Añade un proyecto y aquí podrás encender sus reportes.")); return; }
    poner(nodo, ajustes(),
      S.aviso ? h("p", { class: "rep-aviso", role: "alert" }, S.aviso) : null,
      preparando.length ? h("p", { class: "rep-aviso", role: "status" }, "Preparando el reporte… suele tardar menos de un minuto.") : null,
      reportes.length ? reportes.map(reporte) : h("p", { class: "empty" }, preparando.length ? "" : "Aún no hay reportes."));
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
