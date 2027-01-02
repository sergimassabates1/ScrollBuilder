// La llamada en el móvil (SB-695) en un navegador real, con un micro que oye más o menos fuerte mientras habla la IA.
// Uso: node llamada_eco_navegador.js <ruta de playwright> <url> <carpeta> <ticket> <llamada> <nivel del micro>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ticket, llamada] = process.argv.slice(3, 7);
const nivel = Number(process.argv[7]);

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output", "--autoplay-policy=no-user-gesture-required"] });
  const contexto = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const p = await contexto.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(String(e)));
  // El micro es un tono del nivel pedido: fuerte, como el altavoz colándose; flojo, como con cascos.
  await p.addInitScript((nivel) => {
    navigator.mediaDevices.getUserMedia = async () => {
      const ctx = new AudioContext();
      const osc = ctx.createOscillator(), g = ctx.createGain(), dest = ctx.createMediaStreamDestination();
      g.gain.value = nivel * Math.SQRT2;
      osc.connect(g); g.connect(dest); osc.start(); ctx.resume();
      return dest.stream;
    };
  }, nivel);
  await p.route("**/api/llamada/live/token", (r) => r.fulfill({ json: { token: ticket, ws: "/api/llamada/live/falso", modelo: "falso-live", llamada, usuario: { nombre: "Ana", tipo: "usuario" } } }));
  // Una consulta lenta, como la del móvil (allí, 56 s).
  await p.route("**/api/llamada/live/consulta", async (r) => { await new Promise((ok) => setTimeout(ok, 8000)); await r.continue(); });
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForFunction(() => window.SBLLAMADA && window.SBLLLIVE && window.SBLLLIVE.llamar);
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.click(".cj-vista .ll-llamar");
  await p.waitForSelector(".ll-panel.ll-live");
  await p.waitForTimeout(21000); // la IA habla y la consulta lenta acaba
  await p.evaluate(() => window.SBLLLIVE.ponerModo("completa"));
  await p.screenshot({ path: `${carpeta}/llamada-eco-${nivel}.png` });
  await p.evaluate(() => window.SBLLAMADA.colgar());
  await p.waitForTimeout(1500);
  await b.close();
  console.log(JSON.stringify({ errores }));
})().catch((e) => { console.error(e); process.exit(1); });
