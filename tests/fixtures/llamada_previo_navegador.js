// Con `consentimiento_previo`: la casilla sale marcada y quitarla manda. Última línea: JSON.
// Uso: node llamada_previo_navegador.js <ruta de playwright> <url> <carpeta>.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 390, height: 1100 } });
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForSelector("html[data-sb-listo]");
  await p.evaluate(() => window.BandejaExt.api("/api/integraciones/gemini", { metodo: "POST", cuerpo: { clave: "clave-de-prueba-4321" } }));
  await p.evaluate(() => window.SBT.setView("integraciones"));
  await p.click('.in-card[data-id="gemini"]');
  const casilla = p.locator(".in-consiente input");
  const de_serie = await casilla.isChecked();
  await casilla.uncheck();
  await p.click(".in-guardar");
  await p.waitForFunction(() => /Guardado/.test((document.querySelector(".in-res") || {}).textContent || ""));
  const tras_quitarla = await casilla.isChecked();
  await p.locator(".in-consiente").evaluate((e) => e.scrollIntoView({ block: "center" }));
  await p.screenshot({ path: `${carpeta}/consentimiento-previo-quitado.png` });
  const token = await p.evaluate(() => window.BandejaExt.api("/api/llamada/live/token", { metodo: "POST", cuerpo: { modelo: "gemini" } }).then(() => "emitido", (e) => e.body && e.body.error));
  await b.close();
  console.log(JSON.stringify({ de_serie, tras_quitarla, token }));
})().catch((e) => { console.error(e); process.exit(1); });
