// Lo que dice la pantalla con nada listo para arrancar: «En directo», la franja de tareas a la vez y
// la ficha de una tarea que va con Opus de serie. Uso: node … <playwright> <url> <capturas>.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 }, serviceWorkers: "block" })).newPage();
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 30000 });
  await p.evaluate(() => window.BandejaExt.irA("directo"));
  await p.waitForSelector(".dxc", { state: "attached", timeout: 30000 });
  await p.waitForFunction(() => document.querySelector("#content .empty")?.textContent.includes("2"), null, { timeout: 30000 });
  out.vacio = await p.locator("#content .empty").first().textContent();
  out.franja = await p.locator(".dxc").first().textContent();
  await p.goto(base + "#DEM-2");
  await p.reload();
  const ficha = p.locator('#sheet-host [data-sel="modelo"]');
  await p.locator('#sheet-host [data-tk="detalles"] > summary').click();
  await ficha.waitFor({ timeout: 30000 });
  out.ficha = await ficha.locator("xpath=../..").innerText();
  await b.close();
  console.log(JSON.stringify(out));
})();
