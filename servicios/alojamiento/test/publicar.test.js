// El oráculo de SB-663 y los topes.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { entorno, sha } from "./entorno.js";

describe("publicar, volver y borrar", () => {
  let e, ana, berta;
  before(async () => { e = await entorno(); [ana, berta] = [await e.instalacion(), await e.instalacion()]; });
  after(() => e.cerrar());

  test("dos instalaciones publican y cada web responde en su subdominio", async () => {
    const v = await e.publicar(ana, "panaderia-luna", { "index.html": "<h1>Pan</h1>", "estilo.css": "h1{color:red}" });
    await e.publicar(berta, "taller-sol", { "index.html": "<h1>Bicis</h1>" });
    const a = await e.web("panaderia-luna"), b = await e.web("taller-sol");
    assert.equal(a.texto, "<h1>Pan</h1>");
    assert.equal(b.texto, "<h1>Bicis</h1>");
    assert.equal(a.headers.get("x-version"), v);
    assert.equal(a.headers.get("content-type"), "text/html; charset=utf-8");
    assert.equal(a.headers.get("x-content-type-options"), "nosniff");
    assert.equal(a.headers.get("set-cookie"), null);
    assert.equal((await e.web("panaderia-luna", "/estilo.css")).headers.get("content-type"), "text/css; charset=utf-8");
    assert.equal((await e.web("no-existe")).status, 404);
  });

  test("ninguna instalación puede leer ni tocar la de otra", async () => {
    const v = (await e.api(ana, "GET", "/v1/sitios/panaderia-luna")).datos.version;
    const ajena = e.manifiesto({ "index.html": "intrusa" });
    assert.equal((await e.api(berta, "POST", "/v1/sitios/panaderia-luna/versiones", ajena)).status, 409);
    for (const [m, ruta] of [["GET", ""], ["DELETE", ""], ["POST", "/volver"], ["GET", `/versiones/${v}`],
      ["GET", `/versiones/${v}/ficheros/0`], ["PUT", `/versiones/${v}/ficheros/0`], ["POST", `/versiones/${v}/publicar`]]) {
      assert.equal((await e.api(berta, m, `/v1/sitios/panaderia-luna${ruta}`)).status, 404, `${m} ${ruta}`);
    }
    // Con una versión de Ana dentro de la web de Berta tampoco.
    for (const [m, ruta] of [["GET", ""], ["GET", "/ficheros/0"], ["PUT", "/ficheros/0"], ["POST", "/publicar"]]) {
      assert.equal((await e.api(berta, m, `/v1/sitios/taller-sol/versiones/${v}${ruta}`)).status, 404, `${m} ${ruta}`);
    }
    assert.equal((await e.api(berta, "POST", "/v1/sitios/taller-sol/volver", { version: v })).status, 409);
    assert.equal((await e.web("panaderia-luna")).texto, "<h1>Pan</h1>");
    assert.deepEqual((await e.api(berta, "GET", "/v1/instalacion")).datos.sitios.map((s) => s.nombre), ["taller-sol"]);
  });

  test("sin credencial, con una falsa o ya cambiada no se hace nada", async () => {
    assert.equal((await e.api(null, "GET", "/v1/instalacion")).status, 401);
    assert.equal((await e.api(`sbp_${"x".repeat(43)}`, "GET", "/v1/instalacion")).status, 401);
    const vieja = await e.instalacion();
    const nueva = (await e.api(vieja, "POST", "/v1/instalacion/credencial")).datos.credencial;
    assert.equal((await e.api(vieja, "GET", "/v1/instalacion")).status, 401);
    assert.equal((await e.api(nueva, "GET", "/v1/instalacion")).status, 200);
  });

  test("publicar es todo o nada", async () => {
    const f = { "index.html": "<h1>Pan 2</h1>", "nuevo.txt": "hola" };
    const b = (await e.api(ana, "POST", "/v1/sitios/panaderia-luna/versiones", e.manifiesto(f))).datos;
    const base = `/v1/sitios/panaderia-luna/versiones/${b.version}`;
    assert.equal((await e.api(ana, "PUT", `${base}/ficheros/0`, new TextEncoder().encode(f["index.html"]))).status, 200);
    const a_medias = await e.api(ana, "POST", `${base}/publicar`);
    assert.equal(a_medias.status, 409);
    assert.deepEqual(a_medias.datos.subir, [{ i: 1, ruta: "nuevo.txt" }]);
    assert.equal((await e.web("panaderia-luna")).texto, "<h1>Pan</h1>");
    assert.equal((await e.web("panaderia-luna", "/nuevo.txt")).status, 404);
    // Lo que no coincide con lo declarado no entra.
    assert.equal((await e.api(ana, "PUT", `${base}/ficheros/1`, new TextEncoder().encode("otra"))).datos.error, "huella");
    assert.equal((await e.api(ana, "PUT", `${base}/ficheros/1`, new TextEncoder().encode("más largo que hola"))).status, 413);
    assert.equal((await e.api(ana, "PUT", `${base}/ficheros/1`, new TextEncoder().encode("ho"))).datos.error, "tamano");
    assert.equal((await e.api(ana, "PUT", `${base}/ficheros/1`, new TextEncoder().encode("hola"))).status, 200);
    assert.equal((await e.api(ana, "POST", `${base}/publicar`)).status, 200);
    assert.equal((await e.web("panaderia-luna")).texto, "<h1>Pan 2</h1>");
  });

  test("volver a la versión anterior", async () => {
    const r = await e.api(ana, "POST", "/v1/sitios/panaderia-luna/volver");
    assert.equal(r.status, 200);
    const a = await e.web("panaderia-luna");
    assert.equal(a.texto, "<h1>Pan</h1>");
    assert.equal(a.headers.get("x-version"), r.datos.version);
    assert.equal((await e.api(ana, "POST", "/v1/sitios/panaderia-luna/volver")).status, 409);
  });

  test("solo se guardan las tres últimas versiones", async () => {
    for (const n of [3, 4, 5]) await e.publicar(ana, "panaderia-luna", { "index.html": `<h1>Pan ${n}</h1>` });
    const s = (await e.api(ana, "GET", "/v1/sitios/panaderia-luna")).datos;
    assert.equal(s.versiones.length, 3);
    assert.equal(await e.objetos(), 3 + 1); // tres de una fichero y la de Berta
  });

  test("exportar devuelve los ficheros tal cual", async () => {
    const s = (await e.api(ana, "GET", "/v1/sitios/panaderia-luna")).datos;
    const m = (await e.api(ana, "GET", `/v1/sitios/panaderia-luna/versiones/${s.version}`)).datos;
    const f = (await e.api(ana, "GET", `/v1/sitios/panaderia-luna/versiones/${s.version}/ficheros/${m.ficheros[0].i}`)).datos;
    assert.equal(sha(f), m.ficheros[0].sha256);
  });

  test("borrar del todo no deja ficheros ni libera el nombre", async () => {
    await e.web("panaderia-luna"); // deja sus bytes en la caché: aun así no se ve
    assert.equal((await e.api(ana, "DELETE", "/v1/sitios/panaderia-luna")).status, 200);
    assert.equal((await e.web("panaderia-luna")).status, 404);
    assert.equal(await e.objetos(), 1); // queda solo la de Berta
    assert.equal((await e.db.prepare("SELECT COUNT(*) AS n FROM ficheros f JOIN versiones v ON v.id = f.version WHERE v.sitio = 'panaderia-luna'").first()).n, 0);
    assert.equal((await e.api(berta, "POST", "/v1/sitios/panaderia-luna/versiones", e.manifiesto({ "index.html": "x" }))).status, 409);
    await e.publicar(ana, "panaderia-luna", { "index.html": "<h1>He vuelto</h1>" });
    assert.equal((await e.web("panaderia-luna")).texto, "<h1>He vuelto</h1>");
  });

  test("borrar la instalación se lleva todo lo suyo", async () => {
    assert.equal((await e.api(ana, "DELETE", "/v1/instalacion")).status, 200);
    assert.equal((await e.web("panaderia-luna")).status, 404);
    assert.equal(await e.objetos(), 1);
    assert.equal((await e.api(ana, "GET", "/v1/instalacion")).status, 401);
    assert.equal((await e.web("taller-sol")).status, 200);
  });
});

