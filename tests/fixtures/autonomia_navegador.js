// La vista «Autonomía». Uso: node autonomia_navegador.js <playwright> <url> <capturas> <ancho> <idioma> <nombre>
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho, idioma, nombre] = process.argv.slice(3);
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
  await p.evaluate(() => BandejaExt.irA("autonomia"));
  await p.waitForSelector(".au .au-pie:not(:empty)");
  const textos = (sel) => p.locator(sel).evaluateAll((es) => es.filter((e) => e.offsetParent).map((e) => e.textContent));
  const r = {
    errores,
    cifras: await textos(".au-cifras .au-val"),
    veredicto: await textos(".au-veredicto strong"),
    vacio: await textos(".au-vacio"),
    acciones: await textos(".au-tabla td.acc code"),
    graficos: await p.locator(".au-svg:visible").count(),
  };
  const desborda = () => p.evaluate(() => [...document.querySelectorAll(".au *")].some((e) => e.offsetParent && !e.closest(".au-tabla-wrap, .au-tip") && e.getBoundingClientRect().right > innerWidth + 1));
  r.desborda = await desborda();
  await p.setViewportSize({ width: w, height: movil ? 1900 : 1500 });
  await p.screenshot({ path: `${carpeta}/autonomia-${nombre}-${w}-${idioma}.png` });
  if (r.graficos) { // otro periodo y la tabla día a día
    await p.locator(".au-rango button").first().click();
    await p.waitForFunction(() => document.querySelector(".au-rango button").getAttribute("aria-pressed") === "true");
    await p.locator(".au-detalle summary").click();
    await p.waitForFunction(() => document.querySelectorAll(".au-detalle tbody tr").length === 7);
    r.desborda = r.desborda || (await desborda());
  }
  await b.close();
  console.log(JSON.stringify(r));
})().catch((e) => { console.error(e); process.exit(1); });
