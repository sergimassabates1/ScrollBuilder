// La web preparada que espera el sí, en el Feed. No se decide aquí: se mira y se aprueba en la vista «Publicar».
// Sus datos son `publicar_pendientes` de `/api/bandeja`. Una privada (sin `url`) no sale a ningún sitio: es otro tipo de
// carta, con sus palabras.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const apartar = (ctx, c) => ({
      texto: "Ahora no",
      commit: (s) => ctx.apiSeguro("/api/mazo/descartar", { cuerpo: { key: c.key }, etiqueta: "Respuesta", seguir: s }),
      inverso: () => ctx.api("/api/mazo/restaurar", { metodo: "POST", cuerpo: { key: c.key } }),
    });
    const tipo = ({ id, nombre, detalle, boton, fuente, suya, texto }) => api.tipo({
      id, nombre, sello: "#2a78d6", detalle, respuestas: [boton, "Ahora no"],
      fuentes: [{ clave: "publicar_pendientes", fuente, elementos: (b) => ((b && b.publicar_pendientes) || []).filter(suya) }],
      carta: (it) => ({ titulo: it.titulo, texto: texto(it), detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null }),
      respuestasDe: () => [{ id: "revisar", label: boton, primaria: true }, { id: "no", label: "Ahora no" }],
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
    tipo({
      id: "publicar", nombre: "Publicar", detalle: "Una web lista que espera tu sí para salir", boton: "Revisar y publicar", fuente: "publicar",
      suya: (it) => !!it.url,
      texto: (it) => `Está preparada para salir en ${String(it.url).replace(/^https?:\/\//, "")}. La miras una vez y después es un toque.`,
    });
    tipo({
      id: "webprivada", nombre: "Tu web", detalle: "Una web privada lista, que solo verás tú", boton: "Verla y crear el enlace", fuente: "webprivada",
      suya: (it) => !it.url,
      texto: () => "Está preparada. Solo la verás tú, con tu sesión, en tu Scroll Builder.",
    });
  });
})();
