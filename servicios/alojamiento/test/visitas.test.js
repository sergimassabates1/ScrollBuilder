import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { entorno } from "./entorno.js";

describe("visitas", () => {
  let e;
  const video = "0123456789";
  before(async () => {
    e = await entorno();
    await e.publicar(await e.instalacion(), "mi-web", {
      "index.html": "portada", "carta.html": "carta", "blog/index.html": "blog", "404.html": "no está", "v.mp4": video, "con espacio.txt": "e",
    });
  });
  after(() => e.cerrar());

  test("carpetas, direcciones sin .html y la página 404 propia", async () => {
    assert.equal((await e.web("mi-web", "/carta")).texto, "carta");
    assert.equal((await e.web("mi-web", "/blog/")).texto, "blog");
    const r = await e.web("mi-web", "/blog?x=1");
    assert.equal(r.status, 301);
    assert.equal(r.headers.get("location"), "/blog/?x=1");
    assert.equal((await e.web("mi-web", "/con%20espacio.txt")).texto, "e");
    const no = await e.web("mi-web", "/nada");
    assert.deepEqual([no.status, no.texto], [404, "no está"]);
  });

  test("rutas con trucos no salen de la web", async () => {
    for (const r of ["/..%2f..%2fv/x", "/%2e%2e/%2e%2e/index.html", "/a%5c..%5cindex.html", "/%00", "/%zz", "//carta.html", "/blog%2findex.html"]) {
      const x = await e.web("mi-web", r);
      // El propio análisis de la URL resuelve `%2e%2e`: eso es la portada de esta web, nunca otra cosa.
      assert.ok([404, 400].includes(x.status) || x.texto === "portada", `${r}: ${x.status} ${x.texto}`);
    }
  });

  test("solo GET y HEAD; sin service workers ni cookies", async () => {
    for (const m of ["POST", "PUT", "DELETE", "OPTIONS", "PATCH"]) assert.equal((await e.web("mi-web", "/", { method: m })).status, 405, m);
    const h = await e.web("mi-web", "/", { method: "HEAD" });
    assert.deepEqual([h.status, h.texto, h.headers.get("content-length")], [200, "", String(Buffer.byteLength((await e.web("mi-web")).entero))]);
    assert.equal((await e.web("mi-web", "/carta", { headers: { "service-worker": "script" } })).status, 403);
    assert.equal((await e.web("mi-web")).headers.get("set-cookie"), null);
  });

  test("revalidación y trozos (vídeo en el móvil)", async () => {
    const r = await e.web("mi-web", "/v.mp4");
    assert.equal((await e.web("mi-web", "/v.mp4", { headers: { "if-none-match": r.headers.get("etag") } })).status, 304);
    for (const [rango, texto] of [["bytes=2-4", "234"], ["bytes=7-", "789"], ["bytes=-2", "89"]]) {
      const x = await e.web("mi-web", "/v.mp4", { headers: { range: rango } });
      assert.deepEqual([x.status, x.texto], [206, texto], rango);
    }
    assert.equal((await e.web("mi-web", "/v.mp4", { headers: { range: "bytes=20-" } })).status, 416);
  });
});
