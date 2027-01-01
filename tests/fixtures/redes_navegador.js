// Conectar X y publicar desde un plugin. Uso: node … <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { unaVez } = require("./rutas");
const [base, carpeta] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: "light", reducedMotion: "reduce" });
  const p = await ctx.newPage();
  const out = { errores: [], desborda: [] };
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  p.on("console", (m) => { if (/Content Security Policy/.test(m.text())) out.errores.push(m.text()); });
  p.on("dialog", (d) => { out.errores.push("dialog"); d.dismiss(); });
  // X: la persona acepta y vuelve con un código.
  await ctx.route("https://x.com/i/oauth2/authorize**", (r) => {
    const q = new URL(r.request().url()).searchParams;
    out.enviadaX = q.get("redirect_uri");
    r.fulfill({ status: 302, headers: { location: `${q.get("redirect_uri")}?state=${q.get("state")}&code=abc` } });
  });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("p-pub"));
  const f = p.frameLocator('iframe[src*="/pub/"]');
  const dicho = async () => { await f.locator("#r").filter({ hasText: "{" }).waitFor(); const t = await f.locator("#r").textContent(); await f.locator("#r").evaluate((e) => { e.textContent = ""; }); return t; };
  const foto = async (n) => {
    for (const [w, h] of [[1280, 800], [390, 844]]) {
      await p.setViewportSize({ width: w, height: h });
      await p.waitForTimeout(150);
      await p.screenshot({ path: `${carpeta}/${n}-${w}.png` });
    }
    out.desborda.push(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1 || document.querySelector(".rd-cuerpo").scrollWidth > document.querySelector(".rd-cuerpo").clientWidth + 1));
    await p.setViewportSize({ width: 1280, height: 800 });
  };
  // Alta guiada, y el permiso en otra pestaña.
  await f.locator("#con").click();
  await p.locator(".rd-pasos").waitFor();
  out.vuelta = await p.locator(".rd-copia code").textContent();
  await foto("redes-alta");
  await p.getByLabel("Client ID").fill("cliente-1");
  await p.getByLabel("Client Secret").fill("secreto-de-la-app-1234");
  const [nueva] = await Promise.all([ctx.waitForEvent("page"), p.locator(".rd-acts .btn.pri").click()]);
  await nueva.getByText("@marca").waitFor();
  await nueva.screenshot({ path: `${carpeta}/redes-vuelta.png` });
  await nueva.close();
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await p.locator(".rd-cuentas").waitFor();
  out.guardada = await p.locator(".rd-vuelta code").textContent();
  await foto("redes-conectada");
  await p.keyboard.press("Escape");
  out.conectada = await dicho();
  await p.waitForTimeout(1100);
  await f.locator("body").evaluate(() => window.otra());
  out.sinDeclarar = await dicho();
  // Se ve lo que va a salir, y se puede cancelar.
  await f.locator("#pub").click();
  await p.locator(".rd-pie .btn.pri").waitFor();
  out.recien = await p.locator(".rd-pie .btn.pri").isDisabled();
  out.texto = await p.locator(".rd-texto").textContent();
  await p.locator(".rd-medio img").waitFor();
  await p.locator(".rd-pie .btn.pri:enabled").waitFor();
  await foto("redes-publicar");
  await p.locator(".rd-pie .btn").first().click();
  out.cancelado = await dicho();
  await f.locator("body").evaluate(() => window.seguidas());
  out.seguida = await dicho();
  await p.waitForTimeout(1100);
  await f.locator("#pub").click();
  // La orden llega, pero la respuesta se pierde en el túnel: no se dice que no salió.
  await unaVez(p, "**/redes/publicar?*", async (r) => { await r.fetch(); await r.fulfill({ status: 502, body: "Bad gateway" }); });
  await p.locator(".rd-pie .btn.pri:enabled").dblclick();
  await p.getByText("Volver a mirar").waitFor();
  out.corte = await p.locator(".rd-res").textContent();
  await p.getByText("Volver a mirar").click();
  await p.getByText("Publicado.").waitFor();
  await foto("redes-publicado");
  await p.keyboard.press("Escape");
  out.publicado = await dicho();
  await p.waitForTimeout(1100);
  await f.locator("#pub").click();
  await p.locator(".rd-pie a").waitFor();
  out.repetida = await p.locator(".rd-res").textContent();
  await p.keyboard.press("Escape");
  await dicho();
  await p.evaluate(() => window.SBT.setView("integraciones"));
  await p.locator('.in-card[data-id="x"]').waitFor();
  out.integraciones = await p.locator('.in-card[data-id="x"]').textContent();
  await p.locator('.in-card[data-id="x"]').click();
  await p.locator(".rd-cuentas").waitFor();
  await foto("redes-integraciones");
  await p.keyboard.press("Escape");
  // LinkedIn: las claves se guardan y la red no devuelve a la persona (como el primer intento real).
  await ctx.route("https://www.linkedin.com/oauth/v2/authorization**", (r) => {
    out.enviadaLinkedIn = new URL(r.request().url()).searchParams.get("redirect_uri");
    r.fulfill({ status: 200, contentType: "text/html", body: "<p>sin vuelta</p>" });
  });
  await p.evaluate(() => { window.SBRedes.conectar("linkedin"); });
  await p.locator(".rd-pasos").waitFor();
  await p.getByLabel("Client ID").fill("cliente-li");
  await p.getByLabel("Client Secret").fill("secreto-de-la-app-5678");
  const [sinVuelta] = await Promise.all([ctx.waitForEvent("page"), p.locator(".rd-acts .btn.pri").click()]);
  await sinVuelta.getByText("sin vuelta").waitFor();
  await sinVuelta.close();
  await p.getByText("Falta dar permiso").waitFor();
  out.guardadaLinkedIn = await p.locator(".rd-vuelta code").textContent();
  await foto("redes-sin-cuenta");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
