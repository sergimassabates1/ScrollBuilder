// Un dictado esperando al PC en el chat de un plugin y en el normal.
// Uso: node … <ruta de playwright> <url> <carpeta de capturas> <caso>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, caso] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 }, permissions: ["microphone"], colorScheme: "light", reducedMotion: "reduce" })).newPage();
  const out = { errores: [] };
  p.setDefaultTimeout(30000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  let caido = false;
  const abiertas = []; // sin el PC también se cae el WebSocket de voz que ya estaba abierto, no solo los nuevos
  await p.routeWebSocket(/api\/voz\/ws/, (ws) => { if (caido) return ws.close(); abiertas.push(ws); ws.connectToServer(); });
  const cortar = async () => { caido = true; await p.route("**/api/voz/**", (r) => r.abort()); await Promise.all(abiertas.splice(0).map((ws) => ws.close())); };
  const volver = async () => { caido = false; await quitar(p, "**/api/voz/**"); };
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const ver = (v) => p.evaluate((x) => window.SBT.setView(x), v);
  const graba = async (donde) => { await p.click(`${donde} .voz-btn`); await p.waitForSelector(`${donde} .voz-caja[data-voz="grabando"]`); await p.waitForTimeout(1200); };
  const enEspera = () => p.locator(".pend-fila", { hasText: "guardado" }).first().waitFor();
  const llega = (sel) => p.waitForFunction((s) => /corto/i.test((document.querySelector(s) || {}).value || ""), sel, { timeout: 40000 }).then(() => true, () => false);
  const plugin = async () => { await ver("p-hilos"); await p.locator(".pl-ac-sobre", { hasText: "asunto uno" }).waitFor(); };
  const recargar = async () => { await p.click('.pl-barra button:has-text("Recargar")'); await p.frameLocator('iframe[src*="/hilos/"]').locator("#uno").waitFor(); };
  await plugin();
  if (caso === "recargar") {
    // A media grabación y, otra vez, con lo grabado esperando al PC.
    await graba(".pl-ac");
    await recargar();
    out.sigue = await p.getAttribute(".pl-ac .voz-caja", "data-voz");
    await p.click(".pl-ac .voz-btn");
    out.grabando = await llega(".pl-ac-campo");
    await p.fill(".pl-ac-campo", "");
    await graba(".pl-ac");
    await cortar();
    await p.click(".pl-ac .voz-btn");
    await enEspera();
    await recargar();
    await volver();
    out.esperando = await llega(".pl-ac-campo");
  } else if (caso === "aviso") {
    await graba(".pl-ac");
    await p.waitForFunction(() => /corto/i.test(document.querySelector(".pl-ac-campo").value));
    await cortar();
    await p.click(".pl-ac-enviar");
    const aviso = p.locator(".pl-ac-estado", { hasText: "Tu dictado está guardado" });
    await aviso.waitFor();
    out.antes = await p.inputValue(".pl-ac-campo");
    await volver();
    await p.locator(".pend-fila").first().waitFor({ state: "detached", timeout: 40000 });
    out.despues = await p.inputValue(".pl-ac-campo");
    out.quitado = await aviso.waitFor({ state: "hidden", timeout: 5000 }).then(() => true, () => false);
  } else {
    await graba(".pl-ac");
    await cortar();
    await p.click(".pl-ac .voz-btn");
    await enEspera();
    await ver("chat");
    out.sale = await p.locator(".pl-ac").waitFor({ state: "detached", timeout: 5000 }).then(() => true, () => false);
    await p.screenshot({ path: `${carpeta}/dictado-en-espera-chat.png` });
    await plugin();
    await volver();
    out.plugin = await llega(".pl-ac-campo");
    // El chat normal, con una conversación nueva.
    await ver("chat");
    await p.locator(".c-nueva, button:has-text('Nueva conversación')").first().click();
    await p.locator(".c-componer textarea").waitFor();
    await graba(".c-componer");
    await cortar();
    await p.click(".c-componer .voz-btn");
    await enEspera();
    await ver("plugins");
    out.saleChat = await p.locator(".c-componer textarea").waitFor({ state: "detached", timeout: 5000 }).then(() => true, () => false);
    await ver("chat");
    await volver();
    out.chat = await llega(".c-componer textarea");
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
