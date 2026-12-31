// La estación de «En directo»: las vías, la fila, lo apartado y lo que está en vivo.
// Uso: node directo_vias_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 900 }, deviceScaleFactor: 2 })).newPage();
  p.setDefaultTimeout(30000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT);
  await p.evaluate(() => window.SBT.setView("directo"));
  await p.waitForSelector(".vias-dibujo");
  const res = {
    cifras: await p.$$eval(".vias-num, .vias-cuantos, .vias-fallos", (x) => x.map((n) => n.textContent)),
    fila: await p.locator(".vias-punto").count(),
  };
  await p.locator(".vias").scrollIntoViewIfNeeded();
  await p.locator(".vias").screenshot({ path: `${carpeta}/vias-${ancho}.png`, animations: "disabled" });
  res.alto = await p.evaluate(() => Math.round(document.querySelector(".vias-dibujo").getBoundingClientRect().height));
  await p.click('[data-clave="fila3"]');
  res.ficha = await p.textContent(".vias-detalle");
  await p.locator(".vias").screenshot({ path: `${carpeta}/vias-ficha-${ancho}.png`, animations: "disabled" });
  await p.click('[data-clave="apartado"]');
  res.apartado = await p.textContent(".vias-detalle");
  await p.focus('[data-clave="vivo"]');
  await p.keyboard.press("Enter");
  res.vivo = await p.locator(".vias-detalle li").count();
  res.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
