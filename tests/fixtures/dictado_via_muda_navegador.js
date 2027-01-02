// El camino rápido del dictado se queda sin audio (el navegador para su AudioContext): el texto sigue saliendo con
// lo que graba el MediaRecorder. Uso: node dictado_via_muda_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, permissions: ["microphone"] });
  const p = await ctx.newPage();
  p.setDefaultTimeout(30000);
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  // Como tras «The AudioContext encountered an error from the audio device»: suspendido, y `resume` no lo arregla.
  await p.addInitScript(() => {
    window.__contextos = [];
    window.__callar = (c) => { c.resume = async () => {}; return c.suspend(); };
    window.AudioContext = class extends window.AudioContext {
      constructor(...a) { super(...a); window.__contextos.push(this); if (window.__mudo) window.__callar(this); }
    };
  });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.click('[data-view="chat"]');
  await p.mouse.move(300, 450);
  await p.locator(".c-ses", { hasText: "Conversación A" }).first().click();
  const TA = ".c-componer textarea", BTN = ".c-componer .voz-btn";
  await p.waitForSelector(TA);
  const dice = (t) => p.waitForFunction(([s, x]) => document.querySelector(s).value.includes(x), [TA, t], { timeout: 20000 }).then(() => true, () => false);
  const reposo = () => p.waitForSelector('.c-componer .voz-caja[data-voz="reposo"]');
  const empezar = async (mudo) => {
    await reposo();
    await p.fill(TA, "");
    await p.evaluate((m) => { window.__mudo = m; window.__contextos.length = 0; }, mudo);
    await p.click(BTN);
    await p.waitForSelector('.c-componer .voz-caja[data-voz="grabando"]');
  };
  const parar = async () => { await p.click(BTN); await reposo(); return p.inputValue(TA); };

  // Mudo desde el principio: el texto sale mientras se graba, y al parar está entero.
  await empezar(true);
  out.mudoEnVivo = await dice("seguimos");
  await p.screenshot({ path: `${carpeta}/dictado-via-muda.png` });
  out.mudoAlParar = await parar();

  // Una frase tan corta que se para antes de darse cuenta: no se pierde.
  await empezar(true);
  await p.waitForTimeout(1500);
  out.corto = await parar();

  // Se calla a mitad: lo que se dice después también sale.
  await empezar(false);
  await dice("ola equipo");
  await p.evaluate(() => window.__contextos.forEach(window.__callar));
  out.aMitad = await dice("Hola, equipo.");
  out.aMitadAlParar = await parar();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
