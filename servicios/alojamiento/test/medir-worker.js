// El Worker de siempre, contando lo que cada petición cuesta en D1 y R2 (cabecera `x-medida`). Solo para medir.
import worker from "../src/index.js";

export default {
  async fetch(request, env, ctx) {
    const m = { d1: 0, filasLeidas: 0, filasEscritas: 0, r2A: 0, r2B: 0 };
    const contar = (r) => { m.d1++; m.filasLeidas += r.meta.rows_read; m.filasEscritas += r.meta.rows_written; return r; };
    const envolver = (s) => ({ s, bind: (...a) => envolver(s.bind(...a)), all: async () => contar(await s.all()), run: async () => contar(await s.run()),
      first: async () => contar(await s.all()).results[0] ?? null });
    const DB = { prepare: (sql) => envolver(env.DB.prepare(sql)), batch: async (l) => (await env.DB.batch(l.map((x) => x.s))).map(contar) };
    const WEBS = { get: (...a) => (m.r2B++, env.WEBS.get(...a)), put: (...a) => (m.r2A++, env.WEBS.put(...a)), delete: (...a) => env.WEBS.delete(...a) };
    const r = await worker.fetch(request, { ...env, DB, WEBS }, ctx);
    const res = new Response(r.body, r);
    res.headers.set("x-medida", JSON.stringify(m));
    return res;
  },
};
