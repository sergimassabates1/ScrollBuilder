// Lo que se ve mientras `/api/yo` tarda, falla o no contesta.
// node entrada_navegador.js <playwright> <url> <carpeta de capturas> <ancho> <alto>
const [, , PW, URL, OUT, W, H] = process.argv;
const { chromium } = require(PW);
const { quitar } = require("./rutas");
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const movil = Number(W) < 600;
  const ctx = await b.newContext({ viewport: { width: Number(W), height: Number(H) }, isMobile: movil, hasTouch: movil });
  // Cada página apunta si el acceso llegó a verse (un parpadeo dura menos que cualquier espera).
  await ctx.addInitScript(() => {
    const mirar = () => { const l = document.getElementById("login"); if (l && l.offsetParent !== null) window.__acceso = true; requestAnimationFrame(mirar); };
    requestAnimationFrame(mirar);
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  const tarda = (ms) => ctx.route("**/api/yo", async (r) => { await new Promise((ok) => setTimeout(ok, ms)); await r.continue().catch(() => null); });
  const ve = (sel) => p.locator(sel).isVisible();
  const foto = (n) => p.screenshot({ path: `${OUT}/entrada-${n}-${W}.png` });

  // Sin sesión y 3 s de espera: a los 0,5 s ya está el formulario, y lo escrito no se pierde.
  await tarda(3000);
  const salio = Date.now();
  await p.goto(URL, { waitUntil: "commit" });
  await p.waitForTimeout(Math.max(0, 500 - (Date.now() - salio)));
  res.sinSesion = await ve("#form-login input[name=usuario]");
  await foto("sin-sesion");
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("#form-login button[type=submit]"); // antes de que conteste `/api/yo`
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1", null, { timeout: 30000 });
  res.entra = (await ve("#root")) && !(await ve("#login"));
  res.enLaUrl = p.url().includes("password");

  // Con sesión y 3 s: «Cargando…», nunca el formulario.
  await p.reload({ waitUntil: "commit" });
  await p.waitForTimeout(500);
  res.conSesion = { cargando: await ve("#root"), acceso: await ve("#login") };
  await foto("con-sesion");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1", null, { timeout: 30000 });
  res.parpadeo = await p.evaluate(() => !!window.__acceso);

  // `/api/yo` con error: mensaje y «Reintentar» que entra cuando vuelve.
  await quitar(ctx, "**/api/yo");
  await ctx.route("**/api/yo", (r) => r.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await p.reload();
  await p.waitForSelector("#entrada-fallo", { state: "visible", timeout: 5000 }).catch(() => null);
  res.error = await ve("#entrada-fallo");
  await foto("error");
  await quitar(ctx, "**/api/yo");
  if (res.error) await p.click("#entrada-fallo button");
  res.reintenta = !!(await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1", null, { timeout: 5000 }).catch(() => null));
  res.quitaElAviso = !(await ve("#entrada-fallo"));

  // `/api/yo` que no contesta: el mismo mensaje, y «Reintentar» tampoco espera a la petición colgada.
  let colgar = true; // la primera se queda sin contestar; las de después, pasan
  await ctx.route("**/api/yo", (r) => (colgar ? null : r.continue()));
  await p.reload({ waitUntil: "commit" });
  await p.waitForSelector("#entrada-fallo", { state: "visible", timeout: 12000 }).catch(() => null);
  res.colgada = await ve("#entrada-fallo");
  colgar = false;
  if (res.colgada) await p.click("#entrada-fallo button");
  res.saleDeColgada = !!(await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1", null, { timeout: 10000 }).catch(() => null));

  // App instalada: con el service worker puesto, tras cerrar sesión llega la versión sin sesión.
  await p.evaluate(async () => { await navigator.serviceWorker.register("/sw.js"); await navigator.serviceWorker.ready; });
  await p.reload();
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1", null, { timeout: 10000 });
  res.conTrabajador = await p.evaluate(() => !!navigator.serviceWorker.controller);
  await quitar(ctx, "**/api/yo");
  await ctx.clearCookies();
  await tarda(3000);
  await p.reload({ waitUntil: "commit" });
  await p.waitForTimeout(500);
  res.trasSalir = await ve("#form-login input[name=usuario]");
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.log(JSON.stringify({ ...res, fallo: String(e).split("\n")[0] })); process.exit(0); });
