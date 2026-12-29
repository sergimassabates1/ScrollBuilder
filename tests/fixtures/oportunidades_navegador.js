// Las «Oportunidades»: se busca desde Ajustes, llegan las cartas al Feed, una se prueba y se deshace, otra se
// descarta. Uso: node oportunidades_navegador.js <playwright> <url> <capturas> <idioma> <ancho>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma, ancho] = process.argv.slice(3, 7);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: ancho === "390" ? 844 : 900 }, serviceWorkers: "block" });
  await ctx.addInitScript(() => { window.__sbDeshacerMs = 300; });
  const p = await ctx.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  const irA = (v) => p.evaluate((x) => window.BandejaExt.irA(x), v);
  const desborda = () => p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  await irA("ajustes");
  const op = p.locator(".op");
  await op.getByRole("button").filter({ hasText: /Buscar ahora|Search now/ }).click();
  await op.locator(".au-txt small").filter({ hasText: /propuestas|suggestions/ }).waitFor({ timeout: 20000 });
  await op.scrollIntoViewIfNeeded();
  await op.screenshot({ path: `${carpeta}/oportunidades-ajustes-${idioma}-${ancho}.png` });
  const ajustes = await op.innerText();
  let desbordaba = await desborda();
  await irA("cartas");
  const posts = p.locator('.cj-post[data-tipo="oportunidad"]');
  await posts.first().waitFor({ timeout: 15000 });
  await p.waitForTimeout(600); // el ajuste de alturas de los posts
  const habia = await posts.count();
  const primera = posts.first();
  const plegada = await primera.innerText();
  const aLaVista = await primera.locator(".cj-post-vista").evaluate((x) => x.scrollHeight <= x.clientHeight + 1 && x.getBoundingClientRect().height > 0).catch(() => false);
  await p.screenshot({ path: `${carpeta}/oportunidades-plegada-${idioma}-${ancho}.png` });
  await primera.locator(".cj-post-mas").click();
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/oportunidades-carta-${idioma}-${ancho}.png` });
  const texto = await primera.innerText();
  desbordaba = desbordaba || (await desborda());
  const respuesta = () => p.waitForResponse((r) => r.url().endsWith("/api/oportunidades/responder"), { timeout: 30000 });
  let puesto = respuesta();
  await primera.locator(".cj-resp .cj-r").first().click(); // hacer la prueba
  const probar = (await puesto).status();
  const deshecho = p.waitForResponse((r) => r.url().endsWith("/api/oportunidades/deshacer"), { timeout: 30000 });
  await p.locator(".cj-undo:visible").first().click();
  const deshacer = (await deshecho).status();
  await p.waitForTimeout(800);
  await posts.first().locator('.cj-post-pie [data-voto="like"]').click(); // valorarla no la contesta: se guarda con la respuesta
  puesto = respuesta();
  await posts.first().locator(".cj-resp .cj-r").nth(1).click(); // no me interesa
  const no = (await puesto).status();
  await irA("ajustes");
  await op.locator("button[aria-label^='Des'], button[aria-label^='Undo']").first().waitFor({ timeout: 15000 });
  await op.screenshot({ path: `${carpeta}/oportunidades-contestadas-${idioma}-${ancho}.png` });
  await b.close();
  console.log(JSON.stringify({ errores, desbordaba, habia, probar, deshacer, no, ajustes, texto, plegada, aLaVista }));
})();
