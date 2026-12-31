// Denuncia, retirada, motivo, registro, bloqueo, corte general y limpieza.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { ADMIN, entorno } from "./entorno.js";

const DIA = 86400_000;
const DENUNCIA = { url: "https://falsa-tienda.sitios.test/pago", motivo: "estafa", detalle: "Pide la tarjeta", nombre: "Persona de Ejemplo", correo: "persona@example.com", veraz: "1" };

describe("abuso", () => {
  let e, ana, berta, ref;
  before(async () => {
    e = await entorno();
    [ana, berta] = [await e.instalacion(), await e.instalacion()];
    await e.publicar(ana, "falsa-tienda", { "index.html": "timo" });
    await e.publicar(berta, "buena-web", { "index.html": "bien" });
  });
  after(() => e.cerrar());

  test("cualquiera denuncia sin cuenta y recibe una referencia", async () => {
    assert.equal((await e.web("falsa-tienda", "/_sb/denunciar")).status, 302);
    assert.equal((await e.formulario("/denunciar", { ...DENUNCIA, correo: "" })).status, 400);
    assert.equal((await e.formulario("/denunciar", { ...DENUNCIA, veraz: "" })).status, 400);
    assert.equal((await e.formulario("/denunciar", { ...DENUNCIA, url: "https://otra.example.com/" })).status, 400);
    const r = await e.formulario("/denunciar", DENUNCIA);
    assert.equal(r.status, 200);
    ref = /<strong>([\w-]{12})<\/strong>/.exec(r.texto)[1];
    assert.equal((await e.formulario("/denunciar", { ...DENUNCIA, motivo: "menores", nombre: "", correo: "" })).status, 200);
  });

  test("lo que escribe quien denuncia no se ejecuta en el panel", async () => {
    await e.formulario("/denunciar", { ...DENUNCIA, detalle: '"><script>alert(1)</script>' });
    const p = await e.panel({});
    assert.ok(!p.texto.includes("<script>"));
  });

  test("el panel pide la clave", async () => {
    assert.equal((await e.formulario("/admin", { clave: "otra", accion: "cortar" })).status, 401);
    assert.equal((await e.web("buena-web")).status, 200);
    assert.ok((await e.panel({})).texto.includes(ref));
  });

  test("retirar vale al momento, no deja republicar y quien publicó ve el porqué", async () => {
    await e.web("falsa-tienda"); // en la caché
    assert.ok((await e.panel({ accion: "retirar", sitio: "falsa-tienda", denuncia: ref })).texto.includes("Escribe los hechos"));
    const t = Date.now();
    await e.panel({ accion: "retirar", sitio: "falsa-tienda", denuncia: ref, hechos: "Pedía tarjetas", base: "Condiciones de uso, 4" });
    const r = await e.web("falsa-tienda");
    assert.equal(r.status, 410);
    assert.ok(!r.texto.includes("timo"));
    assert.ok(Date.now() - t < 60_000);
    assert.equal((await e.web("buena-web")).status, 200);
    const s = (await e.api(ana, "GET", "/v1/sitios/falsa-tienda")).datos;
    assert.equal(s.estado, "retirada");
    assert.deepEqual([s.retirada.categoria, s.retirada.hechos, s.retirada.base, s.retirada.alcance, s.retirada.origen, s.retirada.reclamar, s.retirada.plazo_dias],
      ["estafa", "Pedía tarjetas", "Condiciones de uso, 4", "web", "denuncia", "denuncias@example.com", 30]);
    assert.equal((await e.api(ana, "POST", "/v1/sitios/falsa-tienda/versiones", e.manifiesto({ "index.html": "x" }))).status, 403);
    assert.equal((await e.api(ana, "POST", "/v1/sitios/falsa-tienda/volver")).status, 403);
    assert.equal((await e.api(ana, "DELETE", "/v1/sitios/falsa-tienda")).status, 403);
  });

  test("restaurar tras una reclamación", async () => {
    await e.panel({ accion: "restaurar", sitio: "falsa-tienda", hechos: "Reclamación aceptada", base: "Condiciones de uso" });
    assert.equal((await e.web("falsa-tienda")).texto, "timo");
  });

  test("bloquear una instalación retira sus webs; puede leer el motivo y nada más", async () => {
    const id = (await e.api(ana, "GET", "/v1/instalacion")).datos.instalacion;
    await e.panel({ accion: "bloquear", sitio: "falsa-tienda", instalacion: id, hechos: "=REINCIDE()", base: "Condiciones de uso" });
    assert.equal((await e.web("falsa-tienda")).status, 410);
    assert.equal((await e.api(ana, "GET", "/v1/sitios/falsa-tienda")).datos.retirada.alcance, "instalacion");
    for (const [m, r] of [["POST", "/v1/sitios/nueva-web/versiones"], ["DELETE", "/v1/instalacion"], ["POST", "/v1/instalacion/credencial"]]) {
      assert.equal((await e.api(ana, m, r, {})).datos.error, "instalacion_bloqueada", `${m} ${r}`);
    }
  });

  test("una reclamación aceptada restaura la web y deja volver a publicar", async () => {
    await e.panel({ accion: "restaurar", sitio: "falsa-tienda", hechos: "Reclamación aceptada", base: "Condiciones de uso" });
    assert.equal((await e.web("falsa-tienda")).status, 200);
    await e.publicar(ana, "falsa-tienda", { "index.html": "timo" });
    await e.panel({ accion: "retirar", sitio: "falsa-tienda", hechos: "Otra vez", base: "Condiciones de uso" });
  });

  test("el registro de decisiones sale en CSV, sin fórmulas ni datos de quien denuncia", async () => {
    const r = await e.formulario("/admin", { clave: ADMIN, accion: "csv" });
    const lineas = r.texto.trim().split("\r\n");
    assert.equal(lineas.length, 6); // cabecera, retirada, restaurada, bloqueo, restaurada y retirada
    assert.ok(lineas[1].includes(`"${DENUNCIA.url}"`) && lineas[0].includes("direccion"));
    assert.ok(r.texto.includes(`"'=REINCIDE()"`));
    assert.ok(!r.texto.includes("persona@example.com") && !r.texto.includes("Persona de Ejemplo"));
  });

  test("corte general: no se ve ni se publica nada, y se puede borrar y exportar", async () => {
    await e.panel({ accion: "cortar" });
    assert.equal((await e.web("buena-web")).status, 503);
    assert.equal((await e.api(berta, "POST", "/v1/sitios/buena-web/versiones", e.manifiesto({ "index.html": "x" }))).status, 503);
    assert.equal((await e.api(berta, "POST", "/v1/sitios/buena-web/volver")).status, 503);
    assert.equal((await e.api(berta, "GET", "/v1/instalacion")).status, 200);
    await e.panel({ accion: "abrir" });
    assert.equal((await e.web("buena-web")).status, 200);
  });

  test("la limpieza borra borradores viejos y lo retirado a los 6 meses, y conserva lo publicado", async () => {
    await e.api(berta, "POST", "/v1/sitios/sin-acabar/versiones", e.manifiesto({ "index.html": "x" }));
    await e.db.prepare("UPDATE versiones SET creada = creada - ? WHERE sitio = 'sin-acabar'").bind(2 * DIA).run();
    await e.db.prepare("UPDATE sitios SET creada = creada - ?").bind(2 * DIA).run();
    const limpiar = async () => { await (await e.mf.getWorker()).scheduled({ cron: "17 3 * * *" }); await new Promise((r) => setTimeout(r, 300)); };
    await limpiar();
    assert.equal(await e.db.prepare("SELECT 1 FROM sitios WHERE nombre = 'sin-acabar'").first(), null);
    assert.equal(await e.objetos(), 3); // dos versiones retiradas y la de Berta
    await e.db.prepare("UPDATE sitios SET retirada = retirada - ? WHERE nombre = 'falsa-tienda'").bind(185 * DIA).run();
    await limpiar();
    assert.equal(await e.objetos(), 1);
    assert.equal((await e.web("falsa-tienda")).status, 410); // el nombre sigue retirado
    assert.equal((await e.web("buena-web")).status, 200);
  });
});

