// El repaso de un trozo mientras se sigue dictando, en un navegador real. Uso: node dictado_repaso_navegador.js
// <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, permissions: ["microphone"] });
  const p = await ctx.newPage();
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.click('[data-view="chat"]');
  await p.mouse.move(300, 450);
  await p.locator(".c-ses", { hasText: "Conversación A" }).first().click();
  const TA = ".c-componer textarea", BTN = ".c-componer .voz-btn", CAJA = ".c-componer .voz-caja";
  await p.waitForSelector(TA);
  await dormir(300);
  const texto = () => p.inputValue(TA);
  const estado = () => p.locator(CAJA).getAttribute("data-voz");
  const esperar = async (fn, ms = 10000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await dormir(50); } return false; };

  // A. con texto delante, sin tocar nada: el trozo se corrige y lo de detrás sigue
  await p.fill(TA, "Nota:");
  await p.click(BTN);
  await esperar(async () => (await texto()).includes("ola equipo"));
  out.antes = await texto();
  await esperar(async () => (await texto()).includes("Hola, equipo."));
  out.repasado = await texto();
  out.grabando = await estado();
  await p.screenshot({ path: `${carpeta}/dictado-repaso.png` });
  await p.click(BTN);
  await esperar(async () => (await estado()) === "reposo");
  out.alParar = await texto();

  // B. el usuario corrige lo dictado antes de que llegue el repaso: se queda lo suyo
  await p.fill(TA, "");
  await p.click(BTN);
  await esperar(async () => (await texto()).includes("ola equipo"));
  await p.evaluate((s) => { const t = document.querySelector(s); t.focus(); t.setSelectionRange(0, 3); }, TA);
  await p.keyboard.type("Adiós");
  await dormir(4000);
  out.tocado = await texto();
  await p.click(BTN);
  await esperar(async () => (await estado()) === "reposo");

  // C y D. con una palabra seleccionada para corregirla: detrás del tramo sigue seleccionada; dentro, el repaso espera
  for (const [clave, palabra, espera] of [["detras", "seguimos", "Hola, equipo."], ["dentro", "equipo", null]]) {
    await p.fill(TA, "");
    await p.click(BTN);
    await esperar(async () => (await texto()).includes("equipo seguimos"));
    await p.evaluate(([s, w]) => { const t = document.querySelector(s), i = t.value.indexOf(w); t.focus(); t.setSelectionRange(i, i + w.length); }, [TA, palabra]);
    if (espera) await esperar(async () => (await texto()).includes(espera)); else await dormir(4000);
    out[clave] = await p.evaluate((s) => { const t = document.querySelector(s); return t.value.slice(t.selectionStart, t.selectionEnd); }, TA);
    await p.keyboard.type("equipazo");
    out[`${clave}Texto`] = await texto();
    await p.click(BTN);
    await esperar(async () => (await estado()) === "reposo");
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
