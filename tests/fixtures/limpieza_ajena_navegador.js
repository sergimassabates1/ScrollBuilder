// Con la limpieza de una extensión, la de serie no se ve en ninguna vista.
// Uso: node limpieza_ajena_navegador.js <ruta de playwright> <url>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1280, height: 800 } });
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  const leida = p.waitForResponse((r) => r.url().endsWith("/api/limpieza"));
  await p.click("#form-login button[type=submit]");
  await leida;
  const out = {};
  await p.evaluate(() => SBT.setView("bandeja"));
  out.bandeja = await p.locator("section.limp:visible").count();
  await p.evaluate(() => SBT.setView("directo"));
  await p.locator("#content").waitFor();
  out.directo = await p.locator("#dx-sec-limpieza").count();
  await p.evaluate(() => SBT.setView("ajustes"));
  await p.locator("section.pm:visible").first().waitFor();
  out.ajustes = await p.locator(".limp-aj").count();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
