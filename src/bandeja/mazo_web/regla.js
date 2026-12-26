// «Esto no me lo preguntes»: desde el «⋯» de una pregunta del Feed, una hoja que guarda un aprendizaje del
// proyecto (se ve y se borra en Ajustes) y de paso contesta «Que decida el equipo». Nada se escribe hasta
// que pasa la ventana de «Deshacer». Lo carga `cartas.js`.
"use strict";

(() => {
  const APRENDIZAJES_MAX = 200;
  const TEXTO_MAX = 300;

  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const recorta = (t, n) => (t.length > n ? `${t.slice(0, n - 1)}…` : t);
    // La excepción va siempre, delante de lo que la persona añada: es lo que no se recorta.
    const texto = (pregunta, linea) => {
      const base = `No me preguntes cosas como “${recorta(pregunta, 90)}”: decide tú, salvo dinero, legal, lo que no se pueda deshacer, publicar o enviar fuera y datos de otras personas.`;
      return recorta(linea ? `${base} ${linea}` : base, TEXTO_MAX);
    };

    api.gancho("noPreguntar", (ctx, J, c) => {
      if (J.hoja || J.ocupada) return;
      const { h } = ctx;
      // en un grupo actúa sobre la pregunta que se ve
      const st = ctx.estadoDe(J, c);
      const k = c.grupo ? st.paso : 0;
      const paso = (c.pasos || [])[k] || {};
      if (c.grupo && !api.P.admiteRegla(c, k)) { ctx.avisoBreve(J, "Esta la decides tú: no se puede dejar de preguntar."); return; }
      const pregunta = String((c.grupo ? paso.pregunta : c.titulo) || paso.pregunta || "");
      const vista = J.vista; // la carta desde la que se abrió
      const ta = h("textarea", { class: "cj-ta", rows: "2", maxlength: "200", placeholder: "Qué prefieres la próxima vez (opcional)", "aria-label": "Qué prefieres la próxima vez (opcional)" });
      const voz = ctx.E.c.dictado ? ctx.E.c.dictado(ta, c.sesion) : null;
      const aviso = h("p", { class: "cj-ta-aviso", role: "status" });
      // al volver, el foco al «⋯» del que salió
      const atras = h("button", { class: "cj-r sec", type: "button" }, "Atrás");
      atras.addEventListener("click", () => {
        const menu = vista.el.querySelector(".cj-menu-post .cj-menu-b");
        ctx.cerrarHoja(J);
        if (menu) menu.focus();
      });
      const si = h("button", { class: "cj-r pri", type: "button", "data-resp": "no-preguntar" }, "No preguntarme más");
      si.addEventListener("click", async () => {
        si.disabled = true;
        let lleno;
        try {
          if (voz && voz.activo()) await voz.acabar();
          lleno = (await ctx.api("/api/aprendizajes")).items.length >= APRENDIZAJES_MAX;
        } catch (e) {
          aviso.textContent = e.status === 0 ? "Sin conexión con el PC: no se guardó." : "No se pudo guardar.";
          si.disabled = false;
          return;
        }
        if (lleno) { aviso.textContent = "Hay demasiados aprendizajes: borra alguno en Ajustes."; si.disabled = false; return; }
        // de qué pregunta guardada sale: el PC vuelve a mirar si la puede callar
        const it = c.grupo ? c.grupo.items[paso.de].dato : c.dato;
        const de = c.fuente === "tarea" ? { tarea: it.id } : { sesion: it.session, run: it.run, tool: it.id, k: c.grupo ? paso.en : 0 };
        const cuerpo = { texto: texto(pregunta, ta.value.trim()), proyecto: c.scope === "*" ? null : c.scope, de };
        const apuntar = (s) => ctx.apiSeguro("/api/aprendizajes", { cuerpo, etiqueta: "Regla", texto: cuerpo.texto, seguir: s });
        ctx.cerrarHoja(J);
        J.vista = vista;
        if (c.grupo) {
          // la marca como «Que decida el equipo»; la regla se guarda al enviar el grupo
          st.deleg[k] = true;
          st.elegidas[k].clear();
          st.otra[k] = "";
          (st.reglas = st.reglas || [])[k] = apuntar;
          if (vista.repintarResp) vista.repintarResp();
          ctx.avisoBreve(J, "No lo preguntaré más: se guarda al enviar.");
          return;
        }
        // una sola respuesta: la regla y «Que decida el equipo», juntas, al pasar la ventana de «Deshacer»
        const decide = api.accionDe(J, c, { id: "noimporta" });
        if (!decide) return;
        // al irse la página (`s`) las dos salen a la vez: la que esperase a la otra ya no saldría
        ctx.decidir(J, c, "No lo preguntaré más", (s) => (s ? Promise.all([apuntar(s), decide.commit(s)]) : apuntar(s).then(() => decide.commit(s))), "respuesta");
      });
      const hoja = h("div", { class: "cj-hoja", role: "group", "aria-label": "No preguntarme esto", "data-vuelve": "menu" },
        h("p", { class: "cj-hoja-t" }, "No preguntarme esto"),
        h("p", { class: "cj-hoja-nota" }, `Claude decidirá solo cosas como «${recorta(pregunta, 120)}», salvo lo de dinero, legal o sin vuelta atrás.`),
        ta, voz ? voz.caja : null, aviso, h("div", { class: "cj-hoja-acts" }, atras, si));
      vista.el.append(hoja);
      J.hoja = hoja; J.hojaDe = voz ? { voz } : null;
      si.focus();
    });
  });
})();
