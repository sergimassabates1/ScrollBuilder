// El aviso de un encargo por voz que no llegó a empezar. Uso: node encargo_sin_empezar_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const out = {};
  const errores = [];
  const entrar = async (viewport) => {
    const p = await (await b.newContext({ viewport })).newPage();
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector(".encargo-aviso", { timeout: 10000 });
    await dormir(800);
    return p;
  };
  const mirar = async (p, ancho) => ({
    avisos: await p.locator(".encargo-aviso").count(),
    texto: await p.locator(".encargo-aviso").innerText(),
    dentro: await p.locator(".encargo-aviso").evaluate((el, w) => { const r = el.getBoundingClientRect(); return r.left >= 0 && r.right <= w && r.top >= 0; }, ancho),
  });

  // Con el aviso de versión a la vez: no se pisan (hueco entre los dos, en px) y en el móvil los botones miden para el dedo.
  const conVersion = async (p, nombre) => {
    await p.route("**/api/yo?*", async (route) => {
      const r = await route.fetch();
      const j = await r.json();
      await route.fulfill({ response: r, json: { ...j, web: "otra-version", cambios: ["cartas.js", "tablero.js", "voz-pcm.js", "sw.js"] } });
    });
    await p.evaluate(() => window.dispatchEvent(new Event("focus")));
    await p.waitForSelector(".version-nueva", { timeout: 5000 });
    await dormir(300);
    const v = await p.locator(".version-nueva").boundingBox();
    const e = await p.locator(".encargo-aviso").boundingBox();
    if (nombre) await p.screenshot({ path: `${carpeta}/${nombre}.png` });
    return { hueco: Math.round(Math.max(e.y - (v.y + v.height), v.y - (e.y + e.height))), dentro: e.y >= 0 && e.y + e.height <= p.viewportSize().height };
  };
  const botones = (p) => p.locator(".encargo-aviso button").evaluateAll((bs) => bs.map((b) => { const r = b.getBoundingClientRect(); return [r.width, r.height]; }));

  const movil = await entrar({ width: 390, height: 844 });
  out.movil = await mirar(movil, 390);
  await movil.screenshot({ path: `${carpeta}/encargo-movil.png` });
  out.toques = await botones(movil);
  out.apilado390 = await conVersion(movil, "avisos-movil");
  await movil.setViewportSize({ width: 375, height: 667 });
  await dormir(300);
  out.apilado375 = await conVersion(movil);
  const p = await entrar({ width: 1280, height: 800 });
  out.escritorio = await mirar(p, 1280);
  await p.screenshot({ path: `${carpeta}/encargo-escritorio.png` });
  out.apiladoEscritorio = await conVersion(p, "avisos-escritorio");
  await p.click(".version-nueva .vn-x");
  // Una consulta pedida antes de pulsar «Lanzarlo» contesta después: trae el encargo aún pendiente.
  await quitar(p, "**/api/yo?*");
  let soltar, pedida;
  const retenida = new Promise((r) => { soltar = r; });
  const yaPedida = new Promise((r) => { pedida = r; });
  await p.route("**/api/yo?*", async (route) => {
    const r = await route.fetch();
    out.atrasadaTraia = ((await r.json()).sinArrancar || []).length;
    pedida();
    await retenida;
    await route.fulfill({ response: r });
  });
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await yaPedida;
  await p.dblclick(".encargo-aviso .btn.pri");
  await dormir(1500);
  out.trasLanzar = await p.locator(".encargo-aviso").count();
  const llega = p.waitForResponse("**/api/yo?*");
  soltar();
  await llega;
  await dormir(500);
  out.trasAtrasada = await p.locator(".encargo-aviso").count();
  await quitar(p, "**/api/yo?*");
  await p.reload();
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await dormir(1500);
  out.trasRecargar = await p.locator(".encargo-aviso").count();
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
