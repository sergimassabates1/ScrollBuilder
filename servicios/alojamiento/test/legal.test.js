// SB-664: enlace para denunciar, aceptación, textos legales, ZIP y conservación.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, describe, test } from "node:test";
import { entorno, TITULAR } from "./entorno.js";

const DIA = 86400_000;

describe("legal", () => {
  let e, ana;
  const web = { "index.html": "<!doctype html><h1>Pan</h1>", "blog/index.html": "blog", "404.html": "no está", "foto ñ.txt": "ñ", "vacio.css": "", "a.js": "1" };
  before(async () => { e = await entorno(); ana = await e.instalacion({ aceptar: false }); });
  after(() => e.cerrar());

  test("P6: sin aceptar no se publica; se guarda versión y fecha", async () => {
    const sin = await e.api(ana, "POST", "/v1/sitios/panaderia-luna/versiones", e.manifiesto(web));
    assert.deepEqual([sin.status, sin.datos.error], [403, "condiciones"]);
    const { datos } = await e.api(null, "GET", "/v1/condiciones");
    assert.equal(datos.edad_minima, 18);
    for (const mal of [{ version: datos.version }, { version: "2000-01-01", mayor_de_edad: true }, { version: datos.version, mayor_de_edad: "si" }]) {
      assert.equal((await e.api(ana, "POST", "/v1/instalacion/aceptacion", mal)).status, 422, JSON.stringify(mal));
    }
    const t = Date.now();
    assert.equal((await e.api(ana, "POST", "/v1/instalacion/aceptacion", { version: datos.version, mayor_de_edad: true })).status, 201);
    const [a] = (await e.api(ana, "GET", "/v1/instalacion")).datos.aceptaciones;
    assert.ok(a.version === datos.version && a.fecha >= t - 1000);
    await e.publicar(ana, "panaderia-luna", web);
  });

  test("P1: cada página enlaza al formulario con su dirección, también la 404 y desde la caché", async () => {
    for (const [ruta, pagina] of [["/", "/"], ["/", "/"], ["/blog/", "/blog/"], ["/nada", "/nada"]]) {
      const r = await e.web("panaderia-luna", ruta);
      const enlace = /href="([^"]+)"[^>]*>Denunciar esta web/.exec(r.entero)[1];
      assert.equal(new URL(enlace).searchParams.get("url"), `http://panaderia-luna.sitios.test${pagina}`);
      // HEAD dice el tamaño con el enlace (en GET el simulador comprime y no lo manda).
      assert.equal((await e.web("panaderia-luna", ruta, { method: "HEAD" })).headers.get("content-length"), String(Buffer.byteLength(r.entero)));
      const formulario = await e.pedir("api", `/denunciar${new URL(enlace).search}`);
      assert.ok((await formulario.text()).includes(`value="http://panaderia-luna.sitios.test${pagina}"`));
    }
    assert.equal((await e.web("panaderia-luna")).texto, web["index.html"]); // delante, el fichero tal cual
    assert.equal((await e.web("panaderia-luna", "/a.js")).entero, "1"); // lo que no es una página no se toca
    const r = await e.web("panaderia-luna", "/", { headers: { range: "bytes=0-3" } });
    assert.equal(r.status, 200);
  });

  test("textos legales con el titular, sin huecos", async () => {
    for (const ruta of ["/condiciones", "/privacidad", "/aviso-legal"]) {
      const r = await e.pedir("api", ruta), t = await r.text();
      assert.equal(r.status, 200, ruta);
      for (const dato of [...Object.values(TITULAR), ruta === "/privacidad" ? "Agencia Española" : "denuncias@example.com"]) assert.ok(t.includes(dato), `${ruta}: ${dato}`);
      assert.ok(!/\[(NOMBRE|NIF|DOMICILIO|CORREO|ENLACE|pendiente)/.test(t), ruta);
    }
    assert.ok((await (await e.pedir("api", "/condiciones")).text()).includes('id="encargo"'));
    assert.equal((await e.pedir("api", "/toString")).status, 404);
  });

  test("P7: nombres de marcas, bancos, login, admin o soporte no se pueden usar", async () => {
    for (const n of ["paypal-pagos", "mi-banco", "login", "admin-web", "soporte"]) {
      assert.equal((await e.api(ana, "POST", `/v1/sitios/${n}/versiones`, e.manifiesto(web))).datos.error, "nombre", n);
    }
  });

  test("P8: el ZIP trae la web tal como se subió, y solo la suya", async () => {
    const v = (await e.api(ana, "GET", "/v1/sitios/panaderia-luna")).datos.version;
    const ruta = `/v1/sitios/panaderia-luna/versiones/${v}/zip`;
    const r = await e.pedir("api", ruta, { headers: { authorization: `Bearer ${ana}` } });
    const b = Buffer.from(await r.arrayBuffer());
    assert.equal(r.headers.get("content-length"), String(b.length));
    const zip = join(mkdtempSync(join(tmpdir(), "sb-zip-")), "w.zip");
    writeFileSync(zip, b);
    const salida = execFileSync("python3", ["-I", "-c", "import sys,json,zipfile\nz=zipfile.ZipFile(sys.argv[1])\nassert z.testzip() is None\nprint(json.dumps({n: z.read(n).decode() for n in z.namelist()}))", zip]);
    assert.deepEqual(JSON.parse(salida), web);
    assert.equal((await e.api(await e.instalacion(), "GET", ruta)).status, 404);
  });

  test("lo que una autoridad manda conservar no se borra", async () => {
    await e.publicar(ana, "guardada", { "index.html": "x" });
    assert.ok((await e.panel({})).texto.includes('name="origen" value="orden"'));
    await e.panel({ accion: "retirar", sitio: "guardada", origen: "orden", hechos: "Orden", base: "Norma" });
    assert.ok((await e.panel({ accion: "conservar", sitio: "guardada" })).texto.includes("Se conserva"));
    await e.panel({ accion: "purgar", sitio: "guardada" });
    await e.db.prepare("UPDATE sitios SET retirada = retirada - ? WHERE nombre = 'guardada'").bind(185 * DIA).run();
    const antes = await e.objetos();
    await (await e.mf.getWorker()).scheduled({ cron: "17 3 * * *" });
    await new Promise((r) => setTimeout(r, 300));
    assert.equal(await e.objetos(), antes);
  });

  test("restaurar no quita «Conservar»: hay que levantarlo desde el panel", async () => {
    const otra = await e.instalacion();
    await e.publicar(otra, "retenida", { "index.html": "x" });
    const antes = await e.objetos();
    await e.panel({ accion: "retirar", sitio: "retenida", hechos: "Estafa", base: "Condiciones" });
    await e.panel({ accion: "conservar", sitio: "retenida" });
    const ficha = (await e.panel({ buscar: "retenida" })).texto;
    assert.ok(ficha.includes("se conserva por orden") && ficha.includes('value="soltar"'));
    const restaurar = () => e.panel({ accion: "restaurar", sitio: "retenida", hechos: "Reclamación", base: "Condiciones" });
    assert.ok((await restaurar()).texto.includes("No se restaura"));
    await e.api(otra, "DELETE", "/v1/sitios/retenida");
    assert.equal(await e.objetos(), antes);
    assert.ok((await e.panel({ accion: "soltar", sitio: "retenida" })).texto.includes("Ya no se conserva;"));
    assert.ok((await e.panel({ accion: "soltar", sitio: "retenida" })).texto.includes("No se conservaba"));
    assert.ok((await restaurar()).texto.includes("Restaurada"));
    assert.equal((await e.web("retenida")).status, 200);
  });

  test("levantado «Conservar» con el plazo vencido, la limpieza borra los ficheros", async () => {
    const otra = await e.instalacion();
    await e.publicar(otra, "vencida", { "index.html": "x" });
    await e.panel({ accion: "retirar", sitio: "vencida", origen: "orden", hechos: "Orden", base: "Norma" });
    await e.panel({ accion: "conservar", sitio: "vencida" });
    await e.api(otra, "DELETE", "/v1/instalacion");
    await e.db.prepare("UPDATE sitios SET retirada = retirada - ? WHERE nombre = 'vencida'").bind(185 * DIA).run();
    const antes = await e.objetos();
    assert.ok((await e.panel({ accion: "soltar", sitio: "vencida" })).texto.includes("próxima limpieza"));
    await (await e.mf.getWorker()).scheduled({ cron: "17 3 * * *" });
    await new Promise((r) => setTimeout(r, 300));
    assert.equal(await e.objetos(), antes - 1);
  });

  test("punto de contacto para órdenes, en español e inglés", async () => {
    const t = await (await e.pedir("api", "/aviso-legal")).text();
    assert.ok(t.includes("ordenes@example.com") && t.includes('lang="en"'));
  });

  test("contenido terrorista: no se borra antes, no se descarga y sobrevive a borrar la cuenta", async () => {
    const otra = await e.instalacion();
    const id = (await e.api(otra, "GET", "/v1/instalacion")).datos.instalacion;
    const v = await e.publicar(otra, "orden-web", { "index.html": "x" });
    const antes = await e.objetos();
    await e.panel({ accion: "retirar", sitio: "orden-web", categoria: "terrorismo", origen: "orden", hechos: "Orden", base: "Reglamento 2021/784" });
    assert.equal((await e.api(otra, "GET", `/v1/sitios/orden-web/versiones/${v}/zip`)).status, 403);
    assert.equal((await e.api(otra, "GET", `/v1/sitios/orden-web/versiones/${v}/ficheros/0`)).status, 403);
    assert.ok((await e.panel({ accion: "purgar", sitio: "orden-web" })).texto.includes("no se borra antes"));
    await e.api(otra, "DELETE", "/v1/instalacion");
    assert.equal((await e.api(otra, "GET", "/v1/instalacion")).status, 401);
    const dueno = async () => (await e.db.prepare("SELECT instalacion FROM sitios WHERE nombre = 'orden-web'").first()).instalacion;
    const cuenta = () => e.db.prepare("SELECT 1 FROM instalaciones WHERE id = ?").bind(id).first();
    const limpiar = async () => { await (await e.mf.getWorker()).scheduled({ cron: "17 3 * * *" }); await new Promise((r) => setTimeout(r, 300)); };
    await limpiar();
    assert.deepEqual([await dueno(), await e.objetos()], [id, antes]);
    assert.ok(await cuenta());
    await e.db.prepare("UPDATE sitios SET retirada = retirada - ? WHERE nombre = 'orden-web'").bind(185 * DIA).run();
    await limpiar();
    assert.deepEqual([await dueno(), await cuenta(), await e.objetos()], [null, null, antes - 1]);
  });

  test("si la autoridad prohíbe avisar, ni quien publicó ni las visitas ven la retirada", async () => {
    const otra = await e.instalacion();
    await e.publicar(otra, "reservada", { "index.html": "x" });
    await e.panel({ accion: "retirar", sitio: "reservada", origen: "orden", reservar: "1", hechos: "Orden", base: "Norma" });
    const s = (await e.api(otra, "GET", "/v1/sitios/reservada")).datos;
    assert.deepEqual([s.estado, s.retirada], ["no_disponible", undefined]);
    assert.equal((await e.web("reservada")).status, 404);
    assert.equal((await e.api(otra, "GET", "/v1/instalacion")).datos.sitios[0].estado, "no_disponible");
    await e.db.prepare("UPDATE sitios SET reserva = ? WHERE nombre = 'reservada'").bind(Date.now() - DIA).run();
    assert.equal((await e.api(otra, "GET", "/v1/sitios/reservada")).datos.retirada.hechos, "Orden");
    assert.equal((await e.web("reservada")).status, 410);
  });

  test("con la retirada reservada, ninguna petición ni correo la delata, tampoco al bloquear", async () => {
    const otra = await e.instalacion();
    const id = (await e.api(otra, "GET", "/v1/instalacion")).datos.instalacion;
    await e.publicar(otra, "callada", { "index.html": "x" });
    await e.panel({ accion: "bloquear", instalacion: id, origen: "orden", reservar: "1", hechos: "Orden", base: "Norma" });
    assert.equal((await e.api(otra, "GET", "/v1/sitios/callada")).datos.estado, "no_disponible");
    assert.equal((await e.web("callada")).status, 404);
    for (const [m, ruta] of [["DELETE", "/v1/sitios/callada"], ["POST", "/v1/sitios/callada/volver"], ["POST", "/v1/sitios/callada/versiones"], ["DELETE", "/v1/instalacion"]]) {
      assert.equal((await e.api(otra, m, ruta, {})).datos.error, "no_disponible", `${m} ${ruta}`);
    }
    await e.panel({ accion: "reservar", sitio: "callada" });
    await e.panel({ accion: "reservar", sitio: "callada" });
    const s = await e.db.prepare("SELECT reserva - retirada AS d FROM sitios WHERE nombre = 'callada'").first();
    assert.equal(s.d, 84 * DIA);
    const libre = await e.instalacion();
    const v = await e.publicar(libre, "callada-dos", { "index.html": "x" });
    await e.panel({ accion: "retirar", sitio: "callada-dos", origen: "orden", reservar: "1", hechos: "Orden", base: "Norma" });
    for (const [m, ruta] of [["DELETE", ""], ["POST", "/volver"], ["POST", `/versiones/${v}/publicar`], ["PUT", `/versiones/${v}/ficheros/0`], ["POST", "/versiones"]]) {
      const r = await e.api(libre, m, `/v1/sitios/callada-dos${ruta}`, m === "PUT" ? new Uint8Array([120]) : e.manifiesto({ "index.html": "x" }));
      assert.equal(r.datos.error, "no_disponible", `${m} ${ruta}`);
    }
  });

  test("una orden sobre una web ya retirada se apunta y protege el contenido", async () => {
    const otra = await e.instalacion();
    const v = await e.publicar(otra, "dos-veces", { "index.html": "x" });
    await e.panel({ accion: "retirar", sitio: "dos-veces", hechos: "Estafa", base: "Condiciones" });
    assert.equal((await e.api(otra, "GET", `/v1/sitios/dos-veces/versiones/${v}/zip`)).status, 200);
    const r = await e.panel({ accion: "retirar", sitio: "dos-veces", categoria: "terrorismo", origen: "orden", hechos: "Orden", base: "Reglamento 2021/784" });
    assert.ok(r.texto.includes("orden apuntada"));
    const s = (await e.api(otra, "GET", "/v1/sitios/dos-veces")).datos.retirada;
    assert.deepEqual([s.origen, s.categoria, s.hechos], ["orden", "terrorismo", "Orden"]);
    await e.db.prepare("UPDATE sitios SET retirada = retirada - ? WHERE nombre = 'dos-veces'").bind(85 * DIA).run();
    assert.ok((await e.panel({ accion: "reservar", sitio: "dos-veces" })).texto.includes("No se puede"));
    assert.equal((await e.api(otra, "GET", `/v1/sitios/dos-veces/versiones/${v}/zip`)).status, 403);
    assert.ok((await e.panel({ accion: "purgar", sitio: "dos-veces" })).texto.includes("no se borra antes"));
  });

  test("restaurar una web de una cuenta ya borrada no deja ficheros", async () => {
    const otra = await e.instalacion();
    await e.publicar(otra, "sin-dueno", { "index.html": "x" });
    const antes = await e.objetos();
    await e.panel({ accion: "retirar", sitio: "sin-dueno", hechos: "Estafa", base: "Condiciones" });
    await e.api(otra, "DELETE", "/v1/instalacion");
    await e.panel({ accion: "conservar", sitio: "sin-dueno" });
    assert.ok((await e.panel({ accion: "restaurar", sitio: "sin-dueno", hechos: "Reclamación", base: "Condiciones" })).texto.includes("No se restaura"));
    assert.ok((await e.panel({ accion: "soltar", sitio: "sin-dueno" })).texto.includes("Ya no se conserva;"));
    await e.panel({ accion: "restaurar", sitio: "sin-dueno", hechos: "Reclamación", base: "Condiciones" });
    await (await e.mf.getWorker()).scheduled({ cron: "17 3 * * *" });
    await new Promise((r) => setTimeout(r, 300));
    assert.equal(await e.objetos(), antes - 1);
  });

  test("P8: al borrar la instalación la aceptación se guarda 3 años y después se va", async () => {
    const otra = await e.instalacion();
    const id = (await e.api(otra, "GET", "/v1/instalacion")).datos.instalacion;
    await e.api(otra, "DELETE", "/v1/instalacion");
    const cuantas = async () => (await e.db.prepare("SELECT COUNT(*) AS n FROM aceptaciones WHERE instalacion = ?").bind(id).first()).n;
    const limpiar = async () => { await (await e.mf.getWorker()).scheduled({ cron: "17 3 * * *" }); await new Promise((r) => setTimeout(r, 300)); };
    await limpiar();
    assert.equal(await cuantas(), 1);
    await e.db.prepare("UPDATE aceptaciones SET fin = fin - ? WHERE instalacion = ?").bind(1096 * DIA, id).run();
    await limpiar();
    assert.equal(await cuantas(), 0);
  });
});

describe("sin titular", () => {
  test("no se publica nada y el despliegue lo exige", async () => {
    const e = await entorno({ TITULAR_NIF: "" });
    try {
      const r = await e.api(await e.instalacion(), "POST", "/v1/sitios/una-web/versiones", e.manifiesto({ "index.html": "x" }));
      assert.deepEqual([r.status, r.datos.error], [503, "sin_textos"]);
    } finally { await e.cerrar(); }
    const guion = readFileSync(new URL("../desplegar.sh", import.meta.url), "utf8");
    for (const v of Object.keys(TITULAR)) assert.ok(guion.includes(v), v);
  });
});
