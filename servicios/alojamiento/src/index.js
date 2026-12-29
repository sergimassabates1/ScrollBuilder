// Alojamiento de las webs publicadas desde Scroll Builder. Un solo Worker, por el nombre del equipo:
//   <nombre>.DOMINIO  la web publicada (`visitas.js`), solo ficheros: aquí no corre código de nadie
//   api.DOMINIO       la API de la app (`api.js`), /denunciar y /admin (`abuso.js`)
import { admin, denunciar } from "./abuso.js";
import { api, json } from "./api.js";
import { limpiar } from "./limpieza.js";
import { pagina } from "./paginas.js";
import { enlaces, legal } from "./textos.js";
import { visitar } from "./visitas.js";
import { Fallo } from "./util.js";

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url), sufijo = `.${env.DOMINIO}`;
    if (!env.DOMINIO || !url.hostname.endsWith(sufijo)) return new Response(null, { status: 404 });
    const nombre = url.hostname.slice(0, -sufijo.length);
    const direccion = (n) => `${url.protocol}//${n}${sufijo}${url.port ? `:${url.port}` : ""}`;
    try {
      if (nombre !== "api") return await visitar(request, env, ctx, url, nombre, direccion("api"));
      if (url.pathname.startsWith("/v1/")) return await api(request, env, url, direccion);
      if (url.pathname === "/denunciar") return await denunciar(request, env, ctx, url);
      if (url.pathname === "/admin") return await admin(request, env, ctx);
      if (url.pathname === "/") return pagina("Webs publicadas con Scroll Builder", enlaces);
      const texto = legal(env, url.pathname);
      if (texto) return texto;
      throw new Fallo(404, "no_existe");
    } catch (e) {
      if (e instanceof Fallo) return json({ error: e.codigo, ...e.mas }, e.status);
      console.error(e?.name, e?.message);
      return json({ error: "interno" }, 500);
    }
  },

  async scheduled(_evento, env, ctx) {
    ctx.waitUntil(limpiar(env));
  },
};
