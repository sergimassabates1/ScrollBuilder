// Lo que espera algo de la persona, en el Feed: la carta de una tarea (se hace o se le da a Claude) y la que junta el resto
// (se despliega y abre una). Uso: node esperan_navegador.js <playwright> <url> <capturas> <idioma> <ancho>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma, ancho, lanzador] = process.argv.slice(3, 8);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: ancho === "390" ? 844 : 900 }, serviceWorkers: "block" });
  await ctx.addInitScript(() => { window.__sbDeshacerMs = 300; });
  const p = await ctx.newPage();
  p.setDefaultTimeout(20000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached" });
  await p.evaluate(() => window.BandejaExt.irA("cartas"));
  const post = (id) => p.locator(`.cj-post[data-tipo="espera"][data-key^="y:${id}@"]`);
  const juntas = p.locator('.cj-post[data-key="y:resto-demo"]');
  await post("D-1").waitFor();
  if (lanzador === "ajeno") { // las tareas las lanza una extensión: no hay a quién dárselas desde aquí
    console.log(JSON.stringify({ errores, hecho: await post("D-1").locator('[data-resp="hecho"]').count(), claude: await p.locator('[data-resp="claude"]').count() }));
    return b.close();
  }
  await p.waitForTimeout(800); // el ajuste de alturas de los posts
  const posts = await p.locator('.cj-post[data-tipo="espera"]').count();
  const foto = async (nodo, n) => { await nodo.scrollIntoViewIfNeeded(); await p.waitForTimeout(300); await p.screenshot({ path: `${carpeta}/esperan-${n}-${idioma}-${ancho}.png` }); };
  await foto(post("D-1"), "tarea");
  const texto = await post("D-1").innerText();
  await juntas.locator(".cj-link", { hasText: /\d/ }).click();
  const filas = await juntas.locator(".cj-op").count();
  await foto(juntas, "juntas");
  const textoJuntas = await juntas.innerText();
  await juntas.locator('.cj-op[data-tarea="D-4"]').click();
  await p.waitForSelector("#sheet, .sheet", { state: "visible" }).catch(() => null);
  const ficha = await p.locator("body").innerText();
  await p.keyboard.press("Escape");
  const desbordaba = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  const enviado = (url, metodo) => p.waitForResponse((x) => x.url().endsWith(url) && x.request().method() === metodo);
  let r = enviado("/api/tareas/D-1", "PATCH");
  await post("D-1").locator('[data-resp="hecho"]').click();
  const hecho = (await r).status();
  r = enviado("/api/tareas/D-2/quien", "POST");
  await post("D-2").locator('[data-resp="claude"]').click();
  const claude = (await r).status();
  // «No ahora» en la que junta: vuelve mañana, no se pierde
  r = enviado("/api/mazo/posponer", "POST");
  await juntas.scrollIntoViewIfNeeded();
  await juntas.locator(".cj-menu-b").click();
  await p.locator(".cj-bar-b:visible", { hasText: idioma === "es" ? "No ahora" : "Not now" }).click();
  const luego = (await r).status();
  console.log(JSON.stringify({ luego, errores, desbordaba, posts, filas, texto, textoJuntas, abre: ficha.includes("Tarea suelta 4"), hecho, claude }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
