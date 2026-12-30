// «En directo» en un móvil: el tope propio en el aviso de límite y un «Apagado total» que falla al primer intento.
// Uso: node pausa_apagado_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { abrirFilas } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("dialog", (d) => d.accept()); // «Apagado total» pregunta antes
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  await p.evaluate(() => window.BandejaExt.irA("directo"));
  await abrirFilas(p);
  const aut = p.locator(".aut");
  if ((await p.locator(".aut-abrir").getAttribute("aria-expanded")) !== "true") await p.locator(".aut-abrir").click();
  const estado = aut.locator(".au-estado");
  const modo = (id) => p.locator(`.dx-ap-b[data-modo="${id}"]`);
  // El Automode va plegado con todo encendido: se despliega si hace falta
  const desplegar = async () => { if (!(await modo("total").isVisible())) await p.locator(".hilo-modo").click(); };
  const aviso = p.locator("#aviso");
  const out = {};
  await estado.waitFor();
  out.limite = await estado.innerText();
  await estado.evaluate((e) => e.scrollIntoView({ block: "center" })); // la fila se repinta: se mueve desde la página
  await p.screenshot({ path: `${carpeta}/ajustes-tope-propio.png` });
  await desplegar();
  await modo("total").click();
  await aviso.filter({ hasText: /\S/ }).waitFor();
  // El aviso sale al momento, pero la sección se repinta un poco después de soltar: se espera a lo que dice
  await estado.filter({ hasText: "queda algo en marcha" }).waitFor();
  out.fallo = await estado.innerText();
  out.aviso = await aviso.innerText();
  await modo("total").evaluate((e) => e.scrollIntoView({ block: "center" }));
  await p.screenshot({ path: `${carpeta}/ajustes-sin-parar.png` });
  await modo("total").click(); // el segundo intento sí para
  await estado.filter({ hasText: "Todo parado" }).waitFor();
  out.parado = await estado.innerText();
  out.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
