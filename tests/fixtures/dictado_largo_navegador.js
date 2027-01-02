// Un dictado largo en un navegador real. Uso: node dictado_largo_navegador.js <playwright> <url> <capturas> <habla|calla|cae|cae-sin-vivo>.
// Última línea: JSON. Micro de mentira de Chromium; el oído también es de mentira.
const { chromium } = require(process.argv[2]);
const [base, carpeta, modo] = process.argv.slice(3);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, permissions: ["microphone"] });
  const errores = [];
  await ctx.addInitScript(() => { // para poder cortar la conexión continua a mitad
    const W = window.WebSocket;
    window.CONEXIONES = [];
    window.WebSocket = class extends W { constructor(...a) { super(...a); window.CONEXIONES.push(this); } };
    window.SBN_LOTE_HTTP = 6;
  });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  // Contexto nuevo: siempre hay que entrar. `fill` espera al formulario; mirarlo con `isVisible` no, y lo saltaba.
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await p.click('[data-view="chat"]');
  await p.mouse.move(300, 450);
  await p.locator(".c-ses", { hasText: "Conversación A" }).first().click();
  await p.waitForSelector(".c-componer textarea", { timeout: 10000 });
  await dormir(300);
  const TA = ".c-componer textarea", BTN = ".c-componer .voz-btn", CAJA = ".c-componer .voz-caja", MOD = ".c-componer .c-opciones";
  const esperar = async (fn, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await dormir(100); } return false; };
  const estado = () => p.locator(CAJA).getAttribute("data-voz");
  const notas = () => p.evaluate(() => window.SBN_NOTAS || []);
  const out = {};
  await p.click(BTN);
  await esperar(async () => /hola|n1/.test(await p.inputValue(TA)), 8000);

  if (modo === "habla") {
    out.notasGrabando = [...await notas()];
    out.anchos = {};
    out.modeloAntes = await p.locator(`${MOD} .c-opciones-t`).textContent();
    await p.locator(`${MOD} .c-opciones-t`).evaluate((e) => { e.textContent = "Qwen3 Coder 480B · OpenCode Zen"; }); // el nombre más largo
    for (const ancho of [1280, 390, 360]) {
      await p.setViewportSize({ width: ancho, height: ancho > 1000 ? 900 : 844 });
      await dormir(400);
      out.anchos[ancho] = await p.evaluate(() => {
        const f = document.querySelector(".c-componer .c-form").getBoundingClientRect();
        const cajas = [".c-mas", ".c-opciones", ".voz-reloj", ".voz-x", ".voz-btn", ".c-enviar"]
          .map((s) => document.querySelector(`.c-componer ${s}`).getBoundingClientRect()).filter((r) => r.width);
        const pisa = (a, c) => a.left < c.right - 1 && c.left < a.right - 1 && a.top < c.bottom - 1 && c.top < a.bottom - 1;
        return { modelo: document.querySelector(".c-componer .c-opciones").getBoundingClientRect().width,
          dentro: cajas.every((r) => r.left >= f.left - 1 && r.right <= f.right + 1),
          fila: Math.max(...cajas.map((r) => (r.top + r.bottom) / 2)) - Math.min(...cajas.map((r) => (r.top + r.bottom) / 2)),
          solapan: cajas.some((a, i) => cajas.some((c, j) => j > i && pisa(a, c))) };
      });
      await p.screenshot({ path: `${carpeta}/dictando-${ancho}.png` });
    }
    await p.setViewportSize({ width: 1280, height: 900 });
    await p.click(`${MOD} > summary`);
    await p.locator(`${MOD} .c-concreto > summary`).click();
    const otro = p.locator(`${MOD} .c-modelos [data-modelo]:not(.on):not([disabled])`).last();
    out.tocado = (await otro.evaluate((e) => e.firstChild.textContent)).trim();
    await otro.click();
    await esperar(async () => (await p.locator(`${MOD} .c-opciones-t`).textContent()) !== out.modeloAntes, 5000);
    out.modeloDespues = (await p.locator(`${MOD} .c-opciones-t`).textContent()).trim();
    await p.screenshot({ path: `${carpeta}/dictando-modelo.png` });
    await p.mouse.click(700, 300);
    out.estadoTrasModelo = await estado();
    await p.evaluate(() => { const real = Date.now.bind(Date); Date.now = () => real() + 20 * 60 * 1000; }); // pasan 20 minutos
    await dormir(1500);
    out.estadoTrasMinutos = await estado();
    out.reloj = await p.locator(".c-componer .voz-reloj").textContent();
    await p.click(BTN);
  } else if (modo === "cae" || modo === "cae-sin-vivo") {
    // `cae-sin-vivo`: al volver, el PC rechaza el texto en vivo y al parar se transcribe de una vez.
    let caido = true;
    const volver = (r) => (modo === "cae" ? r.continue() : r.fulfill({ status: 400, json: { error: "x" } }));
    await p.route("**/api/voz/parcial*", (r) => (caido ? r.abort() : volver(r)));
    // Qué contestó el PC al dictado: si la prueba falla, dice por qué camino fue.
    out.voz = [];
    p.on("response", (r) => { const u = r.url().split("/api/voz/")[1]; if (u) out.voz.push(`${r.status()} ${u.split("?")[0]}`); });
    await p.evaluate(() => window.CONEXIONES.forEach((c) => c.close()));
    await dormir(7000);
    out.estadoCaido = await estado();
    caido = false;
    await dormir(5000);
    await p.click(BTN);
  } else {
    await esperar(async () => /sin oírte/.test(await p.evaluate(() => document.body.innerText)), 15000);
    await dormir(1500); // da tiempo a leerlo: las respuestas del PC no lo borran
    out.aviso = await p.evaluate(() => (document.body.innerText.match(/.*sin oírte.*/) || [""])[0]);
  }
  await esperar(async () => (await estado()) === "reposo", 15000);
  out.estadoSolo = await estado();
  out.texto = await p.inputValue(TA);
  out.notas = await notas();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
