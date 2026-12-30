// El Feed, con lo más nuevo arriba: node feed_orden_navegador.js <playwright> <url> <carpeta de capturas>
// Última línea: JSON con lo visto. Datos ficticios de test_web_feed_orden_navegador.py.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };
const POST = ".cj-post:not(.sale)";

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  // Safari no sujeta lo que se lee cuando entra algo encima: aquí tampoco.
  await p.addInitScript(() => document.addEventListener("DOMContentLoaded", () => { const s = document.createElement("style"); s.textContent = "* { overflow-anchor: none !important; }"; document.head.append(s); }));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector(POST, { timeout: 15000 });
  await p.waitForTimeout(600);
  const orden = () => p.locator(POST).evaluateAll((l) => l.map((e) => e.dataset.key));
  const top = (key) => p.locator(`${POST}[data-key="${key}"]`).evaluate((e) => e.getBoundingClientRect().top);
  const llega = async (k) => {
    await p.request.get(`${URL.replace(/\/$/, "")}/api/prueba/nueva/${k}`);
    await p.evaluate(() => window.BandejaExt.cargarBandeja());
    await p.waitForTimeout(400);
  };
  res.alAbrir = await orden();
  await p.screenshot({ path: `${OUT}/feed-orden-390.png` });
  // arriba del todo, lo nuevo espera en la píldora y nada se mueve
  const pildora = p.locator(".cj-nuevas");
  const primera = await top("c:t4");
  await llega(5);
  res.espera = await orden();
  res.quieta = (await top("c:t4")) - primera;
  res.una = await pildora.locator("span").last().innerText();
  // leyendo más abajo, tampoco
  await p.$eval("#content", (c) => { c.scrollTop = 700; });
  await p.waitForTimeout(400);
  const leo = await p.evaluate((q) => [...document.querySelectorAll(q)].find((e) => e.getBoundingClientRect().bottom > 120).dataset.key, POST);
  const antes = await top(leo);
  await llega(6);
  res.leyendo = (await top(leo)) - antes;
  res.dos = await pildora.locator("span").last().innerText();
  res.logos = await pildora.locator(".cj-marca").count();
  await p.screenshot({ path: `${OUT}/feed-nuevas-390.png` });
  await p.setViewportSize({ width: 1280, height: 800 });
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${OUT}/feed-nuevas-1280.png` });
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(300);
  // al tocarla entran y la vista sube arriba del todo
  await pildora.click();
  await p.waitForFunction(() => document.querySelector("#content").scrollTop === 0, null, { timeout: 5000 });
  await p.waitForTimeout(500);
  res.arriba = await p.$eval("#content", (c) => c.scrollTop);
  res.seVe = (await top("c:t6")) < 200;
  res.oculta = !(await pildora.isVisible());
  await p.screenshot({ path: `${OUT}/feed-nuevas-tras-390.png` });
  res.final = await orden();
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
