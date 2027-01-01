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

// Como un dedo: se llega hasta lo que se va a tocar y se espera a que quede bajo él. El Feed solo pinta lo cercano a la
// pantalla; en WebKit, al saltar de golpe encoge lo de alrededor y el toque caía en otra cosa (SB-930).
const asentar = async (objetivo) => {
  for (let vez = 0; vez < 10; vez++) {
    const puesto = await objetivo.evaluate((n) => {
      const r = n.getBoundingClientRect(), x = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      if (x && (n.contains(x) || x.closest(".cj-portada")?.contains(n))) return true;
      (n.closest(".cj-post") || n).scrollIntoView({ block: "center" });
      return false;
    });
    await objetivo.page().waitForTimeout(300);
    if (puesto) return;
  }
};

module.exports = { quitar, unaVez, abrirFilas, asentar };
