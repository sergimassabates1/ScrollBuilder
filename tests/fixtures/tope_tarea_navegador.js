// El tope por tarea, en «En directo» («Más ajustes») en un móvil: uno de menos de un millón no quita el freno. Uso: node tope_tarea_navegador.js
// <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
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
  await p.locator(".aut-abrir").click();
  const caja = p.locator(".au-tope-tarea");
  const campo = caja.locator("input");
  const boton = caja.locator(".au-guardar-tope");
  await campo.fill("0.4");
  const alto = (await boton.boundingBox()).height;
  const guardado = p.waitForResponse((r) => r.url().endsWith("/api/automaticas") && r.request().method() === "PUT");
  await boton.click();
  await guardado;
  await caja.locator(".au-suma").filter({ hasText: /^$/ }).waitFor({ state: "attached" });
  await caja.scrollIntoViewIfNeeded();
  await p.screenshot({ path: `${carpeta}/directo-tope-tarea.png` });
  console.log(JSON.stringify({ errores, alto: Math.round(alto), campo: await campo.inputValue() }));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
