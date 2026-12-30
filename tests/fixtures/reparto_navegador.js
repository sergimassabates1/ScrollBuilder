// El reparto entre proyectos en un móvil: en «En directo» («Más ajustes») se cambia y se enciende la carta, y la carta del
// Feed se cambia desde su hoja. Uso: node reparto_navegador.js <playwright> <url> <capturas> <idioma>.
const { chromium } = require(process.argv[2]);
const { abrirFilas } = require("./rutas");
const [base, carpeta, idioma] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, serviceWorkers: "block" })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  await p.evaluate(() => window.BandejaExt.irA("directo"));
  await abrirFilas(p);
  await p.locator(".aut-abrir").click();
  const out = { errores };
  const bloque = p.locator(".au-reparto");
  const cajas = bloque.locator(".au-pct");
  await cajas.first().waitFor();
  const guardar = bloque.locator(".au-guardar");
  await cajas.nth(0).fill("70");
  out.sinSumar = await guardar.isDisabled();
  await cajas.nth(1).fill("20");
  await cajas.nth(2).fill("10");
  await guardar.click();
  await bloque.locator(".au-cab").first().locator(".btn").waitFor(); // «A partes iguales»
  await bloque.locator(".au-sw").click();
  await bloque.locator('.au-sw[aria-checked="true"]').waitFor();
  await bloque.evaluate((e) => e.scrollIntoView({ block: "nearest" })); // la vista se repinta sola
  await bloque.screenshot({ path: `${carpeta}/reparto-directo-${idioma}.png` });
  out.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  // Guardar el reparto ya cuenta como el de esta semana: la carta vuelve la siguiente
  await p.evaluate(() => window.BandejaExt.irA("cartas"));
  out.cartaTrasGuardar = await p.locator('.cj-resp.t-cuotas').count();
  await b.close();
  console.log(JSON.stringify(out));
})();
