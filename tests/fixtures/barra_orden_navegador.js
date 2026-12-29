// La barra de proyectos por tokens asignados, y su orden al cambiar el reparto sin recargar.
// Uso: node barra_orden_navegador.js <ruta de playwright> <url> <carpeta de capturas>.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 760 }, hasTouch: true, isMobile: true, reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("chat"));
  await p.locator(".c-lista-cab .btn.pri").click();
  await p.waitForSelector(".c-empresas .chip");
  const barra = () => p.locator(".c-empresas .chip[aria-pressed]").allTextContents();
  const out = { barra: await barra(), menu: await p.locator(".c-proy-menu button").allTextContents() };
  await p.screenshot({ path: `${carpeta}/barra-orden.png` });
  // Se cambia el reparto en Ajustes: la barra se reordena sola.
  await p.evaluate(async () => {
    await window.BandejaExt.api("/api/automaticas/reparto", { metodo: "PUT", cuerpo: { pct: { p0: 60, p1: 10, p2: 30 } } });
  });
  await p.waitForFunction((antes) => document.querySelector(".c-empresas .chip[aria-pressed]").textContent !== antes, out.barra[0], { timeout: 40000 });
  out.alCambiar = await barra();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