describe("topes y qué se admite", () => {
  let e, c;
  before(async () => {
    e = await entorno({ MAX_FICHEROS: "3", MAX_FICHERO: "100", MAX_SITIO: "150", MAX_SITIOS: "2", PUBLICACIONES_DIA: "5", TOPE_TOTAL: "480" });
    c = await e.instalacion();
  });
  after(() => e.cerrar());
  const borrador = (nombre, ficheros) => e.api(c, "POST", `/v1/sitios/${nombre}/versiones`, e.manifiesto(ficheros));

  test("nombres vetados o mal formados", async () => {
    for (const n of ["api", "www", "ab", "a".repeat(41), "-hola", "con_guion", "xn--80ak6aa92e", "mi-banco", "paypal-seguro", "login-cliente", "panel-admin", "soporte-web", "correos-envio"]) {
      assert.equal((await borrador(n, { "index.html": "x" })).datos.error, "nombre", n);
    }
  });

  test("rutas con trucos, ocultos y tipos que no son de una web", async () => {
    for (const r of ["../fuera.html", "/abs.html", "a/../b.html", "a\\b.html", ".env", ".git/config.json", "a//b.html", "_sb/x.html"]) {
      assert.equal((await borrador("pruebas", { "index.html": "x", [r]: "y" })).datos.error, "ruta", r);
    }
    for (const r of ["virus.exe", "app.apk", "todo.zip", "script.php", "app.js.map", "Makefile"]) {
      assert.equal((await borrador("pruebas", { "index.html": "x", [r]: "y" })).datos.error, "tipo", r);
    }
    assert.equal((await borrador("pruebas", { "inicio.html": "x" })).datos.error, "sin_portada");
  });

  test("un programa con extensión de imagen se rechaza", async () => {
    const f = { "index.html": "x", "foto.png": "MZ programa" };
    const b = (await borrador("programa", f)).datos;
    const r = await e.api(c, "PUT", `/v1/sitios/programa/versiones/${b.version}/ficheros/1`, new TextEncoder().encode(f["foto.png"]));
    assert.equal(r.datos.error, "tipo");
  });

  test("tamaño, número de ficheros, de webs y de publicaciones", async () => {
    assert.equal((await borrador("pruebas", { "index.html": "x", "a.txt": "", "b.txt": "", "c.txt": "" })).datos.error, "demasiados_ficheros");
    assert.equal((await borrador("pruebas", { "index.html": "x".repeat(101) })).datos.error, "fichero_grande");
    assert.equal((await borrador("pruebas", { "index.html": "x".repeat(90), "a.txt": "y".repeat(90) })).datos.error, "web_grande");
    const otra = await e.instalacion();
    await e.publicar(otra, "llena-uno", { "index.html": "x".repeat(100) });
    await e.publicar(otra, "llena-dos", { "index.html": "x".repeat(100) });
    assert.equal((await e.api(otra, "POST", "/v1/sitios/llena-tres/versiones", e.manifiesto({ "index.html": "x" }))).datos.error, "demasiadas_webs");
    await e.publicar(otra, "llena-uno", { "index.html": "z".repeat(100) });
    await e.publicar(otra, "llena-uno", { "index.html": "w".repeat(90) });
    assert.equal((await e.api(otra, "POST", "/v1/sitios/llena-uno/versiones", e.manifiesto({ "index.html": "x" }))).datos.error, "demasiadas_publicaciones");
    assert.equal((await borrador("pruebas", { "index.html": "x".repeat(100) })).datos.error, "servicio_lleno");
    assert.equal((await e.api(c, "POST", "/v1/sitios/pruebas/versiones", "x".repeat(300000))).status, 413);
  });
});

describe("registro", () => {
  test("de serie solo con invitación de un uso", async () => {
    const e = await entorno({ REGISTRO: "" });
    try {
      assert.equal((await e.api(null, "POST", "/v1/instalaciones", {})).status, 403);
      const codigo = /7 días\): ([\w-]+)/.exec((await e.panel({ accion: "invitar" })).texto)[1];
      assert.equal((await e.api(null, "POST", "/v1/instalaciones", { invitacion: codigo })).status, 201);
      assert.equal((await e.api(null, "POST", "/v1/instalaciones", { invitacion: codigo })).status, 403);
    } finally { await e.cerrar(); }
  });

  test("abierto: tres altas al día por red", async () => {
    const e = await entorno();
    try {
      const alta = () => e.api(null, "POST", "/v1/instalaciones", {}, { "cf-connecting-ip": "203.0.113.9" });
      for (let i = 0; i < 3; i++) assert.equal((await alta()).status, 201);
      assert.equal((await alta()).status, 429);
    } finally { await e.cerrar(); }
  });
});
