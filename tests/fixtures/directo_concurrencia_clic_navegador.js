// La franja de «En directo»: abrirla funciona aunque sus medidores se rehagan entre pulsar y soltar.
// Uso: node directo_concurrencia_clic_navegador.js <ruta de playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];
const DATOS = { ajustes: { min: 2, media: 4, max: 8, ramMaxGb: 40, techo: 0.9 }, ahora: { enMarcha: 3, ramTotalGb: 64, ramUsadaGb: 20 } };

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  await p.route("**/api/concurrencia", (r) => r.fulfill({ json: DATOS }));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("directo"));
  const medidor = p.locator(".dxc-med-v").first();
  await medidor.waitFor();
  const c = await medidor.boundingBox();
  await p.mouse.move(c.x + c.width / 2, c.y + c.height / 2);
  await p.mouse.down();
  await p.evaluate(() => window.SBN_CONC.montar(document.querySelector(".dxc-host"))); // vuelve a pintar, como al llegar datos
  await p.mouse.up();
  console.log(JSON.stringify({ abierta: await p.locator(".dxc-fold").evaluate((d) => d.open) }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
