// El panel del micrófono: colores de proyecto, una fila de mandos, pausa, cancelar, una conversación por envío y lo
// pedido en el Feed. Uso: node micro_panel_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas.js");
const [base, carpeta] = process.argv.slice(3);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const out = { errores: [], tamanos: {} };
  const entrar = async (opciones) => {
    const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", hasTouch: true, isMobile: true, ...opciones });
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
    await dormir(800);
    return p;
  };
  const grabando = (p) => p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" });
  // El contraste del texto de cada píldora contra su fondo (el suyo si está rellena, el del panel si no).
  const contrastes = (p) => p.$$eval(".mic-hoja .mic-pil", (l) => l.map((n) => {
    const c = document.createElement("canvas").getContext("2d");
    const rgb = (color) => { c.clearRect(0, 0, 1, 1); c.fillStyle = color; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data]; };
    let f = n, fondo = [0, 0, 0, 0];
    while (f && fondo[3] < 255) { fondo = rgb(getComputedStyle(f).backgroundColor); f = f.parentElement; }
    const luz = (v) => v.slice(0, 3).map((x) => x / 255).map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4)).reduce((t, x, i) => t + x * [0.2126, 0.7152, 0.0722][i], 0);
    const [a, z] = [luz(rgb(getComputedStyle(n).color)), luz(fondo)].sort((x, y) => y - x);
    return (a + 0.05) / (z + 0.05);
  }));
  const reloj = (p) => p.locator(".mic-t").textContent();
  const nivel = (p) => p.locator(".mic-lienzo").getAttribute("data-nivel");
  for (const [width, height] of [[390, 844], [375, 667]]) {
    const p = await entrar({ viewport: { width, height } });
    const foto = (n) => p.screenshot({ path: `${carpeta}/${n}-${width}.png` });
    const m = (out.tamanos[width] = {});
    await foto("1-barra");
    await p.click('.bbar [data-act="mas"]');
    await p.waitForSelector("#mas-host .mas-fila");
    await dormir(500);
    await foto("2-mas");
    await p.click("#mas-host .mas-x");
    await dormir(400);
    await p.click(".bb-mic");
    await grabando(p);
    // El micro de pruebas pita a ratos: se apunta lo que marca la onda entre pitidos y en ellos.
    const oido = [];
    for (let i = 0; i < 52; i++) { await dormir(50); oido.push(Number(await nivel(p))); }
    m.rango = [Math.min(...oido), Math.max(...oido)];
    await foto("3-grabando");
    Object.assign(m, await p.evaluate(() => {
      const caja = (s) => document.querySelector(s).getBoundingClientRect();
      const mandos = [...document.querySelectorAll(".mic-mandos button")].filter((n) => n.getClientRects().length);
      return {
        alto: caja(".mic-hoja").height,
        fila: new Set(mandos.map((n) => Math.round(n.getBoundingClientRect().bottom))).size,
        toque: Math.min(...mandos.map((n) => n.getBoundingClientRect().height)),
        mandos: mandos.map((n) => n.getAttribute("aria-label")),
        desborda: document.querySelector(".mic-mandos").scrollWidth - document.querySelector(".mic-mandos").clientWidth,
        titulo: [...document.querySelectorAll(".mic-hoja *")].some((n) => n.getClientRects().length && /^Pides a/.test(n.textContent) && n.getBoundingClientRect().width > 2),
      };
    }));
    m.nivel = await nivel(p);
    m.contraste = Math.min(...await contrastes(p));
    await p.click(".mic-hoja .mic-pausa");
    await dormir(200);
    const antes = await reloj(p);
    await dormir(1600);
    m.pausa = { antes, despues: await reloj(p), boton: await p.getAttribute(".mic-hoja .mic-pausa", "aria-label"),
      micro: await p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").map((t) => t.enabled)) };
    await foto("4-pausado");
    await p.click(".mic-hoja .mic-pausa");
    await dormir(1500);
    m.sigue = { reloj: await reloj(p), micro: await p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").map((t) => t.enabled)) };
    // Tocar la onda para y deja escribir.
    await p.click(".mic-hoja .mic-onda");
    await p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]');
    m.escribir = await p.evaluate(() => document.activeElement.tagName);
    // La X tira la nota: ni se envía ni se queda.
    await p.click(".mic-hoja .mic-pausa"); // dictar otra vez
    await grabando(p);
    await dormir(600);
    await p.click(".mic-hoja .mic-cancelar");
    await dormir(1200);
    m.cancelado = { abierta: await p.locator(".mic-hoja").isVisible(), vivas: await p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").length) };
    // Se lee en el mismo toque que reabre: la nota nueva ya graba sola y su texto en vivo se escribe en el cuadro.
    m.cancelado.borrador = await p.evaluate(() => {
      document.querySelector(".bb-mic").click();
      return document.querySelector(".mic-hoja textarea").value;
    });
    await grabando(p);
    await p.keyboard.press("Escape");
    await dormir(5500);
    await p.context().close();
  }
  // Dos envíos al mismo proyecto: dos conversaciones, y en el Feed cómo va cada una.
  const p = await entrar({ viewport: { width: 390, height: 844 } });
  const pedir = async (texto) => {
    await p.click(".bb-mic");
    await p.click('.mic-hoja .chip:has-text("Guardería Sol")');
    await grabando(p);
    await p.click(".mic-hoja .mic-onda");
    await p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]');
    await p.fill(".mic-hoja textarea", texto);
    await p.locator(".mic-hoja textarea").blur();
    await p.click(".mic-hoja .mic-enviar");
    await p.waitForSelector(".mic-hoja", { state: "hidden" });
  };
  await dormir(500);
  await p.evaluate(() => localStorage.removeItem("sb-micro"));
  await pedir("Prepara el recibo de enero");
  await pedir("Avisa a las familias del festivo");
  await p.waitForSelector(".sb-pet li");
  out.enviadas = await p.locator(".sb-pet-e").allTextContents();
  // Cada estado del servidor, con su palabra.
  const estados = async (lista) => {
    await quitar(p, /\/api\/sesiones$/);
    await p.route(/\/api\/sesiones$/, async (ruta) => {
      if (ruta.request().method() !== "GET") return ruta.continue();
      const r = await ruta.fetch(), docs = await r.json();
      const nuestras = docs.filter((d) => d.data.scope === "demo").sort((a, b) => a.id.localeCompare(b.id));
      nuestras.forEach((d, i) => { const e = lista[i]; if (!e) return; d.data.lastRun = { status: e[0] }; d.estado = { pregunta: !!e[1], enCola: false }; });
      await ruta.fulfill({ response: r, json: docs });
    });
  };
  const palabras = () => p.locator(".sb-pet-e").allTextContents();
  await estados([["done"], ["running"]]);
  await p.waitForFunction(() => /Lista/.test(document.querySelector(".sb-pet").textContent), null, { timeout: 15000 });
  out.enMarcha = await palabras();
  await dormir(6000); // que se vaya el aviso de «no he oído nada» del micro de pruebas
  await p.screenshot({ path: `${carpeta}/5-feed-peticiones-390.png` });
  await p.setViewportSize({ width: 375, height: 667 });
  await dormir(400);
  await p.screenshot({ path: `${carpeta}/5-feed-peticiones-375.png` });
  await p.setViewportSize({ width: 390, height: 844 });
  await estados([["done", true], ["failed"]]);
  await p.click('.bbar [data-view="directo"]');
  await p.click('.bbar [data-view="cartas"]');
  await p.waitForFunction(() => /Te pregunta/.test(document.querySelector(".sb-pet").textContent), null, { timeout: 15000 });
  out.acabadas = await palabras();
  out.linea = await p.locator(".mic-fila").isVisible();
  await p.click(".sb-pet-x");
  out.quitada = await p.locator(".sb-pet li").count();
  await p.click(".sb-pet-abre");
  await p.waitForSelector(".c-componer textarea");
  out.abre = await p.locator(".sb-pet").isVisible();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
