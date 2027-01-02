"use strict";
// El uso de las suscripciones de código (Claude, OpenCode Go, Codex): un anillo por cada una conectada en la
// cabecera, con su logo dentro y la principal primero; al pulsar, un panel con sus ventanas. Claude sale de
// `/api/uso` (con su aviso de ritmo) y la lista y la principal de `/api/suscripciones`. textContent siempre.
// app.js lo crea con `SBUSO({api, h, poner, hace, dentro, irAAjustes})` -> {nodo, cargar()}.
(function () {
  const VENTANAS = {
    five_hour: "Sesión (5 h)", seven_day: "Semana", seven_day_opus: "Semana · Opus",
    seven_day_sonnet: "Semana · Sonnet", seven_day_oauth_apps: "Semana · apps",
  };
  // Rótulo largo y corto de la cifra cuando solo hay una suscripción: qué ventana mide.
  const ETIQUETAS = {
    five_hour: ["Uso (5 h)", "Uso 5 h"], seven_day: ["Uso semanal", "Uso sem."], seven_day_opus: ["Uso semanal Opus", "Uso Opus"],
    seven_day_sonnet: ["Uso semanal Sonnet", "Uso Sonnet"], seven_day_oauth_apps: ["Uso semanal apps", "Uso apps"],
  };
  const COMO_SE_LEE = /*tr*/"Para saber cuánta semana queda, con la web a la vista o las tareas automáticas encendidas, si el dato tiene más de 15 minutos se pide a Claude Haiku que conteste «ok», como mucho una vez cada 15 minutos. Sale de tu suscripción.";
  const LECTURA_APAGADA = /*tr*/"La lectura de cuota está apagada («leer_cuota = false»): el dato solo llega cuando Claude trabaja. Sin uno reciente, tus límites no se pueden comprobar y las tareas automáticas no arrancan.";
  const SVG = "http://www.w3.org/2000/svg";
  const nivel = (frac) => (frac >= 0.95 ? "alto" : frac >= 0.8 ? "medio" : "bajo");
  const pct = (frac) => `${Math.round((+frac || 0) * 100)} %`;

  function anillo(frac, tam) {
    const r = tam / 2 - 1.5, c = 2 * Math.PI * r;
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", `0 0 ${tam} ${tam}`);
    svg.setAttribute("width", tam); svg.setAttribute("height", tam);
    svg.setAttribute("class", `anillo ${frac === null ? "vacio" : nivel(frac)}`);
    svg.setAttribute("aria-hidden", "true");
    const circulo = (cls) => {
      const el = document.createElementNS(SVG, "circle");
      el.setAttribute("cx", tam / 2); el.setAttribute("cy", tam / 2); el.setAttribute("r", r);
      el.setAttribute("class", cls);
      return el;
    };
    const pista = circulo("pista"), arco = circulo("arco");
    const f = Math.min(Math.max(+frac || 0, 0), 1);
    arco.setAttribute("stroke-dasharray", `${(f * c).toFixed(2)} ${c.toFixed(2)}`);
    arco.setAttribute("transform", `rotate(-90 ${tam / 2} ${tam / 2})`);
    svg.append(pista, arco);
    return svg;
  }

  // Cada parte por su lado: juntas, en inglés salen al revés («31 Thu»)
  const diaCorto = (d) => `${d.toLocaleDateString("es-ES", { weekday: "short" })} ${d.getDate()}`;

  function cuando(iso) {
    if (!iso) return "";
    const d = new Date(iso), s = (d.getTime() - Date.now()) / 1000;
    if (!isFinite(s)) return "";
    const fecha = `${diaCorto(d)}, ${horaCorta(d)}`;
    const falta = s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : s < 86400 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} d`;
    return `se reinicia en ${falta} (${fecha})`;
  }

  // Cuándo se acaba la semana de Claude a este ritmo (`agotaAt`, del servidor) frente a su renovación.
  // «se acaba» solo si cae antes de la renovación; «llega» con ritmo medido y sin agotarse antes.
  const horaCorta = (d) => d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  function avisoAgota(dato) {
    const semana = dato && dato.windows && dato.windows.seven_day;
    if (!semana || dato.pendiente == null) return null;
    const fin = dato.agotaAt ? new Date(dato.agotaAt) : null, renueva = semana.resetsAt ? new Date(semana.resetsAt) : null;
    if (!fin || !isFinite(fin.getTime()) || (renueva && isFinite(renueva.getTime()) && fin >= renueva)) {
      return { agota: false, texto: "A este ritmo llega a la renovación" };
    }
    const hoy = fin.toDateString() === new Date().toDateString();
    const dia = hoy ? "hoy a las" : `${diaCorto(fin)},`;
    return { agota: true, texto: `A este ritmo, se acaba ${dia} ${horaCorta(fin)}`, corto: `${hoy ? /*tr*/"hoy" : fin.toLocaleDateString("es-ES", { weekday: "short" })} ${horaCorta(fin)}` };
  }

  window.SBUSO = function ({ api, h, poner, hace, dentro, irAAjustes }) {
    const U = { claude: null, sus: null, abierto: false, reloj: null };
    const nodo = h("span", { class: "uso" });
    const boton = h("button", { class: "uso-btn", type: "button", "aria-haspopup": "dialog", "aria-expanded": "false", onclick: () => abrir(!U.abierto) });
    const panel = h("div", { class: "uso-pop", role: "dialog", "aria-label": "Uso de las suscripciones", tabindex: "-1", hidden: true });
    nodo.append(boton, panel);

    const logo = (id) => h("i", { class: "uso-logo", "data-logo": id, "aria-hidden": "true" });
    const porUso = (a, b) => b.u - a.u;

    // Las conectadas, la principal primero, cada una con sus ventanas de la más cargada a la menos. Sin
    // `/api/suscripciones` queda Claude solo, como siempre.
    function lista() {
      const todas = (U.sus && U.sus.suscripciones) || [{ id: "claude", nombre: "Claude", conectada: true, ventanas: [] }];
      const principal = (U.sus && U.sus.principal) || "claude", ocultas = (U.sus && U.sus.ocultas) || [];
      return todas.filter((s) => s.conectada).map((s) => {
        const ventanas = s.id === "claude" && U.claude
          ? Object.entries(U.claude.windows || {}).map(([k, w]) => ({ k, nombre: VENTANAS[k] || k.replace(/_/g, " "), u: +w.utilization || 0, resets: w.resetsAt }))
          : (s.ventanas || []).map((w) => ({ k: w.id, nombre: w.nombre, u: +w.utilization || 0, resets: w.resetsAt }));
        return { ...s, ventanas: ventanas.sort(porUso), principal: s.id === principal, oculta: ocultas.includes(s.id) };
      }).sort((a, b) => b.principal - a.principal);
    }

    const resumen = (s) => {
      const top = s.ventanas[0];
      return `Uso de ${s.nombre}: ${top ? `${pct(top.u)} de ${top.nombre.toLowerCase()}` : "sin dato todavía"}`;
    };

    function pintarBoton(subs, aviso) {
      const vistas = subs.filter((s) => !s.oculta), varias = vistas.length > 1, agota = !!(aviso && aviso.agota);
      const top = vistas.length ? vistas[0].ventanas[0] : null;
      nodo.classList.toggle("agota", agota);
      nodo.classList.toggle("varias", varias);
      nodo.classList.toggle("sin-dato", !vistas.some((s) => s.ventanas.length));
      const et = !varias && top ? ETIQUETAS[top.k] : null;
      boton.dataset.etiqueta = varias ? "" : et ? et[0] : "Uso";
      boton.dataset.corta = varias ? "" : et ? et[1] : "Uso";
      poner(boton, ...vistas.map((s, i) => h("span", { class: `uso-s${s.principal ? " principal" : ""}`, "data-id": s.id },
        h("span", { class: "uso-aro" }, anillo(s.ventanas[0] ? s.ventanas[0].u : null, varias && s.principal ? 26 : 22), logo(s.id)),
        i === 0 && top ? h("span", { class: "uso-n" }, pct(top.u)) : null,
        s.id === "claude" && agota ? h("span", { class: "uso-ag", "aria-hidden": "true" }, "!") : null,
        s.id === "claude" && agota ? h("span", { class: "uso-aviso" }, /*tr*/`se acaba ${aviso.corto}`) : null)));
      const titulo = vistas.map(resumen).join(". ") + (aviso ? `. ${aviso.texto}` : "");
      boton.title = titulo; boton.setAttribute("aria-label", titulo);
      boton.setAttribute("aria-expanded", String(U.abierto));
    }

    function seccion(s, varias, aviso) {
      const acciones = !varias ? [] : s.principal ? [h("span", { class: "tag" }, "Principal")] : [
        h("button", { class: "tlink", type: "button", "data-foco": `principal-${s.id}`, "aria-label": `Hacer principal ${s.nombre}`, onclick: () => cambiar({ principal: s.id }) }, "Hacer principal"),
        h("button", { class: "tlink", type: "button", "data-foco": `ocultar-${s.id}`, "aria-label": `${s.oculta ? "Mostrar" : "Ocultar"} el anillo de ${s.nombre}`,
          onclick: () => cambiar({ ocultas: s.oculta ? U.sus.ocultas.filter((x) => x !== s.id) : [...U.sus.ocultas, s.id] }) }, s.oculta ? "Mostrar" : "Ocultar"),
      ];
      const sinDato = s.id === "claude" ? "Sin dato todavía: llega con la próxima ejecución de Claude." : "Sin dato.";
      return h("section", { class: "uso-sus", "data-id": s.id, "aria-label": s.nombre },
        h("div", { class: "uso-cab" }, logo(s.id), h("h3", {}, s.nombre), h("span", { class: "uso-acc" }, ...acciones)),
        s.ventanas.length ? s.ventanas.map((w) => h("div", { class: "uso-fila" },
          anillo(w.u, 20),
          h("div", {}, h("div", { class: "uso-nom" }, w.nombre, h("b", {}, pct(w.u))), h("div", { class: "uso-sub" }, cuando(w.resets)))))
          : h("p", { class: "uso-sub" }, sinDato),
        s.error && s.error !== "sin dato" ? h("p", { class: "uso-sub" }, `No se pudo actualizar: ${s.error}`) : null,
        s.id === "claude" && aviso ? h("div", { class: `uso-ritmo${aviso.agota ? " agota" : ""}`, role: "status" }, aviso.texto) : null);
    }

    function pintar() {
      const subs = lista(), aviso = avisoAgota(U.claude);
      pintarBoton(subs, aviso);
      panel.hidden = !U.abierto;
      if (!U.abierto) return;
      const varias = subs.length > 1, c = U.claude;
      const actualizando = (c && c.sondeando) || (U.sus && U.sus.actualizando);
      const pie = actualizando ? "Actualizando…" : c && c.at ? `Claude, actualizado ${hace(c.at)}` : "";
      // Repintar no puede quitar el foco a quien navega con teclado.
      const foco = panel.contains(document.activeElement) ? document.activeElement.getAttribute("data-foco") : null;
      poner(panel,
        h("div", { class: "uso-h" }, varias ? "Uso de las suscripciones" : "Uso de la suscripción"),
        ...subs.map((s) => seccion(s, varias, aviso)),
        U.error ? h("p", { class: "uso-sub", role: "alert" }, U.error) : null,
        varias ? h("p", { class: "uso-nota" }, "La principal es la que se ve primero y en el gráfico. Qué motor hace cada tarea se elige en ",
          h("button", { class: "tlink", type: "button", "data-foco": "modelos", onclick: () => { abrir(false); irAAjustes(); } }, "Ajustes → Modelos"), ".") : null,
        pie ? h("div", { class: "uso-pie" }, pie) : null,
        subs.some((s) => s.id === "claude") && !(c && c.conClave) ? h("p", { class: "uso-nota" }, c && c.lecturaApagada ? LECTURA_APAGADA : COMO_SE_LEE) : null);
      if (foco) (panel.querySelector(`[data-foco="${foco}"]`) || panel).focus();
      // El botón no siempre está pegado al borde derecho: en un móvil el panel no puede salirse por la izquierda.
      panel.style.right = "0px";
      const izq = panel.getBoundingClientRect().left;
      if (izq < 8) panel.style.right = `${izq - 8}px`;
    }

    async function cargar() {
      clearTimeout(U.reloj);
      // Con la pestaña oculta no se pregunta: cada sondeo gasta (poca) cuota. Al volver, se recarga.
      if (!dentro() || document.hidden) return;
      // Sin respuesta, se queda el dato anterior.
      await Promise.all([
        api("/api/uso").then((d) => { U.claude = d; }, () => null),
        api("/api/suscripciones").then((d) => { if (d && d.suscripciones) U.sus = d; }, () => null),
      ]);
      pintar();
      // Con una lectura en marcha, se vuelve a mirar pronto; si no, cada 5 minutos.
      const espera = U.sus && U.sus.actualizando ? 3000 : U.claude && U.claude.sondeando ? 20000 : 300000;
      U.reloj = setTimeout(cargar, espera);
    }

    async function cambiar(cambios) {
      try {
        U.sus = await api("/api/suscripciones", { metodo: "PUT", cuerpo: { if_version: U.sus.version, ...cambios } });
        U.error = "";
        document.dispatchEvent(new CustomEvent("bandeja:suscripciones")); // el gráfico de uso cambia con la principal
      } catch (_) {
        U.error = "No se pudo guardar. Prueba otra vez.";
        await cargar();
      }
      pintar();
      if (U.abierto && !panel.contains(document.activeElement)) panel.focus(); // el botón pulsado ya no está
    }

    function abrir(si) {
      U.abierto = si;
      if (!si) U.error = "";
      pintar();
      if (si) cargar();
    }
    // composedPath y no contains: el clic en el botón lo repinta y su target ya no está en el DOM.
    document.addEventListener("click", (ev) => { if (U.abierto && !ev.composedPath().includes(nodo)) abrir(false); });
    document.addEventListener("keydown", (ev) => { if (U.abierto && ev.key === "Escape") { abrir(false); boton.focus(); } });

    return { nodo, cargar };
  };
})();