describe("correos", () => {
  test("una denuncia de una web ya retirada se contesta como retirada: por otra denuncia o por un bloqueo", async () => {
    const enviados = [];
    const { Response } = await import("miniflare");
    const e = await entorno({ REMITENTE: "hola@example.com" },
      { script: "test/correo-worker.js", outboundService: async (r) => { enviados.push(await r.json()); return new Response("{}"); } });
    try {
      const cred = await e.instalacion();
      const id = (await e.api(cred, "GET", "/v1/instalacion")).datos.instalacion;
      await e.publicar(cred, "falsa-tienda", { "index.html": "timo" });
      await e.publicar(cred, "otra-web", { "index.html": "x" });
      const denunciar = async (url) => /<strong>([\w-]{12})<\/strong>/.exec((await e.formulario("/denunciar", { ...DENUNCIA, url })).texto)[1];
      const refs = [await denunciar("falsa-tienda"), await denunciar("falsa-tienda"), await denunciar("otra-web")];
      const porque = { hechos: "Pedía tarjetas", base: "Condiciones de uso" };
      const retirar = (sitio, denuncia, mas) => e.panel({ accion: "retirar", sitio, denuncia, ...porque, ...mas });
      await retirar("falsa-tienda", refs[0]);
      await e.panel({ accion: "bloquear", instalacion: id, ...porque, hechos: "Reincide" }); // baja «otra-web»
      const falsa = await e.panel({ accion: "descartar", sitio: "falsa-tienda", denuncia: refs[1], ...porque });
      assert.ok(falsa.texto.includes("ya está retirada"));
      await retirar("falsa-tienda", refs[1], { hechos: "Segunda denuncia" });
      await retirar("otra-web", refs[2], { hechos: "Denuncia tras el bloqueo" });
      await retirar("otra-web", refs[2]); // repetir no vuelve a escribir a nadie
      await new Promise((r) => setTimeout(r, 300));
      for (const ref of refs) {
        const decision = enviados.filter((m) => m.subject === `Tu denuncia ${ref}: decisión`);
        assert.equal(decision.length, 1, ref);
        assert.ok(decision[0].text.includes("Hemos retirado"));
      }
      assert.ok((await e.panel({})).texto.includes("Denuncias sin decidir (0)"));
      // Quien publicó sigue viendo por qué se retiró, no lo que se contestó después.
      assert.equal((await e.api(cred, "GET", "/v1/sitios/falsa-tienda")).datos.retirada.hechos, "Pedía tarjetas");
      assert.equal((await e.api(cred, "GET", "/v1/sitios/otra-web")).datos.retirada.hechos, "Reincide");
    } finally { await e.cerrar(); }
  });

  test("acuse, aviso y decisión salen por el correo de Cloudflare, con respuesta al buzón", async () => {
    const enviados = [];
    const { Response } = await import("miniflare");
    const e = await entorno({ REMITENTE: "hola@example.com", AVISOS_A: "buzon@example.com" },
      { script: "test/correo-worker.js", outboundService: async (r) => { enviados.push(await r.json()); return new Response("{}"); } });
    try {
      await e.publicar(await e.instalacion(), "falsa-tienda", { "index.html": "timo" });
      const ref = /<strong>([\w-]{12})<\/strong>/.exec((await e.formulario("/denunciar", DENUNCIA)).texto)[1];
      await e.panel({ accion: "descartar", sitio: "falsa-tienda", denuncia: ref, hechos: "No pide nada", base: "Condiciones de uso" });
      await new Promise((r) => setTimeout(r, 300));
      assert.deepEqual(enviados.map((m) => m.to).sort(), ["buzon@example.com", "persona@example.com", "persona@example.com"]);
      assert.ok(enviados.some((m) => m.text.includes("No hemos retirado")));
      assert.ok(enviados.every((m) => m.replyTo === "denuncias@example.com"));
    } finally { await e.cerrar(); }
  });
});

