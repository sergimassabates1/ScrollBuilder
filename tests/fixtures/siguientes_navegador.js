// Los siguientes objetivos: la carta llega al Feed, se elige uno, se deshace, se dice otro con palabras propias y se apaga en
// Ajustes. Uso: node siguientes_navegador.js <playwright> <url> <capturas> <idioma> <ancho>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma, ancho] = process.argv.slice(3, 7);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: ancho === "390" ? 844 : 900 }, serviceWorkers: "block" });
  await ctx.addInitScript(() => { window.__sbDeshacerMs = 300; });
  const p = await ctx.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const foto = (n) => p.screenshot({ path: `${carpeta}/siguientes-${n}-${idioma}-${ancho}.png` });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  const irA = (v) => p.evaluate((x) => window.BandejaExt.irA(x), v);
  await irA("cartas");
  const post = p.locator('.cj-post[data-tipo="siguiente"]');
  await post.waitFor({ timeout: 15000 });
  await p.waitForTimeout(600); // el ajuste de alturas de los posts
  await foto("carta");
  const texto = await post.innerText();
  const desbordaba = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  const espera = (r) => p.waitForResponse((x) => x.url().endsWith(`/api/siguientes/${r}`), { timeout: 30000 });
  let r = espera("responder");
  await post.locator(".cj-op").nth(1).click();
  await foto("elegido");
  const elegir = (await r).status();
  r = espera("deshacer");
  await p.locator(".cj-undo:visible").first().click();
  const deshacer = (await r).status();
  await post.waitFor({ timeout: 15000 });
  await p.waitForTimeout(800);
  await post.locator(".sig-pie .cj-r").first().click();
  await post.locator("textarea").fill("Abrir en Italia");
  await p.waitForTimeout(400);
  await foto("otro");
  r = espera("responder");
  await post.locator(".c-enviar").click();
  const otro = (await r).status();
  await irA("ajustes");
  const sig = p.locator(".pm.sig");
  await sig.scrollIntoViewIfNeeded();
  await sig.screenshot({ path: `${carpeta}/siguientes-ajustes-${idioma}-${ancho}.png` });
  await sig.getByRole("switch").click();
  await sig.locator('[role="switch"][aria-checked="false"]').waitFor({ timeout: 10000 });
  await b.close();
  console.log(JSON.stringify({ errores, desbordaba, elegir, deshacer, otro, texto }));
})();
