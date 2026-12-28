// Lo que llega tarde o de fuera no echa a nadie: un 401 rezagado, y «Abrir» desde otra web con `#cuenta`.
// node entrada_tarde_navegador.js <playwright> <url>
const [, , PW, URL] = process.argv;
const { chromium } = require(PW);
const { quitar } = require("./rutas");
const res = { errores: [] };
const pausa = (ms) => new Promise((ok) => setTimeout(ok, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await ctx.addInitScript(() => {
    const mirar = () => { const l = document.getElementById("login"); if (l && l.offsetParent !== null) window.__acceso = true; requestAnimationFrame(mirar); };
    requestAnimationFrame(mirar);
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  const listo = () => p.waitForFunction(() => document.documentElement.dataset.sbListo === "1", null, { timeout: 30000 });
  const dentro = async () => (await p.locator("#root").isVisible()) && !(await p.locator("#login").isVisible());
  const sinSesion = await (await fetch(URL)).text(); // lo que pinta el servidor si la cookie no viaja

  // La primera `/api/yo` contesta 401 a los 12 s, cuando ya se ha entrado.
  let primera = true;
  await ctx.route("**/api/yo", async (r) => {
    if (!primera) return r.continue();
    primera = false;
    await pausa(12000);
    await r.fulfill({ status: 401, contentType: "application/json", body: '{"error":"sin sesión"}' });
  });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await listo();
  await p.waitForTimeout(6000);
  res.sigueDentro = await dentro();
  await quitar(ctx, "**/api/yo");

  // «Abrir» en la lista de equipos: el equipo está vinculado y hay sesión; no se pasa por la cuenta.
  let entradas = 0;
  await ctx.route(`${URL}/cuenta`, (r) => r.fulfill({ contentType: "application/json", body: '{"vinculada":true}' }));
  await ctx.route(`${URL}/cuenta/entrar`, (r) => { entradas++; return r.fulfill({ status: 400, contentType: "application/json", body: '{"error":"no"}' }); });
  await ctx.route("**/api/yo", async (r) => { await pausa(600); await r.continue(); });
  await ctx.route("http://otra.test/**", (r) => r.fulfill({ contentType: "text/html", body: `<a href="${URL}/#cuenta">Abrir</a>` }));
  await p.goto("http://otra.test/equipos");
  await p.click("a");
  await listo();
  res.desdeOtraWeb = { dentro: await dentro(), porLaCuenta: entradas, seVioElAcceso: await p.evaluate(() => !!window.__acceso) };

  // Lo mismo con el formulario ya pintado (un navegador que no dice de dónde viene).
  await ctx.route(`${URL}/`, (r) => r.fulfill({ contentType: "text/html", body: sinSesion }));
  await p.goto("about:blank");
  entradas = 0;
  await p.goto(`${URL}/#cuenta`);
  await listo();
  res.pintadoSinCookie = { dentro: await dentro(), porLaCuenta: entradas };
  await quitar(ctx, `${URL}/`);

  // Sin sesión de verdad sí entra sola con la cuenta, al confirmarlo el servidor.
  await ctx.clearCookies();
  await p.goto("about:blank");
  entradas = 0;
  await p.goto(`${URL}/#cuenta`);
  await p.waitForTimeout(2000);
  res.sinSesion = entradas;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.log(JSON.stringify({ ...res, fallo: String(e).split("\n")[0] })); process.exit(0); });