describe("una denuncia se contesta una sola vez", () => {
  test("ni doble clic, ni una pestaña vieja, ni dos envíos a la vez escriben otra fila u otro correo", async () => {
    const enviados = [];
    const { Response } = await import("miniflare");
    const e = await entorno({ REMITENTE: "hola@example.com" },
      { script: "test/correo-worker.js", outboundService: async (r) => { enviados.push(await r.json()); return new Response("{}"); } });
    try {
      const cred = await e.instalacion();
      for (const n of ["web-uno", "web-dos"]) await e.publicar(cred, n, { "index.html": "x" });
      const denunciar = async (url) => /<strong>([\w-]{12})<\/strong>/.exec((await e.formulario("/denunciar", { ...DENUNCIA, url })).texto)[1];
      const porque = { hechos: "Hechos de ejemplo", base: "Condiciones de uso" };
      const panel = (accion, sitio, denuncia) => e.panel({ accion, sitio, denuncia, ...porque });
      const filas = async (ref) => (await e.db.prepare("SELECT decision FROM decisiones WHERE denuncia = ?").bind(ref).all()).results.map((x) => x.decision);
      const correos = async (ref) => {
        await new Promise((r) => setTimeout(r, 300));
        return enviados.filter((m) => m.subject === `Tu denuncia ${ref}: decisión`).length;
      };

      const uno = await denunciar("web-uno");
      await panel("descartar", "web-uno", uno);
      assert.ok((await panel("descartar", "web-uno", uno)).texto.includes("ya está contestada"));
      assert.ok((await panel("retirar", "web-uno", uno)).texto.includes("ya está contestada"));
      assert.deepEqual(await filas(uno), ["sin_retirada"]);
      assert.equal(await correos(uno), 1);
      assert.equal((await e.web("web-uno")).status, 200);

      const dos = await denunciar("web-dos");
      await panel("retirar", "web-dos", dos);
      assert.ok((await panel("descartar", "web-dos", dos)).texto.includes("ya está contestada"));
      await e.panel({ accion: "restaurar", sitio: "web-dos", ...porque });
      await panel("retirar", "web-dos", dos); // la pestaña vieja no la vuelve a retirar
      assert.equal((await e.web("web-dos")).status, 200);
      assert.deepEqual(await filas(dos), ["retirada"]);
      assert.equal(await correos(dos), 1);

      for (let i = 0; i < 3; i++) {
        const nombre = `a-la-vez-${i}`;
        await e.publicar(cred, nombre, { "index.html": "x" });
        const ref = await denunciar(nombre);
        await Promise.all([panel("retirar", nombre, ref), panel("retirar", nombre, ref)]);
        assert.deepEqual(await filas(ref), ["retirada"], nombre);
        assert.equal(await correos(ref), 1, nombre);
        const { n } = await e.db.prepare("SELECT COUNT(*) AS n FROM decisiones WHERE sitio = ?").bind(nombre).first();
        assert.equal(n, 1, nombre);
      }
    } finally { await e.cerrar(); }
  });
});
