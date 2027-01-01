// El hilo por páginas. Uso: node hilo_paginas_navegador.js <ruta de playwright> <url> <carpeta de capturas>.
// Última línea: JSON. La primera petición de «anteriores» falla a propósito; luego se reintenta con el botón.
const { chromium } = require(process.argv[2]);
const { unaVez } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const probar = async (nombre, opciones) => {
    const ctx = await b.newContext(opciones);
    const p = await ctx.newPage();
    // Sin directo: así un cambio en un run recarga el hilo.
    await p.addInitScript(() => { window.EventSource = class { constructor() { this.readyState = 0; } close() {} }; });
    const out = { errores: [], pedidos: [] };
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click('#form-login button[type=submit]');
    await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
    await p.waitForFunction(() => window.SBN && window.SBT);
    let fallar = true;
    await p.route("**/api/sesiones/larga/mensajes?*", (route) => {
      const antes = new URL(route.request().url()).searchParams.get("antes");
      out.pedidos.push(antes || "");
      if (antes && fallar) { fallar = false; return route.fulfill({ status: 400, contentType: "application/json", body: '{"error":"a propósito"}' }); }
      return route.continue();
    });
    const turnos = () => p.$$eval(".c-turnos .turno", (es) => es.map((e) => e.dataset.run));
    const esperar = (n) => p.waitForFunction((k) => document.querySelectorAll(".c-turnos .turno").length === k, n, { timeout: 10000 });
    const boton = p.locator(".c-turnos > .c-anteriores");

    await p.evaluate(() => SBN.abrirSesion("larga"));
    await esperar(6);
    await p.waitForTimeout(500);
    out.alAbrir = await turnos();
    out.alFinal = await p.$eval(".c-turnos", (e) => e.scrollHeight - e.scrollTop - e.clientHeight < 5);

    const subir = () => p.$eval(".c-turnos", (e) => { e.dispatchEvent(new WheelEvent("wheel")); e.scrollTop = 0; });
    await subir();
    await p.waitForFunction(() => /Reintentar/.test((document.querySelector(".c-anteriores") || {}).textContent || ""), null, { timeout: 10000 });
    out.trasFallo = { n: (await turnos()).length, boton: await boton.textContent() };

    const alto = () => p.evaluate(() => document.querySelector('[data-run="larga-24"]').getBoundingClientRect().top);
    const antes = await alto();
    await p.evaluate(() => document.querySelector(".c-anteriores").click());
    await esperar(16);
    await p.waitForTimeout(300);
    out.salto = (await alto()) - antes;
    out.trasReintentar = await turnos();
    await p.screenshot({ path: `${carpeta}/hilo-paginas-${nombre}.png` });

    await subir();
    await esperar(26);
    await p.waitForTimeout(300);
    await subir();
    await esperar(30);
    out.arriba = await turnos();
    out.botonAlAcabar = await boton.count();

    // Cambiar de vista con la página en vuelo: al volver, lo que se leía sigue a su altura.
    const lento = (param) => unaVez(p, "**/api/sesiones/larga/mensajes?*", async (route) => {
      if (new URL(route.request().url()).searchParams.has(param)) await new Promise((r) => setTimeout(r, 700));
      return route.fallback();
    });
    const reabrir = async () => {
      await p.evaluate(() => SBN.abrirSesion("corta"));
      await p.waitForSelector('[data-run="corta-1"]');
      await p.evaluate(() => SBN.abrirSesion("larga"));
      await esperar(6);
      await p.waitForTimeout(400);
    };
    await reabrir();
    await lento("antes");
    await p.$eval(".c-turnos", (e) => { e.dispatchEvent(new WheelEvent("wheel")); e.scrollTop = 300; });
    await p.waitForTimeout(200);
    const a1 = await alto();
    await p.evaluate(() => SBT.setView("tablero"));
    await p.waitForTimeout(1000);
    await p.evaluate(() => SBT.setView("chat"));
    await esperar(16);
    await p.waitForTimeout(500);
    out.saltoVista = (await alto()) - a1;

    // Una recarga lenta que acaba después de llegar los anteriores no los borra.
    await reabrir();
    await lento("desde");
    await p.evaluate(() => { SBN.cambios([["runs", "nuevo"]]); });
    await p.waitForTimeout(100);
    await subir();
    await esperar(16);
    await p.waitForTimeout(1200);
    out.trasRecargaLenta = await turnos();

    await p.evaluate(() => SBN.abrirSesion("corta"));
    await p.waitForSelector('[data-run="corta-1"]');
    await p.waitForTimeout(300);
    out.corta = await turnos();
    out.botonCorta = await boton.count();
    await ctx.close();
    return out;
  };
  const [pc, movil] = await Promise.all([
    probar("pc", { viewport: { width: 1280, height: 900 } }),
    probar("movil", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }),
  ]);
  await b.close();
  console.log(JSON.stringify({ pc, movil }));
})().catch((e) => { console.error(e); process.exit(1); });
