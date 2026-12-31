// Un envío que espera a que se renueve la suscripción no suma al número, tampoco al recargar fuera del Feed.
const [, , PW, URL_, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  const p = await ctx.newPage(); p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.addInitScript(() => { window.__icono = []; navigator.setAppBadge = async (n) => { window.__icono.push(n); }; navigator.clearAppBadge = async () => { window.__icono.push(0); }; });
  await p.goto(URL_);
  await p.fill("input[name=usuario]", "ana"); await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const listo = () => p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  const foto = async () => ({ vista: await p.evaluate(() => SBT.vista()), titulo: await p.title(), icono: await p.evaluate(() => window.__icono.at(-1)), barra: await p.evaluate(() => (document.querySelector('.bb-i[data-view="cartas"] .bb-cnt') || {}).textContent || ""), visto: await p.evaluate(async () => { const x = await (await fetch("/api/bandeja")).json(); return [x.feed_visto, (x.al_renovar||[]).map((c) => [c.key, c.espera])]; }) });
  await listo(); await p.evaluate(() => SBT.setView("cartas"));
  await p.locator(".cj-post").first().waitFor(); await p.mouse.move(50, 300); await p.waitForTimeout(2500);
  res.enFeed = await foto();
  await p.evaluate(() => SBT.setView("chat")); await p.waitForTimeout(1500);
  res.enChat = await foto();
  await p.reload(); await listo(); await p.waitForTimeout(2500);
  res.recargado = await foto();
  await p.screenshot({ path: `${OUT}/aviso-espera.png` });
  await b.close(); console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
