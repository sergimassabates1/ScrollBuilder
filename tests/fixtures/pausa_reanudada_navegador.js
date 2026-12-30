// «En directo» con todo parado y una tarea que la persona ha reanudado a mano: qué dice «Más ajustes».
// Uso: node pausa_reanudada_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { abrirFilas } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  await p.evaluate(() => window.BandejaExt.irA("directo"));
  await abrirFilas(p);
  if ((await p.locator(".aut-abrir").getAttribute("aria-expanded")) !== "true") await p.locator(".aut-abrir").click();
  const panel = p.locator(".aut");
  await panel.locator(".au-estado").waitFor();
  const ajustes = await panel.innerText();
  // El panel se repinta solo: `scrollIntoViewIfNeeded` falla si el botón se cambia entre que se
  // encuentra y se mueve. Mover desde la página no falla, y el botón tiene que estar igual.
  await p.locator('.dx-ap-b[data-modo="total"]').evaluate((e) => e.scrollIntoView({ block: "center" }));
  await p.screenshot({ path: `${carpeta}/ajustes-reanudada-con-todo-parado.png` });
  await b.close();
  console.log(JSON.stringify({ errores, ajustes }));
})();
