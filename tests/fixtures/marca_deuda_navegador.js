// La marca en el navegador, fuera del recorrido: lo que sale de una carpeta empezada se dice antes de pulsar, y un logo que
// se dejó de pedir se avisa al abrir y se reintenta en Ajustes. node marca_deuda_navegador.js <playwright> <url> <capturas>
// <ancho> <tema> <idioma>. Última línea: JSON.
const [, , PW, URL, OUT, ANCHO, TEMA, IDIOMA] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const movil = +ANCHO < 761, es = IDIOMA === "es";
  const ctx = await b.newContext({ viewport: { width: +ANCHO, height: movil ? 667 : 800 }, hasTouch: movil, isMobile: movil, colorScheme: TEMA, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(30000);
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  const foto = async (n) => { await p.waitForTimeout(400); await p.screenshot({ path: `${OUT}/${n}-${ANCHO}-${TEMA}-${IDIOMA}.png` }); };
  await p.addInitScript(() => { localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); if (!localStorage.getItem("cerrada")) localStorage.setItem("sb.pn.abierta", "1"); });
  await p.goto(URL);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('.pn[data-paso="2"] .pn-sale');
  out.sale = await p.locator(".pn-sale").innerText();
  await p.locator("#aviso", { hasText: "Faro" }).waitFor({ state: "attached" });
  out.aviso = await p.locator("#aviso").textContent();
  await foto("2-empezado");

  await p.evaluate(() => { localStorage.setItem("cerrada", "1"); localStorage.removeItem("sb.pn.abierta"); });
  await p.reload();
  await p.waitForSelector("html[data-sb-listo]");
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.locator(".pp-tab", { hasText: "Faro" }).click();
  const falta = p.locator(".pp-sin-marca");
  await falta.scrollIntoViewIfNeeded();
  out.falta = await falta.innerText();
  out.alto = Math.round((await falta.locator("button").boundingBox()).height);
  await foto("ajustes-sin-logo");
  await falta.locator("button", { hasText: es ? "Reintentar" : "Retry" }).click();
  await p.locator(".pp-ide-logo").waitFor();
  out.despues = await p.locator(".pp-sin-marca").count();
  await foto("ajustes-con-logo");
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
