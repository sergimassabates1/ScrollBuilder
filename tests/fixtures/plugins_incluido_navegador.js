// «Planifica tu semana» en Más → Plugins → recomendados, sin red: instalarlo, o ponerlo en lugar de uno propio con
// su identificador sin perder lo guardado. En móvil y escritorio.
// Uso: node plugins_incluido_navegador.js <playwright> <url> <capturas> <nuevo|cambiar>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, caso] = process.argv.slice(3);
const ID = "planifica-tu-semana";

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], medidas: {} };
  for (const [ancho, alto] of [[390, 844], [1280, 860]]) {
    const movil = ancho < 760;
    const p = await (await b.newContext({ viewport: { width: ancho, height: alto }, isMobile: movil, hasTouch: movil, reducedMotion: "reduce" })).newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("plugins"));
    const fila = p.locator(`.pl-item[data-recomendado="${ID}"]`);
    await fila.waitFor();
    const m = (out.medidas[ancho] = { fila: await fila.textContent() });
    const foto = async (estado) => {
      await p.waitForTimeout(400);
      await p.screenshot({ path: `${carpeta}/${caso}-${ancho}-${estado}.png` });
    };
    await fila.evaluate((e) => e.scrollIntoView({ block: "center" }));
    await foto("1-lista");
    await fila.locator(".pl-fila > .btn").first().click();
    const ok = fila.locator(".pl-pie .btn.pri");
    await ok.waitFor();
    m.ficha = await fila.locator(".pl-pie").textContent();
    m.boton = await ok.textContent();
    await foto("2-ficha");
    // Se confirma solo en la última pasada: en las demás queda como estaba para la siguiente.
    if (ancho === 1280) {
      await ok.click();
      await fila.locator(".pl-pie .pl-hecho").waitFor();
      m.hecho = await fila.locator(".pl-pie").textContent();
      await foto("3-hecho");
      // Al ir a quitarlo: a quién sustituyó y qué se borra si se marca la casilla.
      await p.locator('[data-foco="tab-instalados"], [role="tab"]:has-text("Instalados")').first().click();
      const suyo = p.locator(`.pl-item[data-id="${ID}"]`);
      await suyo.locator(`[data-foco="quitar-${ID}"]`).click();
      m.quitar = await suyo.textContent();
      await suyo.evaluate((e) => e.scrollIntoView({ block: "center" }));
      await foto("4-quitar");
    }
    m.desborde = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
