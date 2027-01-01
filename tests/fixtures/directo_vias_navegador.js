// La estación de «En directo»: el camino y lo atascado.
// Uso: node directo_vias_navegador.js <playwright> <url> <carpeta> <usuario> <ancho> [muchas]. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho, muchas] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: muchas ? 1800 : 900 }, deviceScaleFactor: 2 })).newPage();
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
  await p.waitForSelector(".vias-camino");
  const textos = (sel) => p.$$eval(sel, (x) => x.map((n) => n.textContent));
  const res = {
    cifras: await textos(".vias-n"),
    atascados: await textos("li .vias-sub"),
    fila: await p.$$eval("button.vias-c", (x) => x.map((n) => n.getAttribute("aria-label"))),
    marcada: await p.textContent(".vias-marcada"),
  };
  const foto = (n) => p.locator(".vias").screenshot({ path: `${carpeta}/vias-${n}-${ancho}.png`, animations: "disabled" });
  await p.locator(".vias").scrollIntoViewIfNeeded();
  await foto("atascados");
  await p.emulateMedia({ colorScheme: "dark" });
  await foto("oscuro");
  await p.emulateMedia({ colorScheme: "light" });
  res.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  if (muchas) {
    res.minis = await p.$$eval(".vias-mini button", (x) => x.map((n) => n.getAttribute("aria-label")));
    await p.locator("button.vias-c").nth(12).click();
    res.otra = await p.textContent(".vias-marcada");
    await p.locator(".vias-mini button").last().click();
    res.abierta = await p.textContent('.vias-fila[aria-expanded="true"] .vias-titulo');
    res.todas = await p.locator(".vias-grupo li").count();
    res.errores = errores;
    console.log(JSON.stringify(res));
    return b.close();
  }
  await p.locator("button.vias-fila").nth(1).click();
  res.nota = await p.textContent(".vias-nota");
  await foto("abierta");
  await p.click('[data-clave="pruebas"]');
  res.pruebas = await p.textContent(".vias");
  await foto("pruebas");
  await p.focus('[data-clave="vivo"]');
  await p.keyboard.press("Enter");
  res.vivo = await p.locator(".vias li").count();
  res.foco = await p.evaluate(() => document.activeElement.dataset.clave);
  await p.click('[data-clave="apartado"]');
  res.vuelve = await p.locator(".vias li").count();
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
