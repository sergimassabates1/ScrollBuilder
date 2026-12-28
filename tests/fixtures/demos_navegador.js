// Vista Demos: elegir sitio, preparar, activar, abrir y apagar.
// Uso: node demos_navegador.js <ruta de playwright> <url> <carpeta> <ancho> <fichero que suelta a Claude>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho, suelta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, colorScheme: movil ? "dark" : "light" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const foto = async (n) => { await p.waitForTimeout(300); await p.screenshot({ path: `${carpeta}/demos-${ancho}-${n}.png` }); };
  const fila = (id) => p.locator(`[data-demo="${id}"]`);
  const estado = (id, e) => p.waitForSelector(`[data-demo="${id}"][data-estado="${e}"]`);
  const cabe = () => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("chat"));
  // El paso de las demos en «Empieza por aquí». La guía se repinta entera cuando llegan datos al arrancar, así que
  // `scrollIntoViewIfNeeded` puede fallar por coger el nodo viejo: se espera a que esté y se desplaza en la página.
  await p.locator(".pu .pu-cab", { hasText: "demos" }).click(); // los pasos van plegados
  await p.locator(".pu .dmo-chips").waitFor();
  await p.locator(".pu .dmo-chips").evaluate((e) => e.scrollIntoView({ block: "nearest" }));
  await foto("0-primer-uso");
  await p.evaluate(() => BandejaExt.irA("demo"));
  await p.waitForSelector(".dmo .dmo-sitio");
  const out = { sitios: await p.locator(".dmo .dmo-sitio b").allTextContents() };
  await foto("1-elegir");
  const enFoco = () => p.evaluate(() => document.activeElement.dataset.foco || document.activeElement.tagName);
  // «Preparar» sin sitio elegido: se dice para qué se pregunta y el foco va a las opciones.
  await fila("blog").getByRole("button", { name: /^Preparar/ }).click();
  out.pide = await p.locator("#dmo-pide").textContent();
  out.focoAlPedir = await enFoco();
  await foto("1b-preparar-sin-sitio");
  await p.locator(".dmo .dmo-sitio", { hasText: "Mi servidor" }).click();
  await p.fill(".dmo .dmo-servidor input", "-oProxyCommand=x");
  await p.locator(".dmo .dmo-servidor button").click();
  await p.waitForSelector(".dmo .dmo-elector .dmo-aviso.mal:visible");
  out.servidorMalo = await p.locator(".dmo .dmo-elector .dmo-aviso").textContent();
  await foto("2-servidor");
  await p.locator(".dmo .dmo-sitio", { hasText: "Este equipo" }).click();
  await estado("blog", "preparando"); // sin volver a pulsar
  out.donde = await p.locator(".dmo-ahora").textContent();
  // Mover con las flechas y arrepentirse: vuelve a quedar el sitio que había.
  const sitioGuardado = () => p.evaluate(() => fetch("/api/demos-sitio").then((r) => r.json()).then((d) => d.sitio));
  await p.locator(".dmo-ahora + .tlink").click();
  // Con el guardado de la flecha aún en camino.
  await p.route("**/api/demos-sitio", async (r) => { if (r.request().method() === "PUT") await new Promise((s) => setTimeout(s, 600)); await r.continue(); });
  await p.keyboard.press("ArrowUp");
  await p.getByRole("button", { name: "Dejarlo como está" }).click();
  await p.waitForFunction(() => window.SBDEMOS.conf().sitio === "externo");
  await p.waitForFunction(() => window.SBDEMOS.conf().sitio === "local");
  out.trasDejarlo = await sitioGuardado();
  await quitar(p, "**/api/demos-sitio");
  await foto("3-preparando");
  require("fs").writeFileSync(suelta, ""); // con el sitio ya de vuelta, Claude puede dejar la receta
  await estado("blog", "apagada");
  out.ejecuta = await fila("blog").locator(".dmo-ejecuta").textContent();
  await foto("4-lista");
  await fila("blog").getByRole("button", { name: /^Activar/ }).click();
  await estado("blog", "encendida");
  const [demo] = await Promise.all([ctx.waitForEvent("page"), fila("blog").getByRole("link").click()]);
  await demo.waitForLoadState();
  out.titulo = await demo.locator("h1").textContent();
  await demo.close();

  await fila("tienda").getByRole("button", { name: /^Activar/ }).click();
  out.ocupada = await fila("tienda").locator(".dmo-aviso").textContent();
  await foto("5-ocupada");
  await fila("tienda").getByRole("button", { name: "Encender igualmente" }).click();
  await estado("tienda", "encendida");
  out.forzada = await fila("tienda").getAttribute("data-estado");
  await fila("blog").locator(".dmo-nombre").focus();
  await p.keyboard.press("Enter"); // abrir con el teclado no pierde el foco
  out.focoAlAbrir = await enFoco();
  await foto("6-encendidas");
  await fila("blog").getByRole("button", { name: /^Apagar/ }).click();
  await estado("blog", "apagada");
  out.apagada = await fila("blog").getAttribute("data-estado");
  await foto("7-detalle");
  // Cuánto sobra por debajo de la pantalla con una fila abierta (en el móvil no se desplaza nada).
  out.sobra = movil ? await p.evaluate(() => { const c = document.querySelector("#content"); return c.scrollHeight - c.clientHeight; }) : 0;
  out.ancho = await cabe();

  await p.evaluate(() => { SBAJ.ir("demos"); BandejaExt.irA("ajustes"); });
  await p.waitForSelector(".dmo-aj .dmo-sitio.on");
  out.ajustes = await p.locator(".dmo-aj .dmo-sitio", { hasText: "Este equipo" }).getAttribute("aria-checked");
  await foto("8-ajustes");
  const marcada = (foco) => p.waitForFunction((f) => { const a = document.activeElement; return a.dataset.foco === f && a.getAttribute("aria-checked") === "true" && a.getAttribute("aria-disabled") === "false"; }, foco);
  await p.locator(".dmo-aj .dmo-sitio.on").focus();
  await p.keyboard.press("ArrowDown");
  await marcada("sitio:servidor");
  await p.keyboard.press("ArrowDown");
  await marcada("sitio:externo");
  await p.keyboard.press("ArrowDown"); // da la vuelta
  await marcada("sitio:local");
  out.flechas = true;
  out.ancho = out.ancho && (await cabe());
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
