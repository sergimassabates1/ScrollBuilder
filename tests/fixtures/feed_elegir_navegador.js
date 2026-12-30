// Elegir una imagen entre cuatro: una publicación con su carrusel y A, B, C, D; o un comentario.
// node feed_elegir_navegador.js <playwright> <url> <carpeta de capturas>
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], envios: [] };
const COLOR = { a: "#3b6ea5", b: "#a5533b", c: "#3b8f5f", d: "#7a5ea8", e: "#54606b", f: "#8a6d2f", 8: "#a03b5c", 9: "#2f7f8a" };

(async () => {
  const b = await chromium.launch();
  const entrar = async (opciones) => {
    const ctx = await b.newContext({ serviceWorkers: "block", ...opciones });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    p.on("request", (r) => { if (r.method() === "POST" && /\/mensajes$/.test(r.url())) res.envios.push(r.postDataJSON()); });
    await p.route("**/api/visuales/*", (r) => {
      const x = r.request().url().split("/").pop()[0];
      return r.fulfill({ contentType: "image/svg+xml", body: `<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="700"><rect width="1000" height="700" fill="#f4f1ea"/><circle cx="500" cy="300" r="170" fill="${COLOR[x] || "#888"}"/><text x="500" y="590" font-size="90" fill="${COLOR[x] || "#888"}" text-anchor="middle" font-family="sans-serif">La Tienda</text></svg>` });
    });
    await p.addInitScript(() => { window.__sbDeshacerMs = 400; });
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    return p;
  };
  const titulos = (p) => p.locator(".cj-post:not(.sale) .cj-post-titulo").allTextContents();
  const post = (p, t) => p.locator(".cj-post", { has: p.locator(".cj-post-titulo", { hasText: t }) });

  const m = await entrar({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  res.titulos = await titulos(m);
  const logo = post(m, "Logo de la tienda");
  await logo.scrollIntoViewIfNeeded();
  await logo.locator(".carr-diapo img").first().waitFor();
  res.carrusel = await logo.locator(".carr-diapo .vis-sello").allTextContents();
  res.botones = await logo.locator(".cj-resp [data-n]").evaluateAll((bs) => bs.map((x) => x.textContent.trim()[0]));
  res.enUnaFila = await logo.locator(".cj-resp [data-n]").evaluateAll((bs) => { const r = bs.map((x) => x.getBoundingClientRect()); return r.every((x) => x.top === r[0].top && x.height >= 44 && x.width >= 44); });
  res.pulgares = [await logo.locator("[data-voto]").count(), await post(m, "La portada nueva").locator("[data-voto]").count()];
  await logo.evaluate((x) => x.scrollIntoView({ block: "center" }));
  await m.waitForTimeout(400);
  await m.screenshot({ path: `${OUT}/elegir-movil.png` });

  const p = await entrar({ viewport: { width: 1280, height: 900 } });
  const grande = post(p, "Logo de la tienda");
  await grande.evaluate((x) => x.scrollIntoView({ block: "center" }));
  await p.waitForTimeout(400);
  await p.screenshot({ path: `${OUT}/elegir-pc.png` });
  await grande.locator(".cj-portada-abrir").first().click();
  await p.locator(".vis-full").waitFor();
  res.ampliada = [];
  for (let k = 0; k < 4; k++) {
    await p.waitForFunction((n) => document.querySelector(".vis-cuenta").textContent.startsWith(`${n} `), k + 1);
    res.ampliada.push(await p.locator(".vis-opcion").textContent());
    if (k < 3) await p.keyboard.press("ArrowRight");
  }
  await p.keyboard.press("Escape");

  const enviado = () => m.waitForResponse((r) => r.url().endsWith("/mensajes"));
  let sale = enviado();
  await logo.locator('[data-resp="op2"]').click();
  await sale;
  await m.waitForTimeout(500);
  res.quedan = await titulos(m);
  await m.screenshot({ path: `${OUT}/elegir-movil-despues.png` });
  const cartel = post(m, "Cartel");
  await cartel.locator(".cj-comentar, [data-accion=comentar]").first().click();
  await m.locator(".cj-ta").fill("El segundo, pero en verde");
  sale = enviado();
  await m.locator(".cj-hoja .c-enviar").click();
  await sale;
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
