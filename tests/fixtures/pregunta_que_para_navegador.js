// La pregunta que tiene parado un proyecto: node pregunta_que_para_navegador.js <playwright> <url> <capturas> <idioma|baja>
// Última línea: JSON con lo visto. Datos ficticios de test_web_pregunta_que_para_navegador.py.
const [, , PW, URL, OUT, IDIOMA] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };
const POST = ".cj-post:not(.sale)";

// El proyecto parado arranca y su pregunta baja: mientras se escribe en otra, y justo antes de un toque.
async function baja(b) {
  const entrar = async (height = 667) => {
    const p = await (await b.newContext({ viewport: { width: 375, height }, hasTouch: true, isMobile: true, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector(".cj-post-para", { timeout: 20000 });
    await p.waitForTimeout(800);
    return p;
  };
  const orden = (p) => p.locator(POST).evaluateAll((l) => l.map((e) => e.dataset.key));
  const marcha = (p, si) => p.request.get(`${URL.replace(/\/$/, "")}/api/prueba/marcha/${si}`);
  const uno = await entrar();
  await uno.locator(`${POST}[data-key="c:t-s2"] .cj-comentar`).click();
  const caja = uno.locator(".cj-hoja textarea");
  await caja.pressSequentially("Hola, ");
  await marcha(uno, "si");
  await uno.waitForFunction(() => !document.querySelector(".cj-post-para"), null, { timeout: 20000 });
  await uno.keyboard.type("sigo");
  res.escribiendo = { foco: await caja.evaluate((t) => document.activeElement === t), texto: await caja.inputValue(), orden: await orden(uno) };
  await marcha(uno, "no");
  const dos = await entrar();
  const llega = dos.evaluate((sel) => new Promise((ok) => {
    const o = new MutationObserver(() => {
      if (document.querySelector(sel).dataset.key !== "c:t-s2") return;
      o.disconnect();
      setTimeout(() => { document.querySelector(`${sel} .cj-resp button`).click(); ok(); }, 60);
    });
    o.observe(document.querySelector(".cj-feed-lista"), { childList: true, subtree: true });
  }), POST);
  await marcha(dos, "si");
  await llega;
  await dos.waitForTimeout(800);
  res.toque = await orden(dos);
  // Con la parada fija arriba, una pregunta nueva se cuela en segundo lugar: el toque que iba a la que estaba ahí no la contesta.
  await marcha(dos, "no");
  // Con el Feed algo bajado pasa igual: sujetar lo que se lee no sujeta a la de debajo.
  const tres = await entrar(420);
  res.bajado = await tres.evaluate(() => { const c = document.querySelector("#content"); c.scrollTop = 40; return c.scrollTop; });
  await tres.waitForTimeout(400);
  const cuela = tres.evaluate((sel) => new Promise((ok) => {
    const o = new MutationObserver(() => {
      const b = document.querySelector(`${sel}[data-key="c:t-s3"] .cj-resp button`);
      if (!b) return;
      o.disconnect();
      setTimeout(() => { b.click(); ok(); }, 60);
    });
    o.observe(document.querySelector(".cj-feed-lista"), { childList: true, subtree: true });
  }), POST);
  await tres.request.get(`${URL.replace(/\/$/, "")}/api/prueba/nueva`);
  await tres.evaluate(() => window.BandejaExt.cargarBandeja());
  await tres.locator(".cj-nuevas").click(); // espera en la píldora hasta que se pide
  await cuela;
  await tres.waitForTimeout(800);
  res.colada = await orden(tres);
}

(async () => {
  const b = await chromium.launch();
  if (IDIOMA === "baja") {
    await baja(b);
    await b.close();
    console.log(JSON.stringify(res));
    return;
  }
  for (const [ancho, alto] of [[375, 667], [1280, 800]]) {
    const movil = ancho < 1000;
    const p = await (await b.newContext({ viewport: { width: ancho, height: alto }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector(POST, { timeout: 20000 });
    await p.waitForSelector(".cj-post-para", { timeout: 20000 });
    await p.waitForTimeout(600);
    const ver = () => p.locator(POST).evaluateAll((l) => l.map((e) => [e.dataset.key, (e.querySelector(".cj-post-para") || {}).textContent || ""]));
    res[`antes_${ancho}`] = await ver();
    res[`dentro_${ancho}`] = await p.locator(".cj-post-para").first().evaluate((e) => {
      const r = e.getBoundingClientRect(), t = e.parentElement.querySelector(".cj-post-titulo").getBoundingClientRect();
      return r.top >= 0 && r.bottom <= innerHeight && Math.abs(r.left - t.left) < 1;
    });
    await p.screenshot({ path: `${OUT}/para-${IDIOMA}-${ancho}.png` });
  }
  // Se contesta en el ordenador (lo último abierto): la frase se va con la pregunta, sin esperar a que acabe «Deshacer».
  const p = b.contexts()[1].pages()[0];
  await p.locator(`${POST}[data-key="c:t-s1"] .cj-resp button`).first().click();
  await p.waitForFunction(() => !document.querySelector(".cj-post:not(.sale) .cj-post-para"), null, { timeout: 20000 });
  res.despues = await p.locator(POST).evaluateAll((l) => l.map((e) => e.dataset.key));
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
