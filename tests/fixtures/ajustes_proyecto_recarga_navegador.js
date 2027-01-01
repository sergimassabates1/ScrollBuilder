// Recargar estando en Ajustes, con la vista dibujada antes de que conteste `/api/yo` (un PC lento): «Por proyecto» y
// «Comprobaciones» piden sus datos en cuanto se sabe que hay sesión.
// Uso: node ajustes_proyecto_recarga_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 900 }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.addInitScript(() => { if (window === top) localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]");
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.waitForSelector('.pp [data-bloque="git"]');

  let pedidoCi = 0;
  p.on("request", (r) => { if (new URL(r.url()).pathname === "/api/ci") pedidoCi++; });
  await p.route("**/api/yo", async (ruta) => { await new Promise((ok) => setTimeout(ok, 1500)); await ruta.continue(); });
  await p.reload();
  await p.waitForFunction(() => window.SBT);
  const dentro = await p.evaluate(() => { window.SBT.setView("ajustes"); return window.SBN.dentro(); });
  await p.waitForSelector("html[data-sb-listo]");
  const res = { errores, dentro };
  res.cargados = await p.waitForSelector('.pp [data-bloque="git"]', { timeout: 6000 }).then(() => true, () => false);
  res.pp = await p.locator(".pp").innerText();
  await p.locator(".pp").evaluate((n) => n.scrollIntoView({ block: "start" }));
  await p.screenshot({ path: `${carpeta}/recarga-${ancho}.png` });
  await p.locator(".ci").scrollIntoViewIfNeeded();
  await p.waitForTimeout(2000); // «Comprobaciones» pide cuando lleva un momento a la vista
  res.ci = pedidoCi;
  await b.close();
  console.log(JSON.stringify(res));
})();
