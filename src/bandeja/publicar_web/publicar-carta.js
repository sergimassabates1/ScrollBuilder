// «¿Publico tu web?» en el Feed: una web preparada que espera el sí. No se decide aquí: se mira y se aprueba en la
// vista «Publicar». Sus datos son `publicar_pendientes` de `/api/bandeja`.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const apartar = (ctx, c) => ({
      texto: "Ahora no",
      commit: (s) => ctx.apiSeguro("/api/mazo/descartar", { cuerpo: { key: c.key }, etiqueta: "Respuesta", seguir: s }),
      inverso: () => ctx.api("/api/mazo/restaurar", { metodo: "POST", cuerpo: { key: c.key } }),
    });
    api.tipo({
      id: "publicar", nombre: "Publicar", sello: "#2a78d6", detalle: "Una web lista que espera tu sí para salir", respuestas: ["Revisar y publicar", "Ahora no"],
      fuentes: [{ clave: "publicar_pendientes", fuente: "publicar" }],
      carta: (it) => ({ titulo: it.titulo, texto: it.url ? `Está preparada para salir en ${String(it.url).replace(/^https?:\/\//, "")}. La miras una vez y después es un toque.` : "Está preparada. Solo la verás tú, con tu sesión, en tu Scroll Builder.", detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null }),
      respuestasDe: () => [{ id: "revisar", label: "Revisar y publicar", primaria: true }, { id: "no", label: "Ahora no" }],
      ui: {
        sinComentar: true,
        dom: (ctx, J, c, st, v, rs) => rs.map((r) => {
          const b = ctx.h("button", { class: `cj-r${r.primaria ? " pri" : ""}`, type: "button", "data-resp": r.id }, r.label);
          b.addEventListener("click", () => {
            // Mirarla no la quita: la carta se va cuando la persona aprueba.
            if (r.id === "revisar") { window.SBPUBLICAR = c.dato.id; BandejaExt.irA("publicar"); return; }
            ctx.responder(J, c, r, b);
          });
          return b;
        }),
        accion: (ctx, J, c) => apartar(ctx, c),
        descartar: (ctx, J, c) => apartar(ctx, c),
      },
    });
  });
})();
