// Ajustes › «Por proyecto»: la marca que no salió por no tener la sesión de Claude iniciada.
// Uso: node ajustes_proyecto_sesion_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: Number(ancho) === 375 ? 667 : 844 }, hasTouch: true, isMobile: true });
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
  const aviso = p.locator('.pp [data-bloque="ide"] .pp-sin-marca');
  await aviso.waitFor();
  await p.waitForTimeout(600);
  await aviso.evaluate((n) => n.scrollIntoView({ block: "center" }));
  await p.screenshot({ path: `${carpeta}/ajustes-sin-sesion-${ancho}.png` });
  const bloque = p.locator('.pp [data-bloque="ide"]');
  const orden = bloque.locator("code");
  const res = { errores, texto: await bloque.innerText(), orden: (await orden.count()) ? await orden.innerText() : "",
    cabe: await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth) };
  await b.close();
  console.log(JSON.stringify(res));
})();
