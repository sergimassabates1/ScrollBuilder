// El Worker de siempre con un R2 que tarda en borrar, y en escribir si la petición lo pide (`x-lento`): abre la ventana de las carreras. Solo para pruebas.
import worker from "../src/index.js";

export default {
  fetch(request, env, ctx) {
    const lento = async (claves) => { await new Promise((r) => setTimeout(r, 400)); return env.WEBS.delete(claves); };
    const put = async (...a) => { if (request.headers.has("x-lento")) await new Promise((r) => setTimeout(r, 600)); return env.WEBS.put(...a); };
    const WEBS = { get: (...a) => env.WEBS.get(...a), put, delete: lento };
    return worker.fetch(request, { ...env, WEBS }, ctx);
  },
};
