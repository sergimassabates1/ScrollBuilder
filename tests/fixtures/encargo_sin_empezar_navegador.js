// El aviso de un encargo por voz que no llegó a empezar. Uso: node encargo_sin_empezar_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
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

  const movil = await entrar({ width: 390, height: 844 });
  out.movil = await mirar(movil, 390);
  await movil.screenshot({ path: `${carpeta}/encargo-movil.png` });
  const p = await entrar({ width: 1280, height: 800 });
  out.escritorio = await mirar(p, 1280);
  await p.screenshot({ path: `${carpeta}/encargo-escritorio.png` });
  await p.dblclick(".encargo-aviso .btn.pri");
  await dormir(1500);
  out.trasLanzar = await p.locator(".encargo-aviso").count();
  await p.reload();
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await dormir(1500);
  out.trasRecargar = await p.locator(".encargo-aviso").count();
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
