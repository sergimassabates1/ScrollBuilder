"use strict";
// «Llevar a un proyecto…»: de una conversación sin proyecto a una nueva en un proyecto, con un
// resumen escrito en el cuadro y sin enviar. app.js pone la entrada en el menú de opciones y la nota
// sobre el cuadro; lo demás está aquí (llevar.py en el servidor).
(function () {
  const { api, h, poner } = window.SBN;
  const dialogo = h("dialog", { class: "lv-dialogo", "aria-labelledby": "lv-t" });
  document.body.append(dialogo);
  let ocupado = false;

  // Lo que este dispositivo sabe del borrador: si ya se envió (o está en la cola sin conexión), la copia que
  // aún traiga el núcleo no vale; y lo editado se conserva al recargar.
  const clave = (que, sid) => `sb.lv.${que}.${sid}`;
  const leer = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
  const guardar = (k, v) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch (_) { /* sin almacenamiento */ } };
  const pendiente = (sid, data) => !!(data && data.borrador && !leer(clave("enviado", sid)));

  function elegir(sid, proyectos) {
    if (ocupado) { if (!dialogo.open) dialogo.showModal(); return; }
    const estado = h("p", { class: "lv-estado", role: "status" });
    const chips = h("div", { class: "lv-chips", role: "group", "aria-label": "Proyecto" });
    const cerrar = h("button", { class: "btn sm", type: "button", onclick: () => dialogo.close() }, "Cancelar");

    async function llevar(p) {
      ocupado = true;
      chips.hidden = true;
      cerrar.textContent = "Cerrar";
      estado.className = "lv-estado vivo";
      estado.textContent = "Resumiendo…, unos segundos.";
      const lento = setTimeout(() => { estado.textContent = "Resumiendo… Si hay otras conversaciones en marcha, espera su turno (como mucho, algo más de un minuto)."; }, 10000);
      try {
        const r = await api(`/api/sesiones/${encodeURIComponent(sid)}/llevar`, { metodo: "POST", cuerpo: { scope: p.id } });
        const sigue = dialogo.open; // si se cerró el diálogo, la nueva queda en la lista: no se salta a ella
        if (sigue) { dialogo.close(); window.SBN.abrirSesion(r.session.id); }
      } catch (e) {
        estado.className = "lv-estado error";
        estado.textContent = e.status === 0 ? "Sin conexión con el PC. Vuelve a probar." : (e.body && e.body.detalle) || "No se pudo. Vuelve a probar.";
        chips.hidden = false;
      } finally { clearTimeout(lento); ocupado = false; }
    }

    poner(chips, ...proyectos.map((p) => h("button", { class: "chip", type: "button", onclick: () => llevar(p) }, p.name)));
    poner(dialogo,
      h("h3", { id: "lv-t" }, "Llevar a un proyecto"),
      h("p", {}, proyectos.length
        ? "Se abre una conversación nueva con un resumen escrito en el cuadro, sin enviar. Esta se queda como está."
        : "Aún no tienes ningún proyecto configurado."),
      chips, estado, h("div", { class: "lv-acts" }, cerrar));
    dialogo.showModal();
  }

  window.SBLLEVAR = {
    // Lo que va en el cuadro al abrir la conversación, o null si no hay borrador pendiente.
    texto(sid, data) {
      if (!pendiente(sid, data)) return null;
      const editado = leer(clave("texto", sid));
      return editado === null ? data.borrador : editado;
    },
    escrito(sid, data, valor) { if (pendiente(sid, data)) guardar(clave("texto", sid), valor); },
    // Al enviar: el borrador deja de estarlo ya. Devuelve cómo deshacerlo si el PC lo rechaza, o null si no lo había.
    enviando(sid, data) {
      if (!pendiente(sid, data)) return null;
      const borrador = data.borrador, editado = leer(clave("texto", sid));
      guardar(clave("enviado", sid), "1");
      guardar(clave("texto", sid), null);
      delete data.borrador;
      return () => { guardar(clave("enviado", sid), null); guardar(clave("texto", sid), editado); data.borrador = borrador; };
    },
    // La fila del menú de opciones de una conversación sin proyecto. `proyectos` se lee al pulsar.
    entrada(sid, proyectos) {
      return h("button", { class: "lv-entrada", type: "button", onclick: (ev) => {
        const menu = ev.currentTarget.closest("details");
        if (menu) menu.open = false;
        elegir(sid, proyectos());
      } }, "Llevar a un proyecto…");
    },
    // Sobre el cuadro: el enlace a la conversación nueva o, en la nueva, que el borrador no se ha enviado.
    nota(sid, data, nombre) {
      if (data.llevadaA) {
        return h("p", { class: "lv-nota" }, `Llevada a ${nombre(data.llevadaA.scope)}. `,
          h("button", { class: "tlink", type: "button", onclick: () => window.SBN.abrirSesion(data.llevadaA.sesion) }, "Abrir"));
      }
      if (pendiente(sid, data) && data.vieneDe) {
        return h("p", { class: "lv-nota lv-borrador" }, data.vieneDe.literal
          ? `No se pudo resumir: he copiado los últimos mensajes. En ${nombre(data.scope)}, sin enviar: revísalo.`
          : `Resumen en ${nombre(data.scope)}, sin enviar: revísalo antes de mandarlo.`);
      }
      return null;
    },
  };
})();
