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
  const repartir = (pct) => p.evaluate((x) => window.BandejaExt.api("/api/automaticas/reparto", { metodo: "PUT", cuerpo: { pct: x } }), pct);
  await repartir({ p0: 60, p1: 10, p2: 30 });
  await p.waitForFunction((antes) => document.querySelector(".c-empresas .chip[aria-pressed]").textContent !== antes, out.barra[0], { timeout: 40000 });
  out.alCambiar = await barra();
  // El tablero abierto también, aunque el orden llegue después de su propio repintado.
  await p.evaluate(() => window.SBT.setView("todas"));
  const chips = () => p.locator('[data-act="fscope"]').evaluateAll((l) => l.map((x) => x.dataset.id).filter((x) => x !== "all").slice(0, 3));
  await p.waitForFunction(() => document.querySelector('[data-act="fscope"][data-id="p0"]'), null, { state: "attached" });
  out.tablero = [await chips()];
  await p.route("**/api/scopes", async (r) => { await new Promise((ok) => setTimeout(ok, 700)); await r.continue(); });
  await repartir({ p0: 10, p1: 60, p2: 30 });
  await p.waitForFunction(() => document.querySelectorAll('[data-act="fscope"]')[1].dataset.id === "p1", null, { timeout: 30000 });
  out.tablero.push(await chips());
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
