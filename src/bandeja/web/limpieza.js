"use strict";
// Limpieza del tablero. En «En directo» (una línea plegada) y en la Bandeja: las tareas que quizá sobran, con su motivo, para
// aceptar o descartar de un toque (y deshacer). En «En directo» porque con el Feed la Bandeja puede no estar a la vista. En Ajustes: la pasada con Claude, apagada de serie, con su frecuencia y lo que cuesta. Lo que escriben las
// personas y los agentes se pinta con textContent.
(function () {
  const ext = window.BandejaExt;
  if (!ext) return;
  const { api, h } = ext;
  const VISIBLES = 4;
  const S = { datos: null, todas: false, hechas: false, ocupada: "", aviso: "", espera: null };
  const bandeja = h("section", { class: "limp", "aria-label": "Limpieza del tablero" });
  const directo = h("div", { class: "limp limp-directo" });
  const ajustes = h("section", { class: "pm limp-aj", "aria-label": "Limpieza del tablero" });

  const VERBO = { cancelar: "Cancelar tarea", aparcar: "Aparcar" };
  const HECHO = { cancelar: "Cancelada", aparcar: "Aparcada", cerrar: "Cerrada sola" };
  const miles = (n) => (n >= 1000 ? `${Math.round(n / 100) / 10}k` : String(n));

  function fila(p) {
    const ocupada = S.ocupada === p.id;
    const boton = (clase, texto, ruta) => h("button", { class: clase, type: "button", disabled: !!S.ocupada, "aria-label": `${texto} ${p.id}`, onclick: () => mandar(ruta, p) }, texto);
    return h("li", { class: `limp-fila${ocupada ? " va" : ""}`, "data-tarea": p.id },
      h("div", { class: "limp-texto" },
        h("p", { class: "limp-titulo" }, h("button", { class: "limp-id", type: "button", onclick: () => ext.abrirTarea && ext.abrirTarea(p.id) }, p.id), " ", p.titulo),
        p.codigo === "claude" ? h("p", { class: "limp-claude" }, "Lo propone Claude") : null,
        h("p", { class: "limp-motivo" }, p.motivo),
        p.esperan ? h("p", { class: "limp-motivo" }, p.esperan === 1 ? "1 tarea la espera." : /*tr*/`${p.esperan} tareas la esperan.`) : null),
      h("div", { class: "limp-botones" }, boton("btn sm pri", VERBO[p.accion], "aceptar"), boton("btn sm", "Dejarla", "descartar")));
  }

  function hecha(x) {
    return h("li", { class: "limp-fila hecha", "data-tarea": x.id },
      h("div", { class: "limp-texto" }, h("p", { class: "limp-titulo" }, h("span", { class: "limp-estado" }, HECHO[x.accion]), " ", x.id, " · ", x.titulo), x.accion === "cerrar" ? h("p", { class: "limp-motivo" }, x.motivo) : null),
      h("div", { class: "limp-botones" }, h("button", { class: "btn sm", type: "button", disabled: !!S.ocupada, "aria-label": /*tr*/`Deshacer ${x.id}`, onclick: () => mandar("deshacer", x) }, "Deshacer")));
  }

  // La lista, igual en los dos sitios; `titulo` solo en la Bandeja (en «En directo» ya lo pone la línea plegada)
  function lista(titulo) {
    const d = S.datos;
    const n = d.propuestas.length, k = d.hechas.length;
    const ver = S.todas ? d.propuestas : d.propuestas.slice(0, VISIBLES);
    return [
      titulo ? h("h2", {}, "Limpieza del tablero") : null,
      h("p", { class: "limp-sub" }, n === 0 ? "No queda nada por revisar." : n === 1 ? "1 tarea quizá sobra. No se toca hasta que tú lo digas." : /*tr*/`${n} tareas quizá sobran. No se toca ninguna hasta que tú lo digas.`),
      S.aviso ? h("p", { class: "limp-aviso", role: "status" }, S.aviso) : null,
      n ? h("ul", { class: "limp-lista" }, ...ver.map(fila)) : null,
      n > VISIBLES ? h("button", { class: "btn sm limp-mas", type: "button", "aria-expanded": String(S.todas), onclick: () => { S.todas = !S.todas; pintar(); } }, S.todas ? "Ver menos" : /*tr*/`Ver las ${n}`) : null,
      k ? h("button", { class: "limp-hechas", type: "button", "aria-expanded": String(S.hechas), onclick: () => { S.hechas = !S.hechas; pintar(); } }, /*tr*/`Hechas (${k})`) : null,
      k && S.hechas ? h("ul", { class: "limp-lista" }, ...d.hechas.map(hecha)) : null,
    ].filter(Boolean);
  }

  function pintarListas() {
    const d = S.datos;
    const si = !!d && d.disponible;
    bandeja.hidden = !si || (!d.propuestas.length && !d.hechas.length && !S.aviso);
    bandeja.replaceChildren(...(bandeja.hidden ? [] : lista(true)));
    directo.replaceChildren(...(si ? lista(false) : []));
    if (ext.resumen) ext.resumen("limpieza");
  }

  function resumen() {
    const d = S.datos;
    if (!d) return "";
    const n = d.propuestas.length;
    return n === 0 ? "Nada que revisar" : n === 1 ? "1 tarea quizá sobra" : /*tr*/`${n} tareas quizá sobran`;
  }

  function coste(d) {
    const p = d.pasada;
    if (d.revisando) return "Revisando ahora…";
    if (p && p.error === "agotada") return "La última no se hizo: tu uso de Claude está al límite.";
    if (p && p.error) return "La última falló: Claude no respondió. Las reglas siguen funcionando.";
    if (p && p.tokens) {
      const euros = typeof p.coste === "number" ? /*tr*/` (≈ ${p.coste.toFixed(3)} $ a precio de API)` : "";
      return /*tr*/`Última pasada: ${p.revisadas} tareas, ${miles(p.tokens)} tokens${euros}.`;
    }
    return d.estimacion ? /*tr*/`Una pasada ahora gastaría unos ${miles(d.estimacion)} tokens de tu suscripción.` : "Ahora no hay tareas que revisar.";
  }

  function pintarAjustes() {
    const d = S.datos;
    const cabeza = [h("h2", {}, "Limpieza del tablero"),
      h("p", { class: "pm-sub" }, "En «En directo» te propone qué tareas sobran: repetidas, ya hechas, sin objetivo vivo o paradas. Esas reglas no gastan nada. Las que fallaron y ya resolvió otra tarea las cierra Claude solo, con un gasto pequeño, y puedes deshacerlo. Además, Claude puede repasarlas cada cierto tiempo: eso sí gasta suscripción y viene apagado. Claude se equivoca cerca de 1 de cada 3 veces: sus propuestas salen marcadas y detrás de las de las reglas.")];
    if (!d || !d.disponible) { ajustes.replaceChildren(); return; }
    const op = [["nunca", "Nunca"], ["diaria", "Cada día"], ["semanal", "Cada semana"]];
    ajustes.replaceChildren(...[...cabeza,
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Repaso con Claude" },
        ...op.map(([v, t]) => h("button", { type: "button", role: "radio", class: d.frecuencia === v ? "on" : "", "aria-checked": String(d.frecuencia === v), disabled: !!S.ocupada, onclick: () => frecuencia(v) }, t))),
      h("p", { class: "pm-nota", role: "status" }, coste(d)),
      h("button", { class: "btn sm", type: "button", disabled: d.revisando || !!S.ocupada || !d.estimacion, onclick: revisar }, "Repasar ahora con Claude"),
      S.aviso ? h("p", { class: "pm-aviso mal", role: "status" }, S.aviso) : null,
    ].filter(Boolean));
  }

  function pintar() { pintarListas(); pintarAjustes(); }

  // Una lectura a la vez: si mientras llega otra petición, se lee una vez más al acabar
  let leyendo = false, otra = false, pronto = null;
  async function cargar() {
    if (leyendo) { otra = true; return; }
    leyendo = true;
    do {
      otra = false;
      try { S.datos = await api("/api/limpieza"); }
      catch (_) { break; } // sin ruta o sin conexión: se queda como estaba
      apuntar();
      pintar();
      vigilar();
    } while (otra);
    leyendo = false;
  }
  // Los avisos de cambios llegan en ráfagas y a las tres secciones: se juntan en una sola lectura
  const cambios = (lista) => {
    if (S.ocupada || !interesa(lista)) return;
    clearTimeout(pronto);
    pronto = setTimeout(cargar, 1500);
  };
  // Mientras hay una pasada en marcha, se mira cada poco hasta que acaba
  function vigilar() {
    clearTimeout(S.espera);
    if (S.datos && S.datos.revisando) S.espera = setTimeout(cargar, 3000);
  }

  async function llamar(clave, ruta, opciones) {
    if (S.ocupada) return;
    S.ocupada = clave; S.aviso = ""; pintar();
    try {
      S.datos = await api(ruta, opciones);
      S.aviso = S.datos.aviso || "";
      if (ext.recargarTareas) Promise.resolve(ext.recargarTareas()).catch(() => {});
    } catch (e) {
      S.aviso = e.status === 0 ? "Sin conexión con el PC." : e.message || "No se pudo hacer.";
      try { S.datos = await api("/api/limpieza"); } catch (_) { /* se queda como estaba */ }
    }
    S.ocupada = "";
    pintar();
    vigilar();
  }
  const RUTAS = { aceptar: "/api/limpieza/aceptar", descartar: "/api/limpieza/descartar", deshacer: "/api/limpieza/deshacer" };
  const mandar = (que, p) => llamar(p.id, RUTAS[que], { metodo: "POST", cuerpo: { id: p.id, huella: p.huella || "" } });
  const frecuencia = (v) => llamar("frecuencia", "/api/limpieza", { metodo: "PUT", cuerpo: { frecuencia: v } });
  const revisar = () => llamar("revisar", "/api/limpieza/revisar", { metodo: "POST", cuerpo: {} });

  const interesa = (lista) => lista.some(([c, id]) => c === "tasks" || c === "goals" || (c === "config" && String(id).startsWith("limpieza")));
  // «En directo» y Ajustes solo se apuntan si esta instalación usa esta limpieza: con la de una extensión no sale nada
  let apuntadas = false;
  function apuntar() {
    if (apuntadas || !S.datos || !S.datos.disponible) return;
    apuntadas = true;
    ext.seccion("directo", {
      id: "limpieza", orden: 900, titulo: "Limpieza del tablero", resumen,
      montar(donde) { donde.append(directo); pintarListas(); cargar(); },
      cambios,
      refrescar: cargar,
    });
    ext.seccion("ajustes", {
      id: "limpieza",
      montar(donde) { donde.append(ajustes); pintarAjustes(); cargar(); },
      cambios,
    });
  }
  ext.seccion("bandeja", {
    id: "limpieza", orden: 900,
    montar(donde) { donde.append(bandeja); pintarListas(); },
    cambios,
  });
  // La primera lectura, cuando ya hay sesión y la app cargó (sea cual sea la vista en la que se entra)
  const listo = () => document.documentElement.dataset.sbListo === "1";
  if (listo()) cargar();
  else {
    const mira = new MutationObserver(() => { if (listo()) { mira.disconnect(); cargar(); } });
    mira.observe(document.documentElement, { attributes: true, attributeFilter: ["data-sb-listo"] });
  }
})();
