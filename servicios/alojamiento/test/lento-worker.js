// El Worker de siempre con un R2 que tarda en borrar: abre la ventana de las carreras. Solo para pruebas.
import worker from "../src/index.js";

export default {
  fetch(request, env, ctx) {
    const lento = async (claves) => { await new Promise((r) => setTimeout(r, 400)); return env.WEBS.delete(claves); };
    const WEBS = { get: (...a) => env.WEBS.get(...a), put: (...a) => env.WEBS.put(...a), delete: lento };
    return worker.fetch(request, { ...env, WEBS }, ctx);
  },
};
