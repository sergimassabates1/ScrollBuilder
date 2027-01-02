// Enviar desde la hoja del micrófono con otro dictado ya escribiéndose que empieza igual que lo enviado.
// Uso: node micro_quitado_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
  const out = { errores: [] };
  const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(30000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".cj-post");
  await dormir(1000);
  // El oído lo pone la prueba: `oido` es lo que dice cada pasada.
  let oido = "";
  await p.route(/\/api\/voz\/(parcial|transcribir|final)/, (r) => {
    const palabras = oido.split(" ").filter(Boolean).map((texto, i) => ({ texto, ini: i * 0.4, fin: i * 0.4 + 0.3 }));
    return r.fulfill({ json: { texto: oido, palabras, pausas: [], segundos: 2, idioma: "es" } }).catch(() => null);
  });
  await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
  let soltar;
  const envio = new Promise((res) => { soltar = res; });
  await p.route(/\/api\/sesiones$/, async (r) => { if (r.request().method() === "POST") await envio; await r.continue().catch(() => null); });
  const voz = (v) => p.waitForSelector(`.mic-hoja .voz-caja[data-voz="${v}"]`, { state: "attached" });
  const tocar = (s) => p.evaluate((q) => document.querySelector(q).click(), s);
  const caja = () => p.evaluate(() => document.querySelector(".mic-hoja textarea").value);
  const pone = (x) => p.waitForFunction((y) => document.querySelector(".mic-hoja textarea").value === y, x, { timeout: 8000 }).then(() => x, caja);

  await tocar(".bb-mic"); await voz("grabando"); await tocar(".mic-hoja .mic-onda"); await voz("reposo");
  await p.evaluate(() => { const t = document.querySelector(".mic-hoja textarea"); t.value = "Llama a Ana. "; t.dispatchEvent(new Event("input", { bubbles: true })); });
  await tocar(".mic-hoja .mic-enviar");
  await p.waitForRequest((r) => r.method() === "POST" && /\/api\/sesiones$/.test(r.url()));
  oido = "Llama a Pedro.";
  await tocar(".mic-hoja .mic-pausa"); await voz("grabando");
  out.antes = await pone("Llama a Ana. Llama a Pedro.");
  soltar();
  out.quitado = await pone("Llama a Pedro.");
  // Lo que aún era provisional se sigue corrigiendo en su sitio.
  oido = "Llama a Pedro Gómez.";
  out.despues = await pone("Llama a Pedro Gómez.");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
