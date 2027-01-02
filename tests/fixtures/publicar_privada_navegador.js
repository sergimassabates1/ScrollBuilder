// La web privada en Chrome: se ve entera, navega, no alcanza la app y sin sesión no se enseña.
const [playwright, dada, carpeta] = process.argv.slice(2);
const url = dada.replace(/\/$/, "");
const { chromium } = require(playwright);

(async () => {
  const nav = await chromium.launch();
  const ctx = await nav.newContext({ viewport: { width: 390, height: 844 } });
  const res = {};
  const sin = await ctx.newPage();
  await sin.goto(`${url}/w/web/`);
  await sin.waitForSelector(".marco-aviso");
  res.sinSesion = await sin.innerText("body");
  res.sinMarco = await sin.locator("iframe").count();
  // Entrar desde una página de dentro acaba en esa página.
  await sin.goto(`${url}/w/web/blog/`);
  await sin.click(".marco-aviso a");
  await sin.waitForFunction(() => location.pathname === "/" && document.readyState === "complete"); // el botón de entrar ya escucha
  await sin.fill('input[name="usuario"]', "ana");
  await sin.fill('input[name="password"]', "una-contraseña-larga");
  await sin.press('input[name="password"]', "Enter");
  await sin.waitForFunction(() => location.pathname === "/w/web/blog/" && document.readyState === "complete");
  await sin.frameLocator("#marco iframe").locator("p").waitFor();
  res.vuelveA = new URL(sin.url()).pathname;
  // Una dirección de fuera no se sigue.
  res.noSigue = [];
  for (const v of ["https://evil.invalid/x", "//evil.invalid/w/x/", "/\\evil.invalid/w/x/", "/w/web/../../api/yo", "javascript:alert(1)"]) {
    await sin.goto(`${url}/?volver=${encodeURIComponent(v)}`);
    await sin.waitForSelector("html[data-sb-listo]");
    res.noSigue.push(new URL(sin.url()).host === new URL(url).host && new URL(sin.url()).pathname === "/");
  }
  // «Reintentar» vuelve a pedir la página.
  let cortado = true, pedidasEstado = 0;
  await sin.route("**/w/web/_estado", (r) => { pedidasEstado++; return cortado ? r.abort() : r.continue(); });
  await sin.goto(`${url}/w/web/`);
  await sin.waitForSelector(".marco-aviso button");
  res.sinRed = await sin.innerText("body");
  cortado = false;
  await sin.click(".marco-aviso button");
  await sin.frameLocator("#marco iframe").locator("h1").waitFor();
  res.reintentos = pedidasEstado;
  // La página que falta tiene salida.
  await sin.goto(`${url}/w/web/no-esta`);
  await sin.waitForSelector(".marco-aviso button");
  res.falta = await sin.innerText(".marco-aviso");
  await sin.click(".marco-aviso button");
  await sin.frameLocator("#marco iframe").locator("h1").waitFor();
  res.trasFalta = new URL(sin.url()).pathname;
  res.barraSinInstalar = await sin.locator(".marco-barra").count();
  // Instalada como app: hay por dónde volver.
  await sin.addInitScript(() => Object.defineProperty(navigator, "standalone", { get: () => true }));
  await sin.goto(`${url}/w/web/`);
  await sin.frameLocator("#marco iframe").locator("h1").waitFor();
  await sin.screenshot({ path: `${carpeta}/web-privada-instalada-390.png` });
  await sin.click(".marco-barra a");
  await sin.waitForFunction(() => location.pathname === "/");
  res.volvioALaApp = true;
  await sin.close();
  await ctx.clearCookies();

  const pg = await ctx.newPage();
  await pg.goto(url);
  await pg.fill('input[name="usuario"]', "ana");
  await pg.fill('input[name="password"]', "una-contraseña-larga");
  await pg.press('input[name="password"]', "Enter");
  await pg.waitForSelector("#login", { state: "hidden" });
  // Las cabeceras llegan tarde: se guarda la promesa y se espera antes de cerrar.
  const pedidas = [];
  // Solo las del marco: la app, al entrar, pide lo mismo con su sesión y a veces aún está en ello.
  pg.on("request", (r) => { if (r.url().includes("/api/datos") && r.frame() !== pg.mainFrame()) pedidas.push(r.allHeaders().then((h) => h.cookie || "")); });
  await pg.goto(`${url}/w/web/`);
  const dentro = pg.frameLocator("#marco iframe");
  await dentro.locator("h1").waitFor();
  const marco = () => pg.frames().find((f) => f.url().includes("_pagina"));
  res.color = await dentro.locator("h1").evaluate((e) => getComputedStyle(e).color);
  res.script = await marco().evaluate(() => window.listo);
  res.titulo = await pg.title();
  await pg.screenshot({ path: `${carpeta}/web-privada-390.png` });
  res.aislada = await marco().evaluate(async (base) => {
    const prueba = async (f) => { try { return String(await f()); } catch (e) { return e.name; } };
    return {
      origen: self.origin,
      cookie: await prueba(() => document.cookie),
      api: await prueba(async () => (await fetch(`${base}/api/datos`)).status),
      padre: await prueba(() => parent.document.body.innerHTML),
    };
  }, url);
  // Aunque lo intente con una etiqueta o navegando, va sin sesión.
  await marco().evaluate((base) => new Promise((ok) => { const i = new Image(); i.onerror = i.onload = ok; i.src = `${base}/api/datos?a`; }), url);
  await dentro.locator("a", { hasText: "blog" }).click();
  await dentro.locator("p", { hasText: "entrada" }).waitFor();
  res.direccion = new URL(pg.url()).pathname;
  await pg.goBack();
  await dentro.locator("h1").waitFor();
  res.atras = new URL(pg.url()).pathname;
  // Ni saca datos fuera, ni cambia la barra por la de la app, ni abre pestañas sola.
  const fuera = [];
  // `route` solo ve lo que de verdad sale: lo que corta la CSP no llega (`request` sí lo anuncia).
  await ctx.route(/evil\.invalid/, (r) => { fuera.push(r.request().url()); return r.abort(); });
  await marco().evaluate(() => { new Image().src = "https://evil.invalid/robo"; });
  await marco().evaluate(() => parent.postMessage({ sb: "ir", ruta: "", ancla: "../../?entrar=1" }, "*"));
  await pg.waitForTimeout(500);
  res.barra = new URL(pg.url()).pathname;
  await dentro.locator("h1").waitFor();
  await dentro.locator("h1").click();
  await marco().evaluate(() => parent.postMessage({ sb: "fuera", url: "https://evil.invalid/x" }, "*"));
  await pg.locator("dialog.marco-salir").waitFor();
  res.pregunta = await pg.locator("dialog.marco-salir").innerText();
  res.pestanas = ctx.pages().length;
  await pg.screenshot({ path: `${carpeta}/web-privada-enlace-390.png` });
  res.abrirYa = await pg.locator("dialog.marco-salir a").getAttribute("href");
  await pg.keyboard.press("Enter"); // lo que iba para la web cae en «Cancelar»
  await pg.locator("dialog.marco-salir").waitFor({ state: "detached" });
  res.trasEnter = ctx.pages().length;
  res.fuera = fuera;
  const ap = await ctx.newPage();
  await ap.goto(url);
  await ap.waitForSelector("html[data-sb-listo]");
  await ap.evaluate(() => BandejaExt.irA("publicar"));
  const estado = (e) => ap.waitForSelector(`.pub[data-estado="${e}"]`);
  await estado("publicado");
  const app = (res.app = {});
  app.cabecera = await ap.innerText(".pub-cab");
  app.estado = (await ap.innerText(".pub > .pub-sub")).trim();
  app.punto = (await ap.locator(".pub > .pub-sub .pub-p").boundingBox()).width;
  app.botones = await ap.locator(".pub-pie button").allInnerTexts();
  app.texto = await ap.innerText(".pub");
  await ap.getByRole("button", { name: "Ver detalle" }).click();
  app.detalle = await ap.innerText(".pub-hoja");
  app.horas = (await ap.locator(".pub-hoja .pub-caja").nth(1).locator(".pub-v").allInnerTexts()).map((t) => t.trim());
  await ap.keyboard.press("Escape");
  await ap.getByRole("button", { name: "Volver a la anterior" }).click();
  await estado("vuelta");
  app.vuelta = (await ap.innerText(".pub > .pub-sub")).trim();
  await ap.getByRole("button", { name: "‹ Todas" }).click();
  await estado("webs");
  await ap.getByRole("button", { name: "Añadir otra web" }).waitFor();
  app.lista = await ap.innerText(".pub");
  await ap.close();
  await marco().evaluate((base) => { location.href = `${base}/api/datos?b`; }, url);
  await pg.waitForTimeout(800);
  // La que corta la CSP no sale y sus cabeceras pueden no llegar nunca: se sueltan las que no contestan.
  const plazo = (p) => Promise.race([p, new Promise((ok) => setTimeout(ok, 3000, null))]);
  res.cookiesApi = (await Promise.all(pedidas.map(plazo))).filter((c) => c !== null);
  res.navegando = await pg.frames()[1].evaluate(() => document.body.innerText);
  console.log(JSON.stringify(res));
  await nav.close();
})().catch((e) => { console.error(e); process.exit(1); });
