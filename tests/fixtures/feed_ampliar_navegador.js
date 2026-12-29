// El icono de ampliar del Feed: se toca en su centro, con el dedo y con el ratón, y se vuelve con atrás.
// Uso: node feed_ampliar_navegador.js <playwright> <url> <carpeta de capturas>. Última línea: JSON.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const res = { errores: [] };
  for (const ancho of [390, 1280]) {
    const movil = ancho < 760;
    const ctx = await b.newContext({ viewport: { width: ancho, height: 844 }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" });
    const p = await ctx.newPage();
    // (el bloqueo del service worker de Playwright también salta dentro del HTML aislado: no es de la app)
    p.on("pageerror", (e) => { if (!/serviceWorker/.test(e.message)) res.errores.push(e.message); });
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector(".cj-post .cj-ampliar", { state: "attached" });
    const vistos = (res[ancho] = {});
    for (const clase of ["html", "pdf", "video", "imagen", "mini", "accion"]) {
      const post = p.locator(".cj-post", { hasText: `Mira ${clase}` });
      await post.scrollIntoViewIfNeeded();
      await p.waitForTimeout(400);
      if (clase === "accion") { await post.locator(".cj-post-mas").click({ timeout: 3000 }); await p.waitForTimeout(400); await post.locator(".cj-portada").scrollIntoViewIfNeeded(); }
      const icono = post.locator(".cj-ampliar");
      const r = await icono.boundingBox(), f = await post.locator(".cj-portada").boundingBox();
      const dentro = r.x >= f.x && r.y >= f.y && r.x + r.width <= f.x + f.width && r.y + r.height <= f.y + f.height;
      await p.screenshot({ path: `${OUT}/ampliar-${ancho}-${clase}.png` });
      await p[movil ? "touchscreen" : "mouse"][movil ? "tap" : "click"](r.x + r.width / 2, r.y + r.height / 2);
      const abre = await p.waitForSelector(".vis-full", { timeout: 3000 }).then(() => p.getAttribute(".vis-full-cuerpo", "data-clase")).catch(() => null);
      await p.waitForTimeout(500);
      const llena = !!abre && await p.$eval(".vis-full", (el) => { const c = el.getBoundingClientRect(); return c.width === innerWidth && c.height === innerHeight; });
      await p.screenshot({ path: `${OUT}/ampliar-${ancho}-${clase}-abierto.png` });
      if (abre) await p.goBack();
      await p.waitForTimeout(400);
      vistos[clase] = { dentro, abre, llena, cierra: await p.locator(".vis-full").count() === 0 && await post.isVisible() };
    }
    // Un HTML dice que lo es y se abre tocándolo en cualquier parte; dentro, la firma va debajo del contenido.
    const post = p.locator(".cj-post", { hasText: "Mira html" }), hoja = post.locator(".cj-portada");
    await hoja.scrollIntoViewIfNeeded();
    vistos.pildora = await post.locator(".vis-html").innerText();
    const c = await hoja.boundingBox();
    await p[movil ? "touchscreen" : "mouse"][movil ? "tap" : "click"](c.x + 40, c.y + c.height / 3);
    const doc = p.frameLocator(".vis-full iframe"), firma = doc.locator("sb-firma");
    await firma.scrollIntoViewIfNeeded();
    vistos.firma = await firma.locator("span").innerText();
    vistos.debajo = (await firma.boundingBox()).y >= await doc.locator("p").last().evaluate((el) => el.getBoundingClientRect().bottom);
    await p.screenshot({ path: `${OUT}/ampliar-${ancho}-firma.png` });
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
