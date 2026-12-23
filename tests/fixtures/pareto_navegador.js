// El gráfico de calidad y precio en sus dos sitios (Integraciones y Ajustes → Modelos).
// Uso: node pareto_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

// Lo que se ve mal: etiquetas que se pisan entre sí o se salen, y página que se desborda.
const medir = () => {
  const svg = [...document.querySelectorAll(".pa-svg")].filter((x) => x.getBoundingClientRect().width > 0).pop(); // el de la hoja va después del de la página
  const marco = svg.getBoundingClientRect();
  const cajas = [...svg.querySelectorAll(".pa-etiqueta")].map((t) => t.getBoundingClientRect());
  let pisadas = 0;
  cajas.forEach((a, i) => cajas.slice(i + 1).forEach((b) => {
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 3 && b.top < a.bottom - 3) pisadas++;
  }));
  const pa = svg.closest(".pa");
  return {
    pisadas,
    fuera: cajas.filter((c) => c.left < marco.left - 1 || c.right > marco.right + 1).length,
    etiquetas: cajas.length,
    frontera: svg.querySelectorAll(".pa-punto.front").length,
    desborda: document.documentElement.scrollWidth > window.innerWidth + 1 || pa.scrollWidth > pa.clientWidth + 1,
    pie: pa.querySelector(".pa-pie").textContent,
    tira: pa.querySelector(".pa-tira") ? pa.querySelector(".pa-tira").textContent : "",
  };
};

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], vistas: {} };
  for (const ancho of [375, 1280]) {
    for (const tema of ["light", "dark"]) {
      const movil = ancho < 761;
      const ctx = await b.newContext({ viewport: { width: ancho, height: movil ? 812 : 900 }, hasTouch: movil, isMobile: movil, colorScheme: tema, reducedMotion: "reduce" });
      const p = await ctx.newPage();
      p.setDefaultTimeout(15000);
      p.on("pageerror", (e) => out.errores.push(e.message));
      await p.goto(base);
      await p.fill('input[name="usuario"]', "ana");
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
      await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
      const ver = async (grafico) => {
        const g = p.locator(`.pa[data-grafico="${grafico}"]:visible`).last();
        await g.locator(".pa-svg .pa-etiqueta").first().waitFor();
        await p.waitForTimeout(150);
        const m = await p.evaluate(medir);
        await g.screenshot({ path: `${carpeta}/pareto-${grafico}-${ancho}-${tema}.png` });
        out.vistas[`${grafico}-${ancho}-${tema}`] = m;
        return g;
      };
      const abrir = async () => p.locator(".pa-plegado:visible > summary").first().click();

      await p.evaluate(() => window.SBT.setView("integraciones"));
      await p.click('.in-card[data-id="openrouter"]');
      await abrir();
      const img = await ver("imagen");
      if (tema === "light") {
        // Tocar uno elegible lo pone en el selector; con teclado, igual.
        const sel = p.locator(".in-hoja select.in-modelo");
        await img.locator('.pa-punto[data-id="google/gemini-nano-banana-2.1"]').click();
        const tocado = await sel.inputValue();
        await img.locator('.pa-punto[data-id="meta/muse-image-2"]').focus();
        await p.mouse.move(2, 2);
        await p.keyboard.press("Enter");
        out[`foco-${ancho}`] = await p.evaluate(() => document.activeElement.getAttribute("data-id"));
        out[`elegido-${ancho}`] = [tocado, await sel.inputValue(), await img.locator(".pa-punto.elegido").getAttribute("data-id")];
        out[`ficha-${ancho}`] = await img.locator(".pa-ficha").textContent();
      }
      await p.keyboard.press("Escape");

      await p.evaluate(() => { window.SBAJ.ir("modelos"); window.SBT.setView("ajustes"); });
      await abrir();
      await ver("codigo");
      await ctx.close();
    }
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
