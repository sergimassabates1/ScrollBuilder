// Ajustes › «Por proyecto»: quitar uno, deshacerlo, y quitarlo con una conversación trabajando.
// Uso: node ajustes_proyecto_quitar_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 760;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 844 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(30000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT);
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.click('.pp [data-proyecto="otro"]');
  const res = {};
  const pestanas = () => p.$$eval(".pp .pp-tab", (xs) => xs.map((x) => x.dataset.proyecto).sort());
  const foto = async (nombre) => {
    await p.locator('.pp [data-bloque="quitar"]').scrollIntoViewIfNeeded().catch(() => null);
    await p.screenshot({ path: `${carpeta}/quitar-${nombre}-${ancho}.png` });
  };
  await p.click(".pp .pp-quitar");
  res.pregunta = await p.textContent(".pp .pp-confirma span");
  res.focoEnNo = await p.evaluate(() => document.activeElement.className.includes("pp-quitar-no"));
  await foto("confirma");
  await p.click(".pp .pp-quitar-no");
  res.trasNo = await pestanas();
  await p.click(".pp .pp-quitar");
  await p.click(".pp .pp-quitar-si");
  await p.waitForSelector(".pp .pp-hecho");
  await p.waitForSelector('.pp [data-quitado="otro"]');
  res.trasQuitar = await pestanas();
  await p.waitForTimeout(900);
  res.focoTrasQuitar = await p.evaluate(() => { const x = document.activeElement; return x.closest(".pp-hecho") ? "aviso" : `${x.tagName}.${x.className}`; });
  res.enLaApp = await p.evaluate(() => window.SBN.esProyecto("otro"));
  await p.locator(".pp .pp-hecho").scrollIntoViewIfNeeded();
  await foto("hecho");
  res.sobra = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  await p.click(".pp .pp-hecho button");
  await p.waitForSelector('.pp [data-proyecto="otro"]');
  await p.waitForFunction(() => window.SBN.esProyecto("otro"));
  res.trasDeshacer = await pestanas();
  await p.click('.pp [data-proyecto="demo"]');
  await p.waitForSelector('.pp [data-proyecto="demo"].on');
  await p.click(".pp .pp-quitar");
  await p.click(".pp .pp-quitar-si");
  await p.waitForSelector('.pp [data-bloque="quitar"] .aj-aviso.mal');
  res.trabajando = await p.textContent('.pp [data-bloque="quitar"] .aj-aviso');
  await foto("trabajando");
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
