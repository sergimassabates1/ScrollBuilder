// Ajustes › «Por proyecto» con respuestas que llegan desordenadas a propósito: cada una se pide al
// servidor en su momento y se entrega cuando el guion quiere.
// Uso: node ajustes_proyecto_orden_navegador.js <playwright> <url> <carpeta> <usuario>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, , usuario] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const errores = [];
  const entrar = async (p, login) => {
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    if (login) {
      await p.fill('input[name="usuario"]', usuario);
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
    }
    await p.waitForSelector("[data-view]", { state: "attached" });
    await p.waitForFunction(() => window.SBT);
    await p.evaluate(() => window.SBT.setView("ajustes"));
    await p.waitForSelector('.pp [data-bloque="git"]');
    await p.waitForTimeout(600);
  };
  const p = await ctx.newPage();
  await entrar(p, true);

  // Lo que se retiene: la respuesta ya está pedida (con lo que había entonces) y sale con `soltar()`.
  let retener = false;
  const retenidas = [];
  await p.route(/\/api\/proyectos\/(demo|otro)(\/git)?$/, async (ruta) => {
    if (!retener) return ruta.continue();
    const pedido = ruta.request();
    const respuesta = pedido.method() === "GET" ? await ruta.fetch() : null;
    retenidas.push({
      url: pedido.url(), metodo: pedido.method(),
      soltar: async () => { if (respuesta) await ruta.fulfill({ response: respuesta }); else await ruta.continue(); },
    });
  });
  const esperar = async (n) => { for (let i = 0; i < 200 && retenidas.length < n; i++) await p.waitForTimeout(50); if (retenidas.length < n) throw new Error(`esperaba ${n} peticiones retenidas, hay ${retenidas.length}`); };
  const activo = (c) => p.evaluate((campo) => { const x = document.querySelector(`.pp .pp-gfila[data-c="${campo}"] .aj-op.on`); return x ? x.dataset.op : null; }, c);
  const res = {};

  // «Otro» y enseguida «Demo»: la de «Otro» llega la última
  retener = true;
  await p.click('.pp [data-proyecto="otro"]');
  await esperar(1);
  res.cargando = await p.locator(".pp .pp-gfila").count();
  await p.click('.pp [data-proyecto="demo"]');
  await esperar(2);
  await retenidas[1].soltar();
  await p.waitForSelector('.pp [data-bloque="git"]');
  await retenidas[0].soltar();
  await p.waitForTimeout(600);
  res.trasCambiar = await activo("push");
  retenidas.length = 0;
  retener = false;

  // una lectura pedida antes de guardar (la dispara otra ventana al cambiar la identidad) que llega después
  retener = true;
  const otra = await ctx.newPage();
  await entrar(otra, false);
  await otra.fill(".pp .pp-area", "Desde otra ventana");
  await otra.click('.pp [data-bloque="ide"] .pp-guardar');
  await otra.waitForSelector('.pp [data-bloque="ide"] .aj-aviso.ok');
  await otra.close();
  await p.bringToFront();
  await esperar(1);
  const vieja = retenidas.shift();
  await p.click('.pp .pp-gfila[data-c="push"] .aj-op[data-op="no"]');
  await p.click('.pp [data-bloque="git"] .pp-guardar');
  await esperar(1);
  // mientras guarda no se puede pulsar nada
  res.guardando = await p.evaluate(() => [...document.querySelectorAll('.pp-cuerpo button, .pp-cuerpo input, .pp-cuerpo textarea, .pp-tab')].every((x) => x.disabled));
  const guardar = retenidas.shift();
  retener = false;
  await guardar.soltar();
  await p.waitForSelector('.pp [data-bloque="git"] .aj-aviso');
  await p.waitForFunction(() => !document.querySelector(".pp-tab").disabled);
  res.trasGuardar = await activo("push");
  await vieja.soltar();
  await p.waitForTimeout(600);
  res.trasLaVieja = await activo("push");
  res.otraVez = await p.locator('.pp .pp-gfila[data-c="push"] .aj-op[data-op="yes"]').isEnabled();

  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
