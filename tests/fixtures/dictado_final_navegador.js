// La pasada final del dictado en catalán en un navegador real: al parar, el texto de large-v3 sustituye al del oído de la
// GPU salvo que el usuario haya tocado lo dictado mientras tanto. Uso: node dictado_final_navegador.js <ruta de playwright> <url>
// <carpeta de capturas>. Última línea: JSON. Micro de mentira de Chromium; el servidor tiene un oído y una pasada final de mentira.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, permissions: ["microphone"] });
  const errores = [];
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  // Contexto nuevo: siempre hay que entrar. `fill` espera al formulario; `isVisible` no, y lo saltaba.
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await p.click('[data-view="chat"]');
  await p.mouse.move(300, 450);
  await p.locator(".c-ses", { hasText: "Conversación A" }).first().click();
  await p.waitForSelector(".c-componer textarea", { timeout: 10000 });
  await dormir(300);
  const TA = ".c-componer textarea", BTN = ".c-componer .voz-btn", CAJA = ".c-componer .voz-caja";
  const esperar = async (fn, ms = 15000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await dormir(100); } return false; };
  const texto = () => p.inputValue(TA);
  const estado = () => p.locator(CAJA).getAttribute("data-voz");
  const out = {};
  const dictar = async () => {
    await p.click(BTN);
    await esperar(async () => (await texto()).includes("bon dia"), 8000);
    out.llamadas = (out.llamadas || 0) + 1;
  };

  // --- A. un dictado sin tocar: al parar, el texto de large-v3 sustituye al del oído ---
  await p.fill(TA, "");
  await dictar();
  out.vivoA = await texto();
  await p.click(BTN);
  await esperar(async () => (await texto()).includes("Bon dia, equip"), 10000);
  out.textoA = await texto();
  await esperar(async () => (await estado()) === "reposo", 10000);
  out.estadoA = await estado();

  // --- B. con texto delante y detrás: solo cambia lo dictado, y con sus espacios ---
  await p.fill(TA, "Nota: ");
  await dictar();
  out.vivoB = await texto();
  await p.click(BTN);
  await esperar(async () => (await texto()).includes("Bon dia, equip"), 10000);
  out.textoB = await texto();
  await esperar(async () => (await estado()) === "reposo", 10000);

  // --- C. el usuario escribe mientras se afina (la pasada final tarda 1,5 s): se queda lo suyo y el texto en vivo ---
  await p.fill(TA, "");
  await dictar();
  out.vivoC = await texto();
  await p.click(BTN);
  await esperar(async () => (await estado()) === "transcribiendo", 5000);
  await p.press(TA, "End");
  await p.keyboard.type(" gracies");
  await esperar(async () => (await estado()) === "reposo", 10000);
  out.textoC = await texto();
  out.estadoC = await estado();

  out.errores = errores;
  await p.screenshot({ path: `${carpeta}/dictado-final.png` });
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
