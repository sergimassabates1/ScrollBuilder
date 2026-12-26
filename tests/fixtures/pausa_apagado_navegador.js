// Ajustes en un móvil: el tope propio en el aviso de límite y un «Parar también eso» que falla.
// Uso: node pausa_apagado_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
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
  await p.evaluate(() => window.BandejaExt.irA("ajustes"));
  const panel = p.locator(".au");
  const estado = panel.locator(".au-estado");
  const boton = (nombre) => panel.getByRole("button", { name: nombre, exact: true });
  const out = {};
  await estado.waitFor();
  out.limite = await estado.innerText();
  await estado.scrollIntoViewIfNeeded();
  await p.screenshot({ path: `${carpeta}/ajustes-tope-propio.png` });
  await boton("Pausar todo").click();
  await boton("Parar también eso").click();
  await panel.locator(".pm-aviso").waitFor();
  // El aviso sale al momento, pero la sección se repinta un poco después de soltar: se espera a lo que dice
  await estado.filter({ hasText: "queda algo en marcha" }).waitFor();
  out.fallo = await estado.innerText();
  out.aviso = await panel.locator(".pm-aviso").innerText();
  await boton("Parar también eso").scrollIntoViewIfNeeded();
  await p.screenshot({ path: `${carpeta}/ajustes-sin-parar.png` });
  await boton("Parar también eso").click(); // el segundo intento sí para
  await boton("Parar también eso").waitFor({ state: "detached" });
  await estado.filter({ hasText: "Todo parado" }).waitFor();
  out.parado = await estado.innerText();
  out.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
