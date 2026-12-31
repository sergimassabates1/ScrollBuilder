// Peticiones a la vez: ni una web se queda sin ficheros, ni quedan ficheros sin dueño, ni se pasan los topes.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { entorno } from "./entorno.js";

const pausa = (ms) => new Promise((r) => setTimeout(r, ms));
const texto = (t) => new TextEncoder().encode(t);

describe("carreras", () => {
  let e, c;
  before(async () => { e = await entorno({}, { script: "test/lento-worker.js" }); c = await e.instalacion(); });
  after(() => e.cerrar());
  const borrador = async (nombre, f) => (await e.api(c, "POST", `/v1/sitios/${nombre}/versiones`, e.manifiesto(f))).datos;
  const de = (n, v) => `/v1/sitios/${n}/versiones/${v}`;
  const sinHuerfanos = async () => {
    const { n } = await e.db.prepare("SELECT COUNT(*) AS n FROM ficheros WHERE subido = 1").first();
    assert.equal(await e.objetos(), n);
  };

  test("publicar mientras otro borrador tira el anterior: la web sigue con sus ficheros", async () => {
    await e.publicar(c, "carrera-uno", { "index.html": "a" });
    const v1 = await borrador("carrera-uno", { "index.html": "b" });
    await e.api(c, "PUT", `${de("carrera-uno", v1.version)}/ficheros/0`, texto("b"));
    const otro = e.api(c, "POST", "/v1/sitios/carrera-uno/versiones", e.manifiesto({ "index.html": "c" }));
    await pausa(150);
    const pub = await e.api(c, "POST", `${de("carrera-uno", v1.version)}/publicar`);
    await otro;
    assert.equal(pub.status, 404);
    assert.equal((await e.web("carrera-uno")).texto, "a");
    await sinHuerfanos();
  });

  test("volver a una versión mientras se está borrando: no se puede", async () => {
    const primera = await e.publicar(c, "carrera-dos", { "index.html": "1" });
    for (const t of ["2", "3"]) await e.publicar(c, "carrera-dos", { "index.html": t });
    const cuarta = e.publicar(c, "carrera-dos", { "index.html": "4" });
    // Hasta que la cuarta la marque para borrarla (o ya no esté): una pausa fija falla con el equipo cargado.
    while ((await e.db.prepare("SELECT estado FROM versiones WHERE id = ?").bind(primera).first())?.estado === "lista") await pausa(10);
    const v = await e.api(c, "POST", "/v1/sitios/carrera-dos/volver", { version: primera });
    await cuarta;
    assert.equal(v.status, 409);
    assert.equal((await e.web("carrera-dos")).texto, "4");
  });

  test("un PUT repetido que llega tras publicar no borra el fichero que se ve", async () => {
    const b = await borrador("carrera-cuatro", { "index.html": "se queda" });
    const ruta = `${de("carrera-cuatro", b.version)}/ficheros/0`;
    const lento = e.pedir("api", ruta, { method: "PUT", body: texto("se queda"), headers: { authorization: `Bearer ${c}`, "x-lento": "1" } });
    await pausa(200); // el lento ya leyó que no estaba subido
    await e.api(c, "PUT", ruta, texto("se queda"));
    assert.equal((await e.api(c, "POST", `${de("carrera-cuatro", b.version)}/publicar`)).status, 200);
    assert.equal((await lento).status, 200);
    assert.equal((await e.web("carrera-cuatro")).texto, "se queda");
    await sinHuerfanos();
  });

  test("subir mientras se borra la web no deja objetos sueltos", async () => {
    await e.publicar(c, "carrera-tres", { "index.html": "x" });
    const b = await borrador("carrera-tres", { "index.html": "y", "a.txt": "z" });
    await e.api(c, "PUT", `${de("carrera-tres", b.version)}/ficheros/0`, texto("y"));
    const borrar = e.api(c, "DELETE", "/v1/sitios/carrera-tres");
    await pausa(150);
    await e.api(c, "PUT", `${de("carrera-tres", b.version)}/ficheros/1`, texto("z"));
    await borrar;
    await sinHuerfanos();
  });
});

describe("topes a la vez", () => {
  test("30 borradores simultáneos: uno por web y sin pasar el total", async () => {
    const e = await entorno({ TOPE_TOTAL: "300" });
    try {
      const c = await e.instalacion();
      const pedir = (n) => e.api(c, "POST", `/v1/sitios/${n}/versiones`, e.manifiesto({ "index.html": "x".repeat(100) }));
      const r = await Promise.all(Array.from({ length: 30 }, (_, i) => pedir(`web-${i % 5}`)));
      assert.ok(r.every((x) => [201, 507].includes(x.status)), r.map((x) => x.status).join());
      const { n, bytes, webs } = await e.db.prepare("SELECT COUNT(*) AS n, SUM(bytes) AS bytes, COUNT(DISTINCT sitio) AS webs FROM versiones").first();
      assert.equal(n, webs);
      assert.ok(bytes <= 300, String(bytes));
    } finally { await e.cerrar(); }
  });

  test("crear y borrar no reserva nombres sin fin", async () => {
    const e = await entorno({ MAX_NOMBRES: "3" });
    try {
      const c = await e.instalacion();
      for (const n of ["uno-web", "dos-web", "tres-web"]) {
        await e.publicar(c, n, { "index.html": "x" });
        await e.api(c, "DELETE", `/v1/sitios/${n}`);
      }
      assert.equal((await e.api(c, "POST", "/v1/sitios/cuatro-web/versiones", e.manifiesto({ "index.html": "x" }))).datos.error, "demasiados_nombres");
      await e.publicar(c, "uno-web", { "index.html": "vuelve" });
    } finally { await e.cerrar(); }
  });
});

describe("nombres", () => {
  test("un nombre ya publicado no se libera aunque quede con un borrador sin acabar", async () => {
    const e = await entorno();
    try {
      const [a, b] = [await e.instalacion(), await e.instalacion()];
      await e.publicar(a, "mi-nombre", { "index.html": "x" });
      await e.api(a, "DELETE", "/v1/sitios/mi-nombre");
      await e.api(a, "POST", "/v1/sitios/mi-nombre/versiones", e.manifiesto({ "index.html": "y" }));
      await e.db.prepare("UPDATE versiones SET creada = creada - 172800000").run();
      await e.db.prepare("UPDATE sitios SET creada = creada - 172800000").run();
      await (await e.mf.getWorker()).scheduled({ cron: "17 3 * * *" });
      await pausa(300);
      assert.equal((await e.api(b, "POST", "/v1/sitios/mi-nombre/versiones", e.manifiesto({ "index.html": "z" }))).datos.error, "nombre_ocupado");
    } finally { await e.cerrar(); }
  });
});

describe("panel con la cuenta borrada", () => {
  test("restaurar no vuelve a publicar la web de quien borró su cuenta, y se busca por nombre", async () => {
    const e = await entorno();
    try {
      const c = await e.instalacion();
      await e.publicar(c, "sin-duena", { "index.html": "x" });
      await e.panel({ accion: "retirar", sitio: "sin-duena", hechos: "h", base: "b" });
      await e.api(c, "DELETE", "/v1/instalacion");
      assert.ok((await e.panel({ buscar: "sin-duena" })).texto.includes("Restaurar"));
      await e.panel({ accion: "restaurar", sitio: "sin-duena", hechos: "h", base: "b" });
      assert.equal((await e.web("sin-duena")).status, 404);
    } finally { await e.cerrar(); }
  });
});
