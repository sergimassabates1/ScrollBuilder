// Sin ninguna tarea: «Límites por proyecto» sigue a mano, dice que hay uno puesto y se puede subir.
// Uso: node circulo_vacio_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("console", (m) => { if (m.type() === "error") errores.push(m.text()); });

  const rechazo = p.waitForEvent("console", (m) => /401/.test(m.text())); // el de antes de entrar: con el equipo cargado llega tarde
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await rechazo;
  errores.length = 0; // ese 401 no cuenta
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("directo"));
  await p.waitForSelector(".dx-inicio");
  await p.waitForFunction(() => (document.querySelector('[data-resumen="circulo-limites"]') || {}).textContent);
  const out = { resumen: await p.locator('[data-resumen="circulo-limites"]').textContent() };
  await p.locator('[data-dxfold="sec:circulo-limites"] > summary').click();
  await p.fill('.cir-lim[data-lim="tienda"]', "9");
  await p.locator('.cir-lim[data-lim="tienda"]').press("Tab");
  await p.waitForSelector('.cir-fila:not(.lleno)[data-pid="tienda"]');
  await p.screenshot({ path: `${carpeta}/limites-sin-tareas-${ancho}.png` });
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
