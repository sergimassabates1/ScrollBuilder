// La regla marcada en un grupo no se pierde si llega otra pregunta, y Escape devuelve el foco al «⋯».
// node feed_regla_grupo_navegador.js <playwright> <url> <carpeta de capturas>
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.addInitScript(() => { window.__sbDeshacerMs = 1000; });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const grupo = p.locator(".cj-post.cj-grupo").first();
  await grupo.waitFor();
  const menu = grupo.locator(".cj-menu-post .cj-menu-b");
  const abrir = async () => { await menu.click(); await p.locator('[data-accion="regla"]:visible').first().click(); await p.locator(".cj-hoja").waitFor(); };
  await abrir();
  await p.keyboard.press("Escape");
  await p.waitForTimeout(300);
  res.foco = await p.evaluate(() => !!document.activeElement && document.activeElement.classList.contains("cj-menu-b"));
  await abrir();
  await p.locator(".cj-hoja .cj-r.sec").click();
  await p.waitForTimeout(300);
  res.atras = await p.evaluate(() => !!document.activeElement && document.activeElement.classList.contains("cj-menu-b"));
  await abrir();
  await p.locator('.cj-hoja [data-resp="no-preguntar"]').click();
  await p.screenshot({ path: `${OUT}/regla-grupo.png` });
  // llega otra pregunta de la misma conversación antes de enviar
  require("fs").writeFileSync(`${OUT}/marcada`, "1");
  await p.waitForFunction(() => document.querySelector(".cj-post.cj-grupo")?.dataset.n === "3", null, { timeout: 30000 });
  const envio = p.waitForResponse((r) => r.url().endsWith("/api/aprendizajes") && r.request().method() === "POST", { timeout: 15000 }).catch(() => null);
  await p.locator(".cj-post.cj-grupo .cj-enviar").first().click();
  const r = await envio;
  res.regla = r ? r.status() : 0;
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
