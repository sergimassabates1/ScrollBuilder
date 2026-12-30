// «En directo» con la primera petición de lo que corre colgada: se abandona sola y la siguiente trae las cifras.
// Uso: node directo_colgada_navegador.js <playwright> <url>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  let pedidas = 0;
  await p.route("**/api/directo/runs", (r) => (++pedidas === 1 ? null : r.continue())); // la primera no contesta nunca
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  const fallida = p.waitForEvent("requestfailed", { predicate: (x) => x.url().endsWith("/api/directo/runs"), timeout: 30000 });
  await p.evaluate(() => SBT.setView("directo"));
  await fallida;
  await p.evaluate(() => window.SBN_RUNS.recargar());
  await p.waitForSelector("#dx-sec-runs", { state: "attached" });
  const resumen = await p.textContent('[data-resumen="runs"]');
  console.log(JSON.stringify({ pedidas, resumen }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
