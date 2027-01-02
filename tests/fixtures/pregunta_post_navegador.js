// Las preguntas del hilo, con el formato de post del Feed.
// Uso: node pregunta_post_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark" })).newPage();
  const out = { errores: [], desborda: {} };
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.route("**/api/sesiones/sa/mensajes", async (r) => {
    out.enviado = r.request().postDataJSON();
    await r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ run: { id: "r-nuevo", data: { status: "done", prompt: "", createdAt: "2026-01-01T10:09:00.000Z" } } }) });
  });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  await p.evaluate(() => window.BandejaExt.abrirSesion("sa"));
  await p.waitForFunction(() => document.querySelectorAll(".turno .pq").length === 5);
  await p.evaluate(() => document.fonts.ready);
  // El tipo de cada una, sin depender de si está pendiente.
  Object.assign(out, await p.evaluate(() => ({
    posts: [...document.querySelectorAll(".turno .pq")].map((x) => x.classList.contains("pq-post") && !!x.querySelector(".pq-post-cab")),
    antiguo: document.querySelectorAll(".turno :is(.pq-ctx, .pq-barra)").length,
    tipos: [...document.querySelectorAll(".turno .pq-post-tipo")].map((x) => x.textContent),
  })));
  const post = (n) => p.locator(".turno .pq").nth(n);
  out.texto = await post(1).locator(".pq-post-texto").textContent();
  const det = post(1).locator(".pz-tabla");
  out.detalle = [await det.isVisible()];
  await post(1).locator(".pz-texto > .pz-mas").click(); // al final del porqué
  out.detalle.push(await det.isVisible());
  out.pildoras = await post(4).locator(".pildoras .pq-lbl").allTextContents();
  await post(0).locator(".pq-op").first().click({ timeout: 1000 }).catch(() => null); // desactivada: no hay clic que esperar
  for (const tema of ["dark", "light"]) {
    await p.emulateMedia({ colorScheme: tema });
    for (const w of [390, 1280]) {
      await p.setViewportSize({ width: w, height: 844 });
      await p.waitForTimeout(300);
      out.desborda[w] = await p.evaluate(() => [...document.querySelectorAll(".turno .pq")].filter((x) => x.scrollWidth > x.clientWidth + 1).map((x) => x.textContent.slice(0, 30)));
      for (let n = 0; n < 5; n++) await post(n).screenshot({ path: `${carpeta}/post-${tema}-${w}-${n}.png` });
    }
  }
  await p.emulateMedia({ colorScheme: "dark" });
  await p.setViewportSize({ width: 390, height: 844 });
  const enviar = post(4).locator(".pq-acts .btn.pri");
  out.comentar = await post(4).locator(".pq-otra-op").isVisible();
  out.enviar = [await enviar.isVisible()];
  await post(4).locator(".pq-op").first().click();
  out.enviar.push(await enviar.isVisible());
  await p.waitForTimeout(300);
  out.enviarALaVista = await enviar.evaluate((x) => { const r = x.getBoundingClientRect(), c = document.querySelector(".c-turnos").getBoundingClientRect(); return r.top >= c.top && r.bottom <= c.bottom + 1; });
  await p.screenshot({ path: `${carpeta}/post-chat.png` });
  await enviar.click();
  await p.waitForFunction(() => [...document.querySelectorAll(".turno .pq")][4].dataset.estado !== "pendiente");
  out.respondida = await post(4).getAttribute("data-estado");
  await post(4).screenshot({ path: `${carpeta}/post-respondida.png` });
  await p.evaluate(() => window.BandejaExt.abrirSesion("sb"));
  await p.waitForFunction(() => document.querySelectorAll(".turno .pq").length === 1);
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/post-abierta.png` });
  await post(0).locator(".pq-op").first().click();
  out.abierta = await post(0).evaluate((x) => ({ letras: [...x.querySelectorAll(".pq-letra")].map((l) => l.textContent), equipo: !!x.querySelector(".pq-tu").offsetParent, elegida: [...x.querySelectorAll(".pq-ops input")].map((i) => i.checked) }));
  const nota = post(0).locator(".pq-nota");
  await nota.fill("sin prisa");
  out.nota = [await nota.isVisible()];
  await p.setViewportSize({ width: 390, height: 500 });
  await p.waitForTimeout(200);
  out.salto = await p.evaluate(async () => {
    const c = document.querySelector(".c-turnos"), n = document.querySelector(".turno .pq-nota");
    n.focus(); c.dispatchEvent(new Event("wheel")); c.scrollTop = 0;
    const y = c.scrollTop;
    n.dispatchEvent(new Event("change", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 200));
    return c.scrollTop - y;
  });
  await p.setViewportSize({ width: 390, height: 844 });
  await post(0).locator(".pq-tu").click();
  out.nota.push(await nota.isVisible());
  await p.screenshot({ path: `${carpeta}/post-equipo.png` });
  await p.evaluate(() => window.BandejaExt.abrirSesion("sc"));
  await p.waitForSelector(".turno .pq .pildoras");
  out.sino = await post(0).evaluate((x) => { const t = x.querySelector(".pq-tu"); return { pildoras: x.querySelectorAll(".pildoras .pq-op").length, equipo: !!(t && t.offsetParent), alto: !!t && t.getBoundingClientRect().height >= 44 }; });
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
