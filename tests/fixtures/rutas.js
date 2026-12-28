// Quitar una ruta de Playwright sin perder peticiones.
// Quitar la última apaga la interceptación, y una petición que la página esté saliendo a hacer en ese
// momento se queda sin contestar y sin llegar al servidor. Por eso se deja antes otra, que no casa con
// nada. Se pone solo al quitar: interceptar desde el principio hace ir más lento el guion.
// `donde` es la página o el contexto que puso la ruta.
const quitar = async (donde, ruta, manejador) => {
  await donde.route("**/nunca-se-pide", (r) => r.continue());
  await donde.unroute(ruta, manejador);
};

module.exports = { quitar };
