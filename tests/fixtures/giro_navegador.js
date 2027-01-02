// Girar el móvil (390×844 ⇄ 844×390) con algo en marcha.
// Uso: node giro_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const DERECHO = { width: 390, height: 844 }, TUMBADO = { width: 844, height: 390 };
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
  const out = { errores: [] };
  const ctx = await b.newContext({ viewport: DERECHO, hasTouch: true, isMobile: true, permissions: ["microphone"], serviceWorkers: "block" });
  await ctx.addInitScript(() => {
    window.__pistas = [];
    if (!navigator.mediaDevices) return;
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (o) => { const f = await real(o); window.__pistas.push(...f.getTracks()); return f; };
  });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".cj-post iframe");
  await dormir(800);
  const foto = (n) => p.screenshot({ path: `${carpeta}/giro-${n}.png` });
  const girar = async (t) => { await p.setViewportSize(t); await dormir(900); };

  // El Feed, con el HTML del post delante.
  await p.evaluate(() => { window.__marco = document.querySelector(".cj-post iframe"); window.__marco.scrollIntoView({ block: "center" }); });
  await foto("feed-derecho");
  await girar(TUMBADO);
  await foto("feed-tumbado");
  out.feed = await p.evaluate(() => {
    const f = window.__marco, r = f.getBoundingClientRect();
    return { alto: Math.round(r.height), mismo: f.isConnected, a_la_vista: r.bottom > 40 && r.top < innerHeight - 40 };
  });
  await girar(DERECHO);

  // El HTML ampliado.
  await p.click(".cj-post .cj-ampliar, .cj-post .vis-ampliar");
  await p.waitForSelector(".vis-full iframe");
  await dormir(600);
  await p.evaluate(() => { window.__lleno = document.querySelector(".vis-full iframe"); });
  await girar(TUMBADO);
  await foto("ampliado-tumbado");
  out.ampliado = await p.evaluate(() => {
    const f = window.__lleno, r = f.getBoundingClientRect();
    return { mismo: f.isConnected, alto: Math.round(Math.min(r.bottom, innerHeight) - Math.max(r.top, 0)) };
  });
  const dentro = await (await p.$(".vis-full iframe")).contentFrame();
  out.video = await dentro.evaluate(() => ({ alto: Math.round(document.querySelector("video").getBoundingClientRect().height), hueco: innerHeight }));
  await girar(DERECHO);
  await p.goBack();
  await dormir(600);

  // El dictado desde el micrófono del Feed.
  await p.click(".bb-mic");
  await p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" });
  await dormir(1200);
  await girar(TUMBADO);
  await foto("dictado-tumbado");
  out.dictado = await p.evaluate(() => ({
    abierta: !!document.querySelector(".mic-hoja")?.getClientRects().length,
    grabando: !!document.querySelector('.mic-hoja .voz-caja[data-voz="grabando"]'),
    pistas: window.__pistas.filter((t) => t.readyState === "live").length,
  }));
  console.log(JSON.stringify(out));
  await b.close();
})();
