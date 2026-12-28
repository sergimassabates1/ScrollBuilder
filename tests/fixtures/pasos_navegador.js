// Varias preguntas seguidas de una misma consulta = un carrusel de pasos con «1/3» y una sola
// respuesta, en un navegador real. Uso: node pasos_navegador.js <ruta de playwright> <url> <carpeta de capturas>.
// Última línea: JSON. PC (tarjeta de la lista) y móvil (tarjeta sin contexto, en la lista).
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const out = {};
  for (const [nombre, opciones] of [
    ["pc", { viewport: { width: 1280, height: 900 } }],
    ["movil", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
  ]) {
    const ctx = await b.newContext(opciones);
    const p = await ctx.newPage();
    const errores = [];
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click('#form-login button[type=submit]');
    await p.waitForSelector('[data-pregunta="t-tres"]', { timeout: 10000 });
    const x = (out[nombre] = {});
    // La Bandeja rehace sus tarjetas cuando llegan datos: capturar la tarjeta falla («not attached») si cambia a
    // mitad. Se lleva a la vista la que haya y se captura la página.
    const foto = async (n) => {
      await p.locator('[data-pregunta="t-tres"]').evaluate((e) => e.scrollIntoView({ block: "center" }));
      await p.screenshot({ path: `${carpeta}/pasos-${nombre}-${n}.png` });
    };

    // Una sola pregunta: la tarjeta de siempre, sin carrusel ni contador.
    x.unaSinPasos = (await p.locator('[data-pregunta="t-una"] .pq-pasos').count()) === 0;

    const card = p.locator('[data-pregunta="t-tres"]');
    const visible = async () => card.evaluate((c) => {
      const r = c.querySelector(".pq-slides").getBoundingClientRect();
      return [...c.querySelectorAll(".pq-slides > .pq-q")].map((q) => {
        const a = q.getBoundingClientRect();
        return a.left >= r.left - 1 && a.right <= r.right + 1;
      });
    });
    x.cuenta = [await card.locator(".pq-cuenta-pasos").textContent()];
    x.visibles = [await visible()];
    x.botones = [await card.locator(".pq-acts .btn.pri").textContent()];
    x.anteriorOculto = await card.locator(".pq-acts .btn:not(.pri)").isHidden();
    await foto(1);

    // Un repintado de la Bandeja (aquí, cruzar el ancho de 760 px) no devuelve la tarjeta a la 1/3.
    await card.locator(".pq-acts .btn.pri").click(); // Siguiente → 2
    await dormir(700);
    const tam = p.viewportSize();
    const cdp = await ctx.newCDPSession(p);
    const medir = (width) => cdp.send("Emulation.setDeviceMetricsOverride", { width, height: tam.height, deviceScaleFactor: opciones.deviceScaleFactor || 1, mobile: !!opciones.isMobile });
    await medir(tam.width > 760 ? 700 : 800);
    await dormir(700);
    x.trasRepintar = await card.locator(".pq-cuenta-pasos").textContent();
    x.inertFuera = await card.evaluate((c) => [...c.querySelectorAll(".pq-slides > .pq-q")].map((q) => q.inert));
    await medir(tam.width);
    await dormir(900);
    x.trasRestaurar = [await card.locator(".pq-cuenta-pasos").textContent(), await visible()];
    // Ocultar la tarjeta (cambiar de vista) y volver: sigue en la 2/3, bien colocada y con sus opciones pulsables.
    await card.evaluate((c) => { c.style.display = "none"; });
    await dormir(300);
    await card.evaluate((c) => { c.style.display = ""; });
    await dormir(900);
    x.trasOcultar = [await card.locator(".pq-cuenta-pasos").textContent(), await visible(), await card.locator(".pq-slides > .pq-q").nth(1).evaluate((q) => q.inert)];
    // Enviar sin elegir en la última: el aviso salta a la pregunta que falta (la 1).
    await card.locator(".pq-acts .btn.pri").click(); // Siguiente → 3
    await dormir(900);
    x.cuenta.push(await card.locator(".pq-cuenta-pasos").textContent());
    x.botones.push(await card.locator(".pq-acts .btn.pri").textContent());
    await card.locator(".pq-acts .btn.pri").click();
    await dormir(700);
    x.faltaAviso = await card.locator(".pq-aviso").textContent();
    x.faltaCuenta = await card.locator(".pq-cuenta-pasos").textContent();

    // Eligir una opción en cada pregunta con los puntos del indicador y enviarlo todo junto.
    for (let k = 0; k < 3; k++) {
      await card.locator(".pq-punto").nth(k).click();
      await dormir(600);
      x.visibles.push(await visible());
      await card.locator(".pq-slides > .pq-q").nth(k).locator(".pq-op").first().click();
    }
    x.anteriorVisible = await card.locator(".pq-acts .btn:not(.pri)").isVisible();
    await card.locator(".pq-punto").nth(2).click();
    await dormir(600);
    await foto(3);
    const envio = p.waitForRequest((r) => r.url().includes("/mensajes") && r.method() === "POST");
    await card.locator(".pq-acts .btn.pri").click();
    const cuerpo = JSON.parse((await envio).postData());
    x.respuestas = cuerpo.respuestas.map((r) => r.header);
    x.texto = cuerpo.texto;
    x.desborde = await p.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    x.errores = errores;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
