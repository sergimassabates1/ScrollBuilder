// La ficha de una tarea lista que espera sitio, en móvil y escritorio.
// Uso: node ficha_espera_navegador.js <playwright> <url> <capturas> <idioma>.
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
    await p.goto(base + "#DEM-1");
    await p.reload();
    const ficha = p.locator("#sheet-host .sheet");
    await ficha.waitFor();
    // La ficha pide el porqué después de pintarse; si no llega, el texto recogido lo enseña
    await p.waitForFunction(() => /1 (de|of) 1/.test(document.querySelector("#sheet-host").innerText), null, { timeout: 10000 }).catch(() => {});
    await p.waitForTimeout(500); // que la hoja acabe de entrar antes de la captura
    const r = { ficha: await ficha.innerText() };
    await p.screenshot({ path: `${carpeta}/ficha-espera-${idioma}-${ancho}.png` });
    r.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    out.anchos[ancho] = r;
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
