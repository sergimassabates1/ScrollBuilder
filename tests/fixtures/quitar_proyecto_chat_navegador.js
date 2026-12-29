// La tarjeta de `quitar_proyecto`: se pulsa en un chat y el proyecto deja la app sin recargar.
// Uso: node quitar_proyecto_chat_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark" })).newPage();
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { timeout: 10000 });
  await p.waitForFunction(() => window.BandejaExt && window.SBT);
  await p.evaluate(() => SBT.setView("cartas"));
  const post = p.locator(".cj-post", { hasText: "¿Quito el proyecto" });
  await post.waitFor({ timeout: 10000 });
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${carpeta}/quitar-proyecto-feed.png` });
  out.enFeed = await post.evaluate((x) => {
    const t = x.querySelector(".cj-post-texto"), si = x.querySelector('[data-resp="si"]');
    const cabe = (n) => n.scrollHeight <= n.clientHeight + 1 && n.scrollWidth <= n.clientWidth + 1;
    return { entero: cabe(t) && cabe(x), carpeta: t.innerText.includes("una-carpeta-de-ejemplo-larga/otro"), siDebajo: si.getBoundingClientRect().top >= t.getBoundingClientRect().bottom };
  });
  await p.evaluate(() => window.BandejaExt.abrirSesion("s-confirma"));
  const q = p.locator(".turno .pq");
  await q.waitFor({ timeout: 10000 });
  out.filas = await p.locator(".turno details.tool").count();
  out.botones = await q.locator(".pildoras .pq-lbl").allTextContents();
  out.antes = await p.evaluate(() => window.SBN.esProyecto("otro"));
  await p.screenshot({ path: `${carpeta}/quitar-proyecto-tarjeta.png` });
  await q.locator(".pildoras .pq-op").first().click();
  await q.locator(".pq-acts .btn.pri").click();
  await p.waitForFunction(() => !window.SBN.esProyecto("otro"), null, { timeout: 10000 });
  out.quedaElOtro = await p.evaluate(() => window.SBN.esProyecto("demo"));
  await p.screenshot({ path: `${carpeta}/quitar-proyecto-hecho.png` });
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
