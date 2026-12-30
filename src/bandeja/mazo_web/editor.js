"use strict";
// «Mal planteada» del Feed (editor.py): la carta que no se entiende se redacta otra vez.
(function () {
  const { api } = window.SBN;

  async function malPlanteada(ctx, J, c) {
    try {
      await api("/api/editor/mal", { metodo: "POST", cuerpo: { key: c.key } });
      ctx.avisoBreve(J, "La estoy redactando otra vez.");
      await ctx.E.c.recargar();
    } catch (e) { ctx.avisoBreve(J, e.message || "No se pudo guardar."); }
  }

  window.SBCARTAS_EXT = window.SBCARTAS_EXT || [];
  window.SBCARTAS_EXT.push((cartas) => cartas.gancho("malPlanteada", malPlanteada));
})();
