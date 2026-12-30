// Con qué modelo se trabaja una tarea (su ficha), en móvil y escritorio. Uso: node modelo_tarea_navegador.js <playwright> <url> <capturas> <idioma>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], anchos: {} };
  for (const ancho of [390, 1280]) {
    const p = await (await b.newContext({ viewport: { width: ancho, height: 844 }, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
    const desborda = () => p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    const r = {};
    await p.goto(base + "#DEM-1");
    await p.reload();
    const modelo = p.locator('#sheet-host [data-sel="modelo"]');
    const marcado = (v) => ({ waitFor: () => p.waitForFunction((x) => { const s = document.querySelector('#sheet-host [data-sel="modelo"] option[selected]'); return s && s.value === x; }, v) });
    await p.locator('#sheet-host [data-tk="detalles"] > summary').click();
    await marcado("").waitFor();
    await modelo.selectOption("opus");
    await marcado("opus").waitFor();
    r.opus = await modelo.locator("xpath=../..").innerText();
    await modelo.evaluate((e) => e.scrollIntoView({ block: "center" }));
    await p.screenshot({ path: `${carpeta}/modelo-ficha-${idioma}-${ancho}.png` });
    r.desbordaFicha = await desborda();
    await modelo.selectOption("");
    await marcado("").waitFor();

    out.anchos[ancho] = r;
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
