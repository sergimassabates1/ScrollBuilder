// Ajustes › «Por proyecto»: quitar el último y que «Deshacer» falle una vez.
// Uso: node ajustes_proyecto_quitar_ultimo_navegador.js <playwright> <url> <carpeta> <usuario>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })).newPage();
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
  const res = {};
  await p.click(".pp .pp-quitar");
  await p.click(".pp .pp-quitar-si");
  await p.waitForSelector(".pp .pp-hecho");
  res.vacio = await p.textContent(".pp .pp-cuerpo");
  let falla = true;
  await p.route(/\/api\/proyectos\/quitados\/demo$/, (ruta) => (falla ? ruta.fulfill({ status: 400, contentType: "application/json", body: '{"error":"inválido","detalle":"no va"}' }) : ruta.continue()));
  await p.click(".pp .pp-hecho button");
  await p.waitForSelector(".pp .pp-quitados .aj-aviso.mal");
  res.trasFallar = await p.textContent(".pp .pp-cuerpo");
  await p.screenshot({ path: `${carpeta}/quitar-ultimo-390.png` });
  falla = false;
  await p.click(".pp .pp-quitado button");
  await p.waitForSelector('.pp [data-proyecto="demo"]');
  res.pestanas = await p.$$eval(".pp .pp-tab", (xs) => xs.map((x) => x.dataset.proyecto));
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
