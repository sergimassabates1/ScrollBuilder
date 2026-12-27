// Los dos ajustes de las cartas: su orden aunque un script llegue tarde, y botones que el dedo acierta.
// Uso: node ajustes_cartas_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const caso = async (ancho, tarde) => {
    const p = await (await b.newContext({ viewport: { width: ancho, height: 844 }, serviceWorkers: "block" })).newPage();
    await p.route(`**/${tarde}*`, async (r) => { await new Promise((ok) => setTimeout(ok, 1200)); await r.continue(); });
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
    await p.evaluate(() => window.SBT.setView("ajustes"));
    for (const id of ["editor", "vencimientos"]) await p.waitForSelector(`[data-seccion="${id}"] .seg button`, { state: "attached" });
    await p.locator('[data-seccion="vencimientos"]').scrollIntoViewIfNeeded();
    await p.screenshot({ path: `${OUT}/ajustes-cartas-${ancho}.png` });
    return p.evaluate(() => ({
      orden: [...document.querySelectorAll("[data-seccion]")].map((x) => x.dataset.seccion).filter((x) => x === "editor" || x === "vencimientos"),
      alto: Math.min(...[...document.querySelectorAll('[data-seccion="editor"] .seg button, [data-seccion="vencimientos"] .seg button')].map((x) => x.getBoundingClientRect().height)),
      tresDias: document.querySelector('[data-seccion="vencimientos"]').textContent.includes("a los 3 días"),
    }));
  };
  const res = await Promise.all([caso(390, "editor.js"), caso(1280, "vencer.js")]);
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
