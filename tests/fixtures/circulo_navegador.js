// El círculo de «En directo» y el límite de un proyecto.
// Uso: node circulo_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, colorScheme: movil ? "dark" : "light" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("console", (m) => { if (m.type() === "error") errores.push(m.text()); });
  const foto = async (n) => { await p.waitForTimeout(400); await p.screenshot({ path: `${carpeta}/circulo-${ancho}-${n}.png` }); };

  const rechazo = p.waitForEvent("console", (m) => /401/.test(m.text())); // el de antes de entrar: con el equipo cargado llega tarde
  await ctx.addInitScript(() => { window.EV = []; for (const n of ["focusout", "change"]) document.addEventListener(n, (e) => { const t = e.target; if (t.classList && t.classList.contains("cir-lim")) window.EV.push(`${Math.round(performance.now())} ${n} ${t.dataset.lim}=${t.value} conectado=${t.isConnected} ${(new Error().stack || "").split("\n").slice(1, 8).join(" | ")}`); }, true); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await rechazo;
  errores.length = 0; // ese 401 no cuenta
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("directo"));
  await p.waitForSelector(".dxa-c");
  const out = { celdas: await p.locator(".dxa-c").count() };
  // Lo movido desde la última visita: la línea sale sola y se puede repetir el efecto.
  await p.waitForSelector(".dxa-mov:not([hidden]) .dxa-mov-t b");
  out.movimiento = await p.locator(".dxa-mov-t").textContent();
  await p.locator(".dxa-rep").click();
  await p.waitForSelector(".dxa-vuelos .dxa-vuelo", { state: "attached" });
  await p.waitForSelector(".dxa-vuelos .dxa-vuelo", { state: "detached" });
  await foto("1-circulo");
  const caja = await p.locator(".dxa-fig").boundingBox();
  out.circuloEntero = caja.y >= 0 && caja.y + caja.height <= (movil ? 844 - 56 : 800);
  const cabe = () => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  out.sinScrollLateral = await cabe();

  // Teclado: Intro sobre un gajo filtra por su proyecto.
  await p.locator('.dxa-pro[data-scope="blog"]').focus();
  await p.keyboard.press("Enter");
  out.filtrado = await p.locator('.dxa-chip[aria-pressed="true"]').getAttribute("data-filtro");
  // Un segundo proyecto se suma, y los dos siguen elegidos al recargar.
  const elegidos = async () => [await p.locator('.dxa-chip[aria-pressed="true"]').evaluateAll((es) => es.map((e) => e.dataset.filtro)), await p.locator(".dxa-pro").evaluateAll((es) => es.map((e) => e.dataset.scope)), await p.locator(".dxa-c").count(), await p.locator(".cir-num").textContent()];
  await p.locator('.dxa-chip[data-filtro="tienda"]').click();
  out.varios = await elegidos();
  await foto("3-varios");
  await p.reload();
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("directo"));
  await p.waitForSelector(".dxa-c");
  out.recargado = await elegidos();
  await p.locator('.dxa-chip[data-filtro=""]').click();
  out.todos = await p.locator(".dxa-c").count();
  out.resumenDirecto = await p.locator(".dx-big").textContent();

  await p.locator('[data-dxfold="sec:circulo-limites"] > summary').click();
  // Un repintado del tablero (lo que hace un mando al acabar) no quita el límite a medio escribir.
  await p.locator('.cir-lim[data-lim="app"]').focus();
  await p.keyboard.type("1");
  await p.evaluate(() => BandejaExt.recargarTareas());
  await p.waitForTimeout(600);
  await p.keyboard.type("2");
  out.aMedias = await p.evaluate(() => [document.activeElement.dataset.lim, document.activeElement.value]);
  await p.fill('.cir-lim[data-lim="app"]', "");
  await p.fill('.cir-lim[data-lim="tienda"]', "0.5");
  await p.locator('.cir-lim[data-lim="tienda"]').press("Tab"); // guarda y pasa al siguiente campo
  await p.keyboard.type("2");
  await p.waitForSelector('.cir-fila.lleno[data-pid="tienda"]');
  out.foco = await p.evaluate(() => [document.activeElement.dataset.lim, document.activeElement.value]);
  out.fila = await p.locator('.cir-fila[data-pid="tienda"] .cir-dato').textContent();
  out.resumen = await p.locator('[data-resumen="circulo-limites"]').textContent();
  await p.locator(".cir-limites").evaluate((e) => e.scrollIntoView({ block: "nearest" })); // la vista se repinta sola
  await foto("2-limites");
  out.sinScrollLateral = out.sinScrollLateral && (await cabe());
  out.ev = await p.evaluate(() => window.EV);
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
