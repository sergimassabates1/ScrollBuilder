// Ajustes → «Pausa y foco» en un móvil: se pausa y reanuda un proyecto y se pone y quita un veto.
// Uso: node pausa_foco_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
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
  const mando = p.locator(".au-mando");
  const boton = (nombre) => mando.getByRole("button", { name: nombre, exact: true });
  const out = {};
  await boton("Pausar").click();
  await boton("Reanudar").waitFor();
  out.pausado = await mando.locator(".au-cab").innerText();
  await boton("Reanudar").click();
  await boton("Pausar").waitFor();
  await mando.locator(".au-sel").selectOption("veto:legal");
  await boton("Quitar").waitFor();
  out.veto = await mando.locator(".au-orden").innerText();
  await p.screenshot({ path: `${carpeta}/pausa-foco.png` });
  await boton("Quitar").click();
  await boton("Quitar").waitFor({ state: "detached" });
  out.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
