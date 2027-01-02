// La conversación a la vista sin jerga: cifras y mandos secundarios, detrás de un botón (SB-929-CHAT).
// Uso: node chat_sin_jerga_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3], carpeta = process.argv[4];

(async () => {
  const b = await chromium.launch();
  const out = {};
  for (const ancho of [390, 1280]) {
    const movil = ancho < 761;
    const p = await (await b.newContext({ viewport: { width: ancho, height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, reducedMotion: "reduce" })).newPage();
    p.setDefaultTimeout(10000);
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("chat"));
    await p.waitForSelector(".c-ses");
    await p.evaluate(() => window.BandejaExt.abrirSesion("a"));
    await p.waitForSelector(".t-pie-det");
    const o = {};
    const visto = () => p.locator("#content").innerText();
    o.cerrado = await visto();
    o.micros = await p.locator("[data-micro]:visible, .c-componer .voz-btn:visible").count();
    await p.screenshot({ path: `${carpeta}/sin-jerga-${ancho}.png` });
    await p.click(".c-conv-btn");
    o.menu = await p.locator(".c-conv-menu").innerText();
    await p.keyboard.press("Escape");
    o.escape = await p.locator(".c-conv-menu").isHidden();
    await p.click(".t-pie-det");
    o.pie = await p.locator(".t-pie").innerText();
    out[ancho] = o;
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
