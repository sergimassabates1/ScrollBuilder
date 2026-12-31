// Lo que espera algo de la persona, en el Feed: una carta por tarea, ya preparada (correo, decisión, pasos) o para Claude.
// Uso: node esperan_navegador.js <playwright> <url> <capturas> <idioma> <ancho> [ajeno].
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma, ancho, lanzador] = process.argv.slice(3, 8);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: ancho === "390" ? 844 : 900 }, serviceWorkers: "block", colorScheme: ancho === "390" ? "dark" : "light", permissions: ["clipboard-read", "clipboard-write"] });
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
  const en = (id, resp) => post(id).locator(`[data-resp="${resp}"]`);
  await post("D-1").waitFor();
  if (lanzador === "ajeno") { // las tareas las lanza una extensión: no hay a quién dárselas desde aquí
    console.log(JSON.stringify({ errores, hecho: await en("D-1", "hecho").count(), claude: await p.locator('[data-resp="claude"]').count() }));
    return b.close();
  }
  await p.waitForTimeout(800); // el ajuste de alturas de los posts
  const claves = () => p.locator('.cj-post[data-tipo="espera"]').evaluateAll((l) => l.map((x) => x.dataset.key.replace(/^y:|@.*/g, "")).sort());
  const antes = await claves();
  const foto = async (id, n) => { await post(id).scrollIntoViewIfNeeded(); await p.waitForTimeout(300); await post(id).screenshot({ path: `${carpeta}/esperan-${n}-${idioma}-${ancho}.png` }); };
  await foto("D-1", "correo"); await foto("D-2", "decision"); await foto("D-3", "pasos"); await foto("D-4", "sin-ayuda");
  await p.screenshot({ path: `${carpeta}/esperan-feed-${idioma}-${ancho}.png` });
  const desbordaba = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  // copiar: lo que hay en el campo, también si se ha cambiado
  const asunto = post("D-1").locator('[data-campo="asunto"]');
  await asunto.fill("Presupuesto cambiado");
  await asunto.locator("xpath=..").locator(".pasos-pc-b").click();
  const copiado = await p.evaluate(() => navigator.clipboard.readText());
  await post("D-3").locator(".pasos-pc-b").first().click();
  const valor = await p.evaluate(() => navigator.clipboard.readText());
  const enviado = async (url, metodo, toca) => {
    await p.waitForTimeout(450); // justo tras contestar una, el Feed no admite otro toque
    const r = p.waitForResponse((x) => x.url().endsWith(url) && x.request().method() === metodo);
    await toca();
    const x = await r.catch(async (e) => { await p.screenshot({ path: `${carpeta}/esperan-fallo-${idioma}.png` }); throw e; });
    return { estado: x.status(), cuerpo: x.request().postDataJSON() };
  };
  const correo = await enviado("/api/esperan/D-1/correo", "POST", () => en("D-1", "enviar").click());
  const decide = await enviado("/api/esperan/D-2/responder", "POST", () => en("D-2", "o1").click());
  const hecho = await enviado("/api/tareas/D-3", "PATCH", () => en("D-3", "hecho").click());
  await p.waitForTimeout(450);
  if (await p.locator(".cj-nuevas").isVisible()) await p.locator(".cj-nuevas").click(); // el bocadillo va arriba: la píldora de las nuevas lo tapa hasta tocarla
  await p.waitForTimeout(600);
  await en("D-4", "comentar").click();
  await post("D-4").locator(".cj-hoja textarea").fill("Hazlo con el logo azul");
  const comenta = await enviado("/api/esperan/D-4/responder", "POST", () => post("D-4").locator(".cj-hoja .c-enviar").click());
  // al resolver, las siguientes esperan en la píldora de arriba: la que nadie va a hacer y la que puede hacer Claude
  const entra = async (id) => {
    for (let k = 0; k < 80 && !(await post(id).count()); k++) { if (await p.locator(".cj-nuevas").isVisible()) await p.locator(".cj-nuevas").click(); await p.waitForTimeout(250); }
    await post(id).waitFor();
  };
  await entra("D-6");
  await p.waitForTimeout(450);
  await post("D-5").locator(".cj-menu-b").click(); // «No la haré» y «No ahora» van en el «⋯»
  await en("D-5", "no").click();
  await p.waitForTimeout(200);
  await p.screenshot({ path: `${carpeta}/esperan-no-${idioma}-${ancho}.png` });
  const no = await enviado("/api/tareas/D-5/cancelar", "POST", () => post("D-5").locator('[data-que="quitar"]').click());
  await foto("D-6", "claude");
  const claude = await enviado("/api/tareas/D-6/quien", "POST", () => en("D-6", "claude").click());
  await entra("D-7");
  const luego = await enviado("/api/mazo/posponer", "POST", async () => {
    await post("D-7").locator(".cj-menu-b").click();
    await post("D-7").locator(".cj-menu-l button", { hasText: idioma === "en" ? "Not now" : "No ahora" }).click();
  });
  console.log(JSON.stringify({ errores, desbordaba, antes, copiado, valor, correo, decide, hecho, comenta, no, claude, luego }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
