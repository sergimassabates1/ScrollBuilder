// La carta de lo pedido que no ha empezado: se ve sin desplazar y «Encender y empezar» la resuelve.
// node feed_encender_navegador.js <playwright> <url> <carpeta de capturas>
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const entrar = async (opciones) => {
    const ctx = await b.newContext({ serviceWorkers: "block", ...opciones });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.addInitScript(() => { window.__sbDeshacerMs = 400; });
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    await p.waitForTimeout(500);
    return p;
  };
  const pc = await entrar({ viewport: { width: 1280, height: 900 } });
  await pc.screenshot({ path: `${OUT}/encender-pc.png` });
  const m = await entrar({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const carta = m.locator(".cj-post", { hasText: "no ha empezado" });
  res.titulo = (await carta.locator(".cj-post-titulo").textContent()).trim();
  res.texto = await carta.textContent();
  const boton = carta.locator('[data-resp="encender"]');
  res.botonVisible = await boton.evaluate((x) => x.getBoundingClientRect().bottom <= innerHeight);
  await m.screenshot({ path: `${OUT}/encender-movil.png` });
  const sale = m.waitForResponse((r) => r.url().endsWith("/api/automaticas/ofrecer"));
  await boton.click();
  await sale;
  await m.waitForTimeout(800);
  res.quedan = await m.locator(".cj-post:not(.sale)", { hasText: "no ha empezado" }).count();
  await m.screenshot({ path: `${OUT}/encender-movil-despues.png` });
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
