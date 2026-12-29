// La carta «Reparto semanal» en el Feed de un móvil: se abre «Cambiar», se escriben otros porcentajes y
// se guarda. Uso: node reparto_carta_navegador.js <playwright> <url> <capturas> <idioma>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, serviceWorkers: "block" })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  // Con la red muy lenta la carta sale antes que las valoraciones: su pie llega después, sin recargar
  let soltar;
  const espera = new Promise((ok) => { soltar = ok; });
  if (idioma === "es") await p.route("**/api/valoraciones", async (r) => { if (r.request().method() === "GET") await espera; await r.continue(); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  const botones = p.locator(".cj-resp.t-cuotas .cj-r");
  await botones.first().waitFor({ timeout: 15000 });
  soltar();
  const like = p.locator('.cj-post[data-tipo="cuotas"] .cj-post-pie [data-voto="like"]');
  await like.waitFor({ timeout: 10000 });
  await like.focus();
  await p.keyboard.press("Enter");
  const foco = await p.evaluate(() => (document.activeElement.dataset || {}).voto);
  await p.waitForTimeout(600); // el ajuste de alturas de los posts
  await p.screenshot({ path: `${carpeta}/reparto-carta-${idioma}.png` });
  await botones.nth(1).click();
  const cajas = p.locator(".cj-hoja .cj-pct");
  await cajas.first().waitFor();
  await cajas.nth(0).fill("50");
  await cajas.nth(1).fill("30");
  await cajas.nth(2).fill("20");
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/reparto-hoja-${idioma}.png` });
  const desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  const puesto = p.waitForResponse((r) => r.url().endsWith("/api/automaticas/reparto"), { timeout: 90000 });
  await p.locator(".cj-hoja .cj-r.pri").click(); // sale al pasar la ventana de «Deshacer»
  const estado = (await puesto).status();
  await b.close();
  console.log(JSON.stringify({ errores, desborda, estado, foco }));
})();
