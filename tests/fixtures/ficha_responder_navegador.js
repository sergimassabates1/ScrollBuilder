// Contestar desde la ficha de la tarea una pregunta que no está en el Feed, en móvil y escritorio.
// Uso: node ficha_responder_navegador.js <playwright> <url> <capturas> <idioma>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], casos: [] };
  // [ancho, tarea, qué se elige]
  const casos = [[375, "DEM-1", "1"], [375, "DEM-2", "otra"], [1280, "DEM-3", "0"], [1280, "DEM-4", "otra"]];
  for (const [ancho, id, eleccion] of casos) {
    const p = await (await b.newContext({ viewport: { width: ancho, height: 812 }, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
    await p.goto(base + "#" + id);
    await p.reload();
    const ficha = p.locator("#sheet-host .sheet");
    const carta = ficha.locator(".dc-ficha");
    await carta.waitFor({ timeout: 10000 });
    const r = { id, ancho, opciones: await carta.locator(".dc-op").count() };
    await carta.locator(`input[value="${eleccion}"]`).check();
    if (eleccion === "otra") await carta.locator("textarea.dc-otra").fill("Both, cards first");
    // Un cambio de la tarea por otro lado repinta la ficha: lo elegido y lo escrito siguen y se envía.
    await p.evaluate(() => window.SBT.recargar());
    await p.waitForTimeout(600);
    r.marcada = await carta.locator(`input[value="${eleccion}"]`).isChecked();
    if (eleccion === "otra") r.escrito = await carta.locator("textarea.dc-otra").inputValue();
    r.recomendada = await carta.locator(".dc-op.rec").count();
    r.cerrar = await ficha.locator('[data-act="close"]').first().getAttribute("aria-label");
    await p.waitForTimeout(400); // que la hoja acabe de entrar antes de la captura
    r.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    await p.screenshot({ path: `${carpeta}/ficha-responder-${idioma}-${ancho}-${id}.png` });
    await carta.locator(".dc-acts .btn.pri").click();
    await ficha.locator(".dc-ficha").waitFor({ state: "detached", timeout: 10000 });
    await p.waitForFunction(() => !!document.querySelector("#sheet-host .qbox") && !document.querySelector("#sheet-host .preg-hueco, #sheet-host .preg-ficha"), null, { timeout: 10000 });
    r.despues = await ficha.innerText();
    await p.waitForTimeout(500);
    await p.screenshot({ path: `${carpeta}/ficha-respondida-${idioma}-${ancho}-${id}.png` });
    out.casos.push(r);
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
