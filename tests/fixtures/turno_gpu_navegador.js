// La tarjeta «GPU» de «En directo»: sin turno escrito no sale; con él, quién la tiene y quién espera.
// Uso: node turno_gpu_navegador.js <playwright> <url> <capturas> <ancho> <idioma>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho, idioma] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const out = {};

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => SBT.setView("directo"));
  await p.waitForSelector("details.gpu");
  await p.evaluate(() => { document.querySelector("details.gpu").open = true; });
  out.cabeza = await p.textContent("details.gpu .ghead");
  out.filas = await p.locator("details.gpu .lrow").allInnerTexts();
  await p.locator("details.gpu").evaluate((e) => e.scrollIntoView({ block: "nearest" })); // la vista se repinta sola
  await p.waitForTimeout(400);
  await p.screenshot({ path: `${carpeta}/gpu-${ancho}-${idioma}.png` });
  out.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
