// La carta del Feed nombra su proyecto por el nombre también en la primera carga:
// node feed_nombre_proyecto_navegador.js <playwright> <url> <carpeta de capturas>. Última línea: JSON. Datos ficticios.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const res = { errores: [], tarde: [], falla: null };
  const abrir = async (ruta) => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(20000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    // todo nombre que llegue a enseñar la carta, aunque sea un instante
    await p.addInitScript(() => {
      window.__nombres = new Set();
      new MutationObserver(() => {
        for (const post of document.querySelectorAll(".cj-post")) {
          const t = post.querySelector("header").textContent;
          window.__nombres.add(/Otro/.test(t) ? "Otro" : /otro/.test(t) ? "otro" : t);
        }
      }).observe(document, { childList: true, subtree: true, characterData: true });
    });
    await p.route(/\/api\/scopes/, ruta);
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator("html[data-sb-listo]").waitFor();
    await p.evaluate(() => window.SBT.setView("cartas"));
    return { ctx, p };
  };
  const nombres = (p) => p.evaluate(() => [...window.__nombres]);

  // seis primeras cargas con la lista de proyectos detrás de las preguntas
  for (let i = 0; i < 6; i++) {
    const { ctx, p } = await abrir(async (r) => { await new Promise((ok) => setTimeout(ok, 1500)); await r.continue().catch(() => {}); });
    await p.locator(".cj-post").first().waitFor();
    res.tarde.push(await nombres(p));
    if (i === 0) await p.screenshot({ path: `${OUT}/feed-nombre-proyecto-390.png` });
    await ctx.close();
  }
  // la primera lista falla: la carta sale igual (se puede contestar) y luego toma el nombre
  let veces = 0;
  const { ctx, p } = await abrir((r) => (veces++ ? r.continue() : r.fulfill({ status: 500, body: "" })));
  await p.locator(".cj-post header", { hasText: "Otro" }).first().waitFor();
  res.falla = await nombres(p);
  await ctx.close();
  await b.close();
  console.log(JSON.stringify(res));
})();
