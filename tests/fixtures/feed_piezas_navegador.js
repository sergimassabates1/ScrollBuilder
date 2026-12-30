// Las piezas del Feed (recordatorios y pulgares) cargan en un navegador real:
// node feed_piezas_navegador.js <playwright> <url> <carpeta de capturas>
// Imprime en la última línea un JSON con lo visto. Datos ficticios de test_web_feed_piezas_navegador.py.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], recordatorio: 0, pulgares: 0, desnivel: null, envia: "", aparta: "", guardado: null, hoja: null };

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  p.on("console", (m) => { if (m.type() === "error" && !/401/.test(m.text())) res.errores.push(m.text()); });
  await p.addInitScript(() => { window.__sbDeshacerMs = 3000; }); // la ventana de «Deshacer», corta: el envío sale al acabar
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const espera = (sel) => p.waitForSelector(sel, { timeout: 15000, state: "attached" }).catch(() => null);
  await espera(".cj-post");
  // la barra sencilla se pone un instante después de la primera carta: se le da margen
  await p.waitForSelector(".app.simple", { timeout: 3000 }).catch(() => null);
  res.sencilla = (await p.locator(".app.simple").count()) > 0;
  const recordatorio = p.locator(".cj-post", { hasText: "Renovar el dominio" });
  if (await espera('.cj-post:has-text("Renovar el dominio")')) {
    await recordatorio.first().scrollIntoViewIfNeeded();
    await p.screenshot({ path: `${OUT}/feed-recordatorio.png` });
  }
  res.recordatorio = await recordatorio.count();
  if (await espera("button[data-voto]")) {
    await p.locator("button[data-voto]").first().scrollIntoViewIfNeeded();
    await p.screenshot({ path: `${OUT}/feed-pulgares.png` });
  }
  res.pulgares = await p.locator(".cj-post button[data-voto]").count();
  // con «No me gusta» puesto, el botón que cierra dice que envía
  await p.locator('.cj-post button[data-voto="dislike"]').first().click();
  res.campos = await p.locator(".cj-post textarea").count(); // sin tocar el bocadillo no hay dónde escribir
  // el bocadillo abre el cuadro del chat; la ✕ lo cierra y lo escrito se queda
  const aviso = p.locator(".cj-post", { has: p.locator("button[data-voto]") });
  await aviso.locator(".cj-comentar").click();
  await p.locator(".cj-hoja .c-form textarea").fill("Falta el menú");
  await p.waitForTimeout(250);
  res.cuadro = await p.$eval(".cj-hoja", (el) => ({
    enviar: !!el.querySelector(".c-enviar"), cabe: el.getBoundingClientRect().right <= innerWidth && el.getBoundingClientRect().bottom <= innerHeight + 1,
    equis: Math.min(el.querySelector(".cj-hoja-x").offsetWidth, el.querySelector(".cj-hoja-x").offsetHeight),
  }));
  await p.screenshot({ path: `${OUT}/feed-comentar.png` });
  await p.locator(".cj-hoja-x").click();
  res.cerrada = await p.locator(".cj-hoja").count();
  res.envia = await aviso.locator('button[data-resp="visto"]').textContent();
  // «Más tarde»: el nombre y la hora van en la misma línea
  await recordatorio.first().locator(".cj-menu-b").click();
  await recordatorio.first().locator(".cj-bar-b", { hasText: "Más tarde" }).click();
  await espera(".cj-hoja .cj-horas small");
  res.desnivel = await p.$$eval(".cj-hoja .cj-horas .cj-r", (bs) => Math.max(...bs.map((x) => {
    const [n, h] = ["b", "small"].map((s) => x.querySelector(s).getBoundingClientRect());
    return Math.abs(n.top + n.height / 2 - h.top - h.height / 2);
  })));
  await p.locator(".cj-hoja .cj-r.sec").click();
  // en escritorio la hoja queda centrada con su post, no corrida hacia un lado
  await p.setViewportSize({ width: 1280, height: 800 });
  await recordatorio.first().locator(".cj-menu-b").click();
  await recordatorio.first().locator(".cj-bar-b", { hasText: "Más tarde" }).click();
  await espera(".cj-hoja .cj-horas small");
  await p.screenshot({ path: `${OUT}/feed-tarde-1280.png` });
  res.hoja = await p.$eval(".cj-hoja", (el) => {
    const [a, c] = [el, el.closest(".cj-post")].map((x) => x.getBoundingClientRect());
    return Math.abs(a.left + a.width / 2 - c.left - c.width / 2);
  });
  await p.locator(".cj-hoja .cj-r.sec").click();
  // «No me importa» con un comentario escrito: lo guarda y lo dice (se envía al pasar los segundos de «Deshacer»)
  const envio = p.waitForRequest((r) => r.url().endsWith("/api/valoraciones") && r.method() === "POST", { timeout: 20000 }).catch(() => null);
  await aviso.locator(".cj-menu-b").click();
  await aviso.locator('.cj-menu-l button[data-resp="nomeimporta"]').click();
  res.aparta = await p.locator(".cj-undo:visible").first().getAttribute("aria-label");
  await p.screenshot({ path: `${OUT}/feed-apartada.png` });
  const r = await envio;
  if (r) { await r.response(); res.guardado = r.postDataJSON(); }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
