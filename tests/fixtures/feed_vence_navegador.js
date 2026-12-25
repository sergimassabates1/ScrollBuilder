// La línea de una carta que vence sola se ve sin tocar, en un móvil grande y en uno pequeño:
// node feed_vence_navegador.js <playwright> <url> <carpeta de capturas>
// Imprime en la última línea un JSON con lo visto. Datos ficticios de test_web_feed_piezas_navegador.py.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], vistas: [] };

(async () => {
  const b = await chromium.launch();
  for (const [width, height] of [[390, 844], [375, 667]]) {
    const ctx = await b.newContext({ viewport: { width, height }, hasTouch: true, isMobile: true, deviceScaleFactor: 2, serviceWorkers: "block" });
    const p = await ctx.newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector(".cj-post .cj-vence", { timeout: 15000, state: "attached" }).catch(() => null);
    await p.waitForTimeout(600); // el ajuste de alturas de los posts
    res.vistas.push(await p.$$eval(".cj-post", (posts) => posts.map((el) => {
      const linea = el.querySelector(".cj-vence"), resp = el.querySelector(".cj-resp");
      return {
        lineas: [...el.querySelectorAll(".cj-vence")].map((x) => x.textContent),
        encima: !!linea && linea.getBoundingClientRect().height > 0 && linea.getBoundingClientRect().bottom <= resp.getBoundingClientRect().top + 1,
        alto: Math.round(el.getBoundingClientRect().height),
        pantalla: innerHeight,
        repetida: (el.querySelector(".cj-post-detalle") || el).textContent.includes("No pasa nada"),
      };
    })));
    await p.screenshot({ path: `${OUT}/feed-vence-${width}.png` });
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
