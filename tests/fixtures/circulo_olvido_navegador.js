// Un límite a medio escribir y olvidado: el campo guarda al salir, así que ningún repintado por olvido lo toca.
// Uso: node circulo_olvido_navegador.js <ruta de playwright> <url>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [], guardados = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("request", (r) => { if (r.method() === "PUT") guardados.push(`${new URL(r.url()).pathname} ${r.postData()}`); });
  await p.clock.install();
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("directo"));
  await p.locator('[data-dxfold="sec:circulo-limites"] > summary').click();
  await p.locator('.cir-lim[data-lim="app"]').focus();
  await p.keyboard.type("12"); // camino de 125
  const campo = await p.$('.cir-lim[data-lim="app"]');
  // Cambian las tareas: el repintado queda esperando al campo.
  await p.evaluate(() => { window.SBT.render(); window.SBN.cambios([["tasks", "APP-1"]]); });
  await p.waitForTimeout(500);
  await p.clock.fastForward(31000);
  await p.waitForTimeout(500);
  const out = { campo: await campo.evaluate((e) => [e.isConnected, e === document.activeElement, e.value]), guardados, errores };
  await b.close();
  console.log(JSON.stringify(out));
})();
