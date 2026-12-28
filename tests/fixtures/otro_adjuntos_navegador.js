// Adjuntar imágenes en «Otra…» de las tarjetas de la Bandeja, en un navegador real. Uso: node
// otro_adjuntos_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
// PC y móvil: la lista de tarjetas. En los dos se elige «Otra…», se adjunta un PNG con el mismo control
// que el chat (la subida tarda 1,5 s a propósito), se escribe un texto y se envía. La imagen
// `captura-de-prueba.png` la deja el test en la carpeta de capturas.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const foto = `${carpeta}/captura-de-prueba.png`;
  const b = await chromium.launch();
  const out = {};
  const entrar = async (p, espera) => {
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click('#form-login button[type=submit]');
    await p.waitForSelector(espera, { timeout: 10000 });
  };

  for (const [nombre, tarea, opciones] of [
    ["pc", "PRJ-57", { viewport: { width: 1280, height: 900 } }],
    ["movil", "PRJ-58", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
  ]) {
    const ctx = await b.newContext(opciones);
    const p = await ctx.newPage();
    p.errores = [];
    p.on("pageerror", (e) => p.errores.push(e.message));
    await entrar(p, `#card-${tarea}`);
    const card = p.locator(`#card-${tarea}`);
    out[nombre] = { ocultoAntes: await card.locator(".dc-adj").isHidden() };
    await card.locator('input[value="otra"]').check();
    out[nombre].visibleConOtra = await card.locator(".dc-adj").isVisible();
    out[nombre].accept = await card.locator(".dc-adj input[type=file]").getAttribute("accept");
    // La subida tarda 1,5 s: mientras, el chip ya enseña la vista previa local y dice «subiendo…».
    await p.route("**/api/adjuntos?*", async (route) => { await dormir(1500); await route.continue(); });
    await card.locator(".dc-adj input[type=file]").setInputFiles(foto);
    await dormir(80);
    const subiendo = card.locator(".dc-adj .c-adj-item.subiendo");
    out[nombre].subiendo = {
      previa: (await subiendo.locator("img").getAttribute("src")).startsWith("blob:"),
      texto: await subiendo.locator(".c-adj-m").textContent(),
    };
    // Enviar con la subida a medias: espera, no manda nada.
    await card.locator(".dc-otra").fill("Mira la captura");
    await card.locator(".dc-acts .btn.pri").click();
    out[nombre].espera = await card.locator(".dc-estado").textContent();
    await card.locator(".dc-adj .c-adj-item:not(.subiendo) img").waitFor({ timeout: 10000 });
    out[nombre].chip = await card.locator(".dc-adj .c-adj-n").textContent();
    await quitar(p, "**/api/adjuntos?*");
    await card.scrollIntoViewIfNeeded();
    await dormir(400);
    await card.screenshot({ path: `${carpeta}/otro-adjuntos-${nombre}.png` });
    out[nombre].desborde = await p.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    await card.locator(".dc-acts .btn.pri").click();
    await p.waitForFunction((id) => !document.querySelector(`#card-${id}`), tarea, { timeout: 10000 });
    out[nombre].errores = p.errores;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
