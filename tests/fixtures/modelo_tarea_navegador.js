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
    const boton = (v) => p.locator(`#sheet-host [data-act="tmodelo"][data-v="${v}"]`);
    const marcado = (v) => p.locator(`#sheet-host [data-act="tmodelo"][data-v="${v}"][aria-pressed="true"]`);
    await marcado("").waitFor();
    await boton("opus").click();
    await marcado("opus").waitFor();
    r.opus = await boton("opus").locator("xpath=../..").innerText();
    await boton("opus").evaluate((e) => e.scrollIntoView({ block: "center" }));
    await p.screenshot({ path: `${carpeta}/modelo-ficha-${idioma}-${ancho}.png` });
    r.desbordaFicha = await desborda();
    await boton("").click();
    await marcado("").waitFor();

    out.anchos[ancho] = r;
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
