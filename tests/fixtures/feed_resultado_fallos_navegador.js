// Lo que se tuerce: recargar con «Esto no me lo preguntes» a medias, una entrega más nueva y un recordatorio mal escrito.
// node feed_resultado_fallos_navegador.js <playwright> <url> <carpeta de capturas>
const [, , PW, URL] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.addInitScript(() => { window.__sbDeshacerMs = 1500; });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const post = (t) => p.locator(".cj-post", { hasText: t }).first();
  await post("Informe de ventas").waitFor();
  res.malEscrito = await post("Recordatorio raro").locator('[data-resp="hecho"]').count();
  await post("Informe de ventas").locator(".cj-menu-post > summary, .cj-menu-post button").first().click();
  res.menu = await p.locator(".cj-menu-post .cj-bar-b:visible").allInnerTexts();
  await p.keyboard.press("Escape");

  // la primera respuesta llega tarde: hay una entrega más nueva, y lo escrito no se pierde
  let nueva = false;
  await p.route("**/api/bandeja**", async (r) => {
    const real = await r.fetch();
    const j = await real.json();
    if (nueva) for (const x of j.resultados || []) Object.assign(x, { key: `${x.key}+`, entrega: `${x.entrega}+` });
    await r.fulfill({ response: real, json: j });
  });
  await p.route("**/api/resultados/**", (r) => { nueva = true; return r.fulfill({ status: 409, json: { error: "entrega", detalle: "Hay una entrega más nueva" } }); });
  const informe = post("Informe de ventas");
  await informe.locator('[data-resp="rehacer"]').click();
  await informe.locator(".cj-hoja .c-form textarea").fill("Falta el gráfico");
  await informe.locator(".cj-hoja .c-enviar").click();
  const otra = p.locator(".cj-post:not(.sale)", { hasText: "Informe de ventas", has: p.locator(".cj-comentar.con") });
  await otra.first().waitFor({ timeout: 20000 });
  await p.waitForTimeout(500); // la entrega entra arriba del todo: el Feed no contesta durante 400 ms
  await otra.first().locator(".cj-comentar").click();
  res.borrador = await p.locator(".cj-hoja .c-form textarea").evaluateAll((ts) => ts.map((t) => t.value));
  await p.locator(".cj-hoja-x").click();

  // irse con la regla a medias: la regla y la respuesta salen a la vez, sin esperar la una a la otra
  const salen = [];
  p.on("request", (r) => { if (r.method() === "POST") salen.push(new globalThis.URL(r.url()).pathname); });
  await p.evaluate(() => { window.__sbDeshacerMs = 60000; });
  await p.route("**/api/aprendizajes", (r) => (r.request().method() === "POST" ? new Promise(() => {}) : r.continue()));
  await post("botón principal").locator(".cj-menu-post > summary, .cj-menu-post button").first().click();
  await p.locator('[data-accion="regla"]:visible').first().click();
  await p.locator('.cj-hoja [data-resp="no-preguntar"]').click();
  await p.waitForTimeout(500);
  res.antes = salen.filter((u) => /aprendizajes|tareas/.test(u));
  await p.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide")));
  await p.waitForTimeout(1500);
  res.alIrse = salen.filter((u) => /aprendizajes|tareas/.test(u));
  await b.close();
  console.log(JSON.stringify(res));
  process.exit(0);
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
