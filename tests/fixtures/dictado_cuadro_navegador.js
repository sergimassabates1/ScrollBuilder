// El cuadro del chat que se reutiliza mientras un dictado espera al PC no arrastra lo de antes.
// Uso: node … <ruta de playwright> <url> <carpeta de capturas> <caso>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, caso] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 }, permissions: ["microphone"], reducedMotion: "reduce" })).newPage();
  const out = { errores: [], envios: [] };
  p.setDefaultTimeout(30000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  p.on("request", (r) => { if (r.method() === "POST" && /\/api\/sesiones$/.test(r.url())) out.envios.push(JSON.parse(r.postData())); });
  let caido = false;
  await p.routeWebSocket(/api\/voz\/ws/, (ws) => (caido ? ws.close() : ws.connectToServer()));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const C = ".c-componer";
  const ver = (v) => p.evaluate((x) => window.SBT.setView(x), v);
  const esperando = async () => {
    await p.click(`${C} .voz-btn`);
    await p.waitForSelector(`${C} .voz-caja[data-voz="grabando"]`);
    await p.waitForTimeout(1000);
    caido = true; await p.route("**/api/voz/**", (r) => r.abort());
    await p.click(`${C} .voz-btn`);
    await p.locator(".pend-fila", { hasText: "guardado" }).first().waitFor();
  };
  const volver = async () => { caido = false; await quitar(p, "**/api/voz/**"); };
  const etiqueta = () => p.locator(`${C} .c-opciones-t`).innerText();
  const eligeOtro = async () => {
    await p.click(`${C} .c-opciones summary`);
    await p.click(`${C} .c-concreto:not([open]) > summary`, { timeout: 5000 }).catch(() => null);
    const m = p.locator(`${C} .c-modelos [data-modelo]:not(.on):not([disabled])`).first();
    await m.waitFor();
    const ref = await m.getAttribute("data-modelo");
    await m.click();
    await p.keyboard.press("Escape");
    return ref;
  };
  if (caso === "modelo") {
    const nueva = async () => { await p.locator(".c-nueva, button:has-text('Nueva conversación')").first().click(); await p.locator(`${C} textarea`).waitFor(); };
    await ver("chat");
    await nueva();
    out.deSerie = await etiqueta();
    await esperando();
    await eligeOtro();
    await nueva();
    out.trasNueva = await etiqueta();
    out.elegido = await eligeOtro();
    out.trasElegir = await etiqueta();
    await p.fill(`${C} textarea`, "hola");
    await p.screenshot({ path: `${carpeta}/cuadro-modelo.png` });
    await p.click(`${C} .c-enviar`);
    await p.waitForTimeout(1000);
  } else {
    await p.evaluate(() => window.BandejaExt.borrador("PROPUESTA A"));
    await p.locator(`${C} textarea`).waitFor();
    await esperando();
    await ver("plugins");
    await p.evaluate(() => window.BandejaExt.borrador("PROPUESTA B"));
    await p.locator(`${C} textarea`).waitFor();
    out.cuadro = await p.inputValue(`${C} textarea`);
    await volver();
    const fila = p.locator(".pend-fila", { hasText: "Dictado recuperado" });
    out.enLaTira = await fila.waitFor({ timeout: 40000 }).then(() => fila.innerText(), () => "");
    await p.screenshot({ path: `${carpeta}/cuadro-propuesta.png` });
    await ver("plugins");
    await ver("chat");
    out.despues = await p.inputValue(`${C} textarea`);
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
