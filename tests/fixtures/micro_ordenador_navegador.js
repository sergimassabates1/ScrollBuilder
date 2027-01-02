// El Feed del ordenador, con su micrófono y sus proyectos: node micro_ordenador_navegador.js <playwright> <url> <capturas>.
// Última línea: JSON. Datos inventados.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const out = { errores: [], tapa: {} };
  const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", viewport: { width: 1280, height: 800 } });
  await ctx.addInitScript(() => {
    window.__pistas = [];
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (o) => { const f = await real(o); window.__pistas.push(...f.getTracks()); return f; };
  });
  const p = await ctx.newPage();
  p.setDefaultTimeout(20000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".cj-post");
  await p.waitForSelector(".pr-linea");
  const foto = (n) => p.screenshot({ path: `${carpeta}/ordenador-${n}.png` });
  const visibles = () => p.locator("[data-micro]:visible").count();
  const nombres = (sel) => p.$$eval(sel, (l) => l.map((x) => (x.matches(".pr-corte") ? `# ${x.textContent}` : (x.querySelector("b, .pr-nombre") || x).textContent)));
  const tapa = () => p.evaluate(() => {
    const m = [...document.querySelectorAll("[data-micro]")].find((n) => n.getClientRects().length).getBoundingClientRect();
    return [...document.querySelectorAll(".cj-post, .pr-lado h2, .pr-caja")].some((n) => { const r = n.getBoundingClientRect(); return r.right > m.left && r.left < m.right && r.bottom > m.top && r.top < m.bottom; });
  });
  const vivas = () => p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").length);

  out.lado = await nombres(".pr-caja > *");
  out.botones = { feed: await visibles() };
  out.tapa[1280] = await tapa();
  await foto("1-feed");
  await p.setViewportSize({ width: 800, height: 800 });
  await p.waitForTimeout(400);
  out.tapa[800] = await tapa();
  await foto("2-estrecho");
  await p.setViewportSize({ width: 1280, height: 800 });
  await p.waitForSelector(".pr-linea");

  // Se abre grabando; irse a otra vista no corta el dictado. Esc lo cierra y suelta el micro.
  await p.click(".pr-mic");
  const graba = await p.waitForSelector(".mic-onda:visible").then(() => true, () => false);
  await p.waitForTimeout(700);
  const r = await p.locator(".mic-hoja").boundingBox();
  out.hoja = { dentro: r.x >= 0 && r.y >= 0 && r.x + r.width <= 1280 && r.y + r.height <= 800, graba };
  out.hoja.tapa = await p.evaluate(() => document.querySelector(".mic-hoja").getBoundingClientRect().bottom > document.querySelector(".pr-lado h2").getBoundingClientRect().top);
  out.hoja.encima = await p.evaluate(() => { const l = document.querySelector(".pr-lado").getBoundingClientRect(), m = document.querySelector(".mic-hoja").getBoundingClientRect(); return Math.abs(l.top - m.top) < 1 && Math.abs(l.width - m.width) < 1; });
  await foto("3-hablando");
  await p.click('.side [data-view="chat"]');
  await p.waitForSelector(".cj-post", { state: "detached" });
  await p.evaluate(() => window.BandejaExt.irA("proyectos"));
  await p.waitForSelector(".pr-bloque");
  await p.waitForTimeout(400);
  out.fuera = { hoja: await p.locator(".mic-hoja").isVisible(), vivas: await vivas() };
  await p.keyboard.press("Escape");
  await p.waitForTimeout(600);
  out.alSalir = { hoja: await p.locator(".mic-hoja").isVisible(), vivas: await vivas() };
  out.botones.proyectos = await visibles();
  out.lista = await nombres(".pr-bloque, .pr .pr-corte");
  await foto("4-proyectos");

  // Dictar, retocar y enviar con Intro.
  await p.evaluate(() => window.BandejaExt.irA("cartas"));
  await p.waitForSelector(".cj-post");
  await p.click(".pr-mic");
  await p.waitForSelector(".mic-onda:visible");
  await p.waitForTimeout(1200);
  await p.click(".mic-hoja .mic-onda");
  out.dictado = await p.waitForFunction(() => document.querySelector(".mic-hoja textarea").value.trim()).then(() => true, () => false);
  await p.waitForSelector('.mic-hoja .voz-caja:not([data-voz="grabando"]):not([data-voz="transcribiendo"]):visible');
  await p.fill(".mic-hoja textarea", "Pídeme el informe");
  await p.press(".mic-hoja textarea", "Enter");
  await p.waitForSelector(".sb-pet-abre:visible");
  out.pedido = await p.locator(".sb-pet-t").first().innerText();
  out.cerrada = !(await p.locator(".mic-hoja").isVisible());
  await p.waitForTimeout(300);
  await foto("5-enviado");
  // El dictado de antes, sin enviar, se ofrece entre el bloque y «Tus proyectos».
  out.aviso = await p.evaluate(() => {
    const caja = (s) => document.querySelector(s).getBoundingClientRect(), l = caja(".mic-linea"), b = caja(".pr-mic");
    return l.height > 0 && l.top >= b.bottom && l.right <= b.right + 1 && l.bottom <= caja(".pr-lado h2").top;
  });
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
