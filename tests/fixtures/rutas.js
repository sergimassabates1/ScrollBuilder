// Quitar una ruta de Playwright sin perder peticiones.
// Quitar la última apaga la interceptación, y una petición que la página esté saliendo a hacer en ese
// momento se queda sin contestar y sin llegar al servidor. Por eso se deja antes otra, que no casa con
// nada. Se pone solo al quitar: interceptar desde el principio hace ir más lento el guion.
// `donde` es la página o el contexto que puso la ruta.
const quitar = async (donde, ruta, manejador) => {
  await donde.route("**/nunca-se-pide", (r) => r.continue());
  await donde.unroute(ruta, manejador);
};

// Una ruta que solo atiende la primera petición. No usar `{ times: 1 }`: al gastarse, Playwright quita la ruta y, si era
// la última, apaga la interceptación; la petición que salga en ese instante se queda sin respuesta. Esta se queda puesta.
const unaVez = (donde, ruta, manejador) => {
  let hecho = false;
  return donde.route(ruta, (r) => { if (hecho) return r.fallback(); hecho = true; return manejador(r); });
};

// Todas las filas de «En directo» a la vista: sin dato de uso van tras «Elegir proyectos» y, con él, tras «Ver los N».
const abrirFilas = (p) => p.waitForFunction(() => {
  const hilo = document.querySelector('.hilo[aria-label="La suscripción por proyecto"], .hilo[aria-label="The subscription by project"]');
  const b = hilo && hilo.querySelector("[data-mas]");
  if (!b) return !!(hilo && hilo.querySelector("[data-sw]"));
  if (b.getAttribute("aria-expanded") !== "true") b.click();
  return true;
});

module.exports = { quitar, unaVez, abrirFilas };
