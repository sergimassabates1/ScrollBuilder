"use strict";
// Valorar de un toque: me gusta o no me gusta. El comentario es opcional: en la web se ofrece tras «no me gusta»; en el
// Feed, al tocar el bocadillo, y va con cualquiera de los dos. Tocar el pulgar ya marcado quita la valoración. Da el valorador de la web (visuales con `pedir_nota`) y la valoración de lo que
// se da por visto en el Feed. Servidor: `src/bandeja/valoraciones.py`. Si las rutas son de otra extensión, no registra nada.
(function () {
  const { h, api } = BandejaExt;
  const NS = "http://www.w3.org/2000/svg";
  const PULGAR = /*id*/"M7 11v9H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h3zm0 0 4-8a2 2 0 0 1 3 2l-1 4h5.5a2 2 0 0 1 2 2.4l-1.4 7a2 2 0 0 1-2 1.6H7";
  const aqui = (document.currentScript && document.currentScript.src) || "";

  const mapa = new Map(); // «tipo:id» → { voto, comentario }
  const clave = (q) => `${q.tipo}:${q.id}`;
  const suscritos = new Set();
  const avisar = () => { for (const f of [...suscritos]) f(); };
  function apuntar(que, voto, comentario) {
    if (voto) mapa.set(clave(que), { voto, comentario: comentario || "" });
    else mapa.delete(clave(que));
    avisar();
  }

  // En serie por cosa valorada: se guardan en el dispositivo al momento y llegan al PC en orden.
  const enviar = (cuerpo, seguir) => BandejaExt.apiSeguro("/api/valoraciones", { cuerpo, etiqueta: "Valoración", texto: cuerpo.comentario, seguir, serie: `valorar:${clave(cuerpo.que)}` });
  const titulo = (t) => Array.from(String(t || "")).slice(0, 80).join("");

  function pulgar(abajo) {
    const svg = document.createElementNS(NS, "svg");
    for (const [k, v] of Object.entries({ class: "val-ico", viewBox: "0 0 24 24", width: "20", height: "20", "aria-hidden": "true", focusable: "false" })) svg.setAttribute(k, v);
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", PULGAR);
    if (abajo) p.setAttribute("transform", "rotate(180 12 12)");
    svg.append(p);
    return svg;
  }
  const boton = (voto, clase) => {
    const nombre = voto === "like" ? "Me gusta" : "No me gusta";
    return h("button", { class: clase, type: "button", "data-voto": voto, "aria-pressed": "false", "aria-label": nombre, title: nombre }, pulgar(voto === /*id*/"dislike"));
  };
  const campoComentario = () => h("textarea", { class: "val-campo", rows: "2", placeholder: "Qué cambiarías (opcional)", "aria-label": "Qué cambiarías (opcional)" });

  // --- el valorador de la web: `{sello, lineas, tira, destruir}` de un visual, o null si no se pide valorarlo ---
  const tiras = new Set(); // las de quien está escribiendo: la web no repinta encima
  const escribiendo = () => [...tiras].some((t) => t.tira.isConnected && !t.tira.hidden && (t.campo.value.trim() !== "" || document.activeElement === t.campo));

  function valorador(cfg) {
    const que = cfg.que && { tipo: cfg.que.tipo, id: cfg.que.id };
    if (!que || que.tipo !== "visual" || (!cfg.pide && !mapa.has(clave(que)))) return null;
    const si = boton("like", "val-voto"), no = boton(/*id*/"dislike", "val-voto");
    const sello = h("div", { class: "val-sello", role: "group", "aria-label": "Valorar" }, si, no);
    const pide = h("span", { class: "val-pide" });
    if (cfg.pide) pide.textContent = `Pide tu valoración: ${cfg.pide}`;
    const dicho = h("button", { class: "val-dicho", type: "button" });
    const fallo = h("span", { class: "val-fallo", role: "status" }, "No se guardó. Prueba otra vez.");
    fallo.hidden = true;
    const lineas = h("div", { class: "val-lineas" }, pide, dicho, fallo);
    const campo = campoComentario();
    const dictado = window.SBN && window.SBN.dictado ? window.SBN.dictado(campo) : null;
    const mandar = h("button", { class: "btn sm pri", type: "button" }, "Enviar");
    const tira = h("div", { class: "val-tira" }, dictado ? dictado.caja : campo, mandar);
    tira.hidden = true;
    const propia = { tira, campo };
    tiras.add(propia);
    let ultimo = 0, montado = false;

    function pintar() {
      if (sello.isConnected) montado = true;
      else if (montado) { suscritos.delete(pintar); tiras.delete(propia); return; }
      const v = mapa.get(clave(que)) || {};
      si.setAttribute("aria-pressed", String(v.voto === "like"));
      no.setAttribute("aria-pressed", String(v.voto === /*id*/"dislike"));
      if (v.voto !== /*id*/"dislike") tira.hidden = true;
      pide.hidden = !cfg.pide || !!v.voto;
      dicho.textContent = v.comentario || "";
      dicho.hidden = !v.comentario || !tira.hidden;
    }
    // Se da por bueno al tocar; si el servidor lo rechaza, vuelve a como estaba y lo dice.
    function guardar(voto, comentario) {
      const antes = mapa.get(clave(que));
      fallo.hidden = true;
      apuntar(que, voto, comentario);
      const cuerpo = { que, voto, comentario, titulo: titulo(cfg.titulo), clase: cfg.clase || /*id*/"otro" };
      // La conversación solo dice de qué proyecto es si se valora desde ella.
      const sesion = window.SBT && window.SBT.vista() === "chat" && window.SBN.sesionAbierta && window.SBN.sesionAbierta();
      if (sesion) cuerpo.sesion = sesion;
      const turno = ++ultimo;
      enviar(cuerpo).catch(() => {
        if (turno !== ultimo) return; // ya hay algo más nuevo en camino
        apuntar(que, antes && antes.voto, antes && antes.comentario);
        fallo.hidden = false;
      });
    }
    function elegir(voto) {
      const v = mapa.get(clave(que)) || {};
      const nuevo = v.voto === voto ? null : voto;
      tira.hidden = nuevo !== /*id*/"dislike";
      campo.value = "";
      guardar(nuevo, "");
    }
    si.addEventListener("click", () => elegir("like"));
    no.addEventListener("click", () => elegir(/*id*/"dislike"));
    dicho.addEventListener("click", () => { campo.value = dicho.textContent; tira.hidden = false; pintar(); });
    mandar.addEventListener("click", () => { tira.hidden = true; guardar(/*id*/"dislike", campo.value.trim()); });
    suscritos.add(pintar);
    pintar();
    return { sello, lineas, tira, destruir: () => { suscritos.delete(pintar); tiras.delete(propia); } };
  }

  // --- lo que se da por visto en el Feed: el pulgar va en la carta y se guarda al cerrarla (con su «Deshacer») ---
  const queDe = (c) => (c.fuente === "visual" ? { tipo: "visual", id: c.dato.id } : { tipo: "carta", id: c.key });
  const feed = {
    opcional: true, // «Visto» sin valorar también cierra la carta
    escrito: (st) => !!String((st.nota ? st.comentario : st.ajuste) || "").trim(), // lo que se perdería al apartar la carta
    falta: (st) => (st.nota ? "" : "Pon 👍 o 👎 para guardar tu comentario, o bórralo."),
    // `st.nota`: 5 me gusta, 1 no me gusta, 0 sin valorar. Con `alGustar`, 👍 además cierra la carta.
    pulgares(ctx, J, c, st, v, alGustar) {
      if (st.nota === undefined || st.nota === null) {
        const previa = mapa.get(clave(queDe(c)));
        st.nota = previa ? (previa.voto === "like" ? 5 : 1) : 0;
        st.habia = !!previa;
        st.comentario = String(st.ajuste || "").trim() || (previa ? previa.comentario : ""); // lo escrito antes de que llegaran las valoraciones, delante
      }
      const si = boton("like", "cj-r val-feed"), no = boton(/*id*/"dislike", "cj-r val-feed");
      si.setAttribute("aria-pressed", String(st.nota === 5));
      no.setAttribute("aria-pressed", String(st.nota === 1));
      const poner = (nota, voto) => { // repinta los botones: el foco del teclado sigue en el pulgar
        const foco = document.activeElement === (voto === "like" ? si : no);
        st.nota = st.nota === nota ? 0 : nota;
        v.repintarResp();
        const b = foco && v.el && v.el.querySelector(`.val-feed[data-voto="${voto}"]`);
        if (b) b.focus({ preventScroll: true });
      };
      si.addEventListener("click", () => {
        if (!alGustar || st.nota === 5) { poner(5, "like"); return; }
        if (ctx.faltaDictado(J, c)) return;
        st.nota = 5;
        alGustar(si);
      });
      no.addEventListener("click", () => poner(1, /*id*/"dislike"));
      return h("div", { class: "val-fila", role: "group", "aria-label": "Valorar" }, si, no);
    },
    dom(ctx, J, c, st, v, rs) {
      const visto = rs.find((r) => r.id === "visto");
      const out = [feed.pulgares(ctx, J, c, st, v, (b) => ctx.responder(J, c, visto, b))]; // un toque: me gusta y queda visto
      for (const r of rs) {
        // Con algo escrito, «Visto» es el que envía el comentario: lo dice.
        const envia = r.id === "visto" && !!(st.nota ? st.comentario : st.ajuste);
        const b = h("button", { class: `cj-r${r.primaria ? " pri" : ""}`, type: "button", "data-resp": r.id }, envia ? "Enviar y cerrar" : r.label);
        if (envia) b.dataset.envia = "1";
        b.addEventListener("click", () => ctx.responder(J, c, r, b));
        out.push(b);
      }
      return out;
    },
    comentario(st, texto) { st.comentario = texto; }, // lo que se escribe al tocar el bocadillo
    guardar(ctx, c, st, seguir) {
      if (!st.nota && !st.habia) return Promise.resolve();
      const que = queDe(c);
      const voto = st.nota === 5 ? "like" : st.nota === 1 ? /*id*/"dislike" : null;
      const comentario = voto ? String(st.comentario || "").trim() : "";
      return enviar({ que, voto, comentario, titulo: titulo(c.titulo), clase: c.fuente === "visual" ? "imagen" : c.tipo === "demostracion" ? "aviso" : c.tipo, proyecto: c.scope }, seguir)
        .then(() => { st.habia = !!voto; apuntar(que, voto, comentario); }); // si la carta vuelve («Deshacer»), quitarlo también se guarda
    },
  };

  function registrar(r) {
    if (!r || r.origen !== "bandeja") return; // otra extensión recoge las valoraciones
    for (const d of r.valoraciones || []) mapa.set(clave(d.que), { voto: d.voto, comentario: d.comentario || "" });
    document.head.append(h("link", { rel: "stylesheet", href: aqui ? aqui.replace(/valorar\.js/, "valorar.css") : "/ext/mazo/valorar.css" }));
    BandejaExt.valorador(valorador, escribiendo);
    (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((ext) => ext.valoracion(feed));
  }
  window.SBVAL = { listo: api("/api/valoraciones").then(registrar).catch(() => null) };
})();
