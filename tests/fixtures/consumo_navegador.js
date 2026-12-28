// La vista «Consumo» suelta. Uso: node consumo_navegador.js <playwright> <url> <capturas> <ancho> <idioma>
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho, idioma] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch();
  const w = Number(ancho), movil = w < 600;
  const ctx = await b.newContext({ viewport: { width: w, height: movil ? 844 : 900 }, isMobile: movil, hasTouch: movil });
  const p = await ctx.newPage();
  p.setDefaultTimeout(20000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("consumo"));
  await p.waitForSelector(".cs-graf.tarea .cs-fila");
  await p.waitForFunction(() => getComputedStyle(document.querySelector(".cs-rejilla")).display === "grid");
  const r = { errores, graficos: await p.locator(".cs-graf h3").allTextContents() };
  // La app se repinta sola (datos nuevos): el foco sigue en el pie, que no se saca de la página.
  await p.focus(".cs-pie summary");
  await p.evaluate(() => window.SBT.render());
  r.focoPie = await p.evaluate(() => document.activeElement.tagName);
  r.desborda = await p.evaluate(() => [...document.querySelectorAll(".cs *")].some((e) => e.getBoundingClientRect().right > innerWidth + 1));
  await p.setViewportSize({ width: w, height: movil ? 2100 : 1300 });
  await p.screenshot({ path: `${carpeta}/consumo-suelta-${w}-${idioma}.png` });
  await b.close();
  console.log(JSON.stringify(r));
})().catch((e) => { console.error(e); process.exit(1); });
