// La barra de proyectos con algo en marcha: envío lento, dictado que se cierra y datos que llegan.
// Uso: node barra_carreras_navegador.js <ruta de playwright> <url> <carpeta> <caso>. Última línea: JSON.
const fs = require("fs");
const { chromium } = require(process.argv[2]);
const [base, carpeta, caso] = process.argv.slice(3);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 }, permissions: ["microphone"], reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(30000);
  const out = { errores: [], envios: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  p.on("request", (r) => { if (r.method() === "POST" && /\/api\/sesiones$/.test(r.url())) out.envios.push(r.postDataJSON()); });
  await p.addInitScript((nivel) => { localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); if (nivel) localStorage.setItem("sb.nivel5", "medio"); }, caso === "cuotas");
  // Las cuotas no llegan: con un nivel recordado, el envío espera 2,5 s antes de salir.
  if (caso === "cuotas") await p.route("**/api/modelos/catalogo", () => null);
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("chat"));
  const ta = p.locator(".c-componer textarea");
  const abrir = async (t) => {
    await p.locator(".c-ses", { hasText: t }).click();
    await p.waitForFunction((t) => document.querySelector(".c-cab").textContent.includes(t) && /^c\d+$/.test(document.querySelector(".c-componer").dataset.clave), t);
  };
  const nueva = async () => { await p.locator(".c-lista-cab .btn.pri").click(); await p.locator(".c-empresas .chip").first().waitFor(); };
  const chip = (t) => p.locator(".c-proy-tira .chip", { hasText: t });
  const enviado = () => p.waitForRequest((r) => r.method() === "POST" && /\/api\/sesiones$/.test(r.url()));

  if (caso === "cuotas" || caso === "dictado") {
    await nueva(); // marcada: Tienda
    await ta.fill("va a Tienda");
    if (caso === "dictado") {
      await p.click(".c-componer .voz-btn");
      await p.waitForSelector('.c-componer .voz-caja[data-voz="grabando"]');
      await p.waitForTimeout(1000);
    }
    const sale = enviado();
    await p.click(".c-componer .c-enviar");
    await chip("Blog").click();
    await sale;
    out.antesDeSalir = out.envios.length;
  } else if (caso === "vuelo") {
    let soltar;
    const suelta = new Promise((r) => { soltar = r; });
    await p.route("**/api/sesiones", async (r) => { if (r.request().method() === "POST") await suelta; await r.continue(); });
    await nueva();
    await chip("Blog").click();
    await ta.fill("esto ya va enviado");
    const sale = enviado();
    await ta.press("Enter");
    await sale;
    // Dos veces: la primera deja montado un cuadro «nueva» distinto del que está enviando.
    for (const [charla, a] of [["Charla 0", "Tienda"], ["Charla 1", "App"]]) {
      await abrir(charla);
      await ta.fill(`borrador de ${charla}`);
      await chip(a).click();
    }
    soltar();
    await p.waitForTimeout(1500);
    out.quedan = [];
    for (const charla of ["Charla 0", "Charla 1"]) { await abrir(charla); out.quedan.push(await ta.inputValue()); }
    await nueva();
    out.nueva = await ta.inputValue();
  } else {
    await abrir("Charla 0");
    const mas = p.locator(".c-proy-mas");
    await mas.click();
    const item = p.locator(".c-proy-menu button", { hasText: "Proyecto 5" });
    await item.focus();
    out.antes = await p.locator(".c-proy-tira .chip").allTextContents();
    fs.writeFileSync(`${carpeta}/llega`, ""); // el test apunta ahora una conversación más reciente
    await p.waitForFunction((antes) => [...document.querySelectorAll(".c-proy-tira .chip")].map((x) => x.textContent).join() !== antes, out.antes.join(), { timeout: 45000 });
    await dormir(200);
    out.despues = await p.locator(".c-proy-tira .chip").allTextContents();
    out.abierto = await p.locator(".c-proy-menu").isVisible();
    out.foco = await p.evaluate(() => document.activeElement.textContent);
    await p.keyboard.press("Escape");
    out.cerrado = !(await p.locator(".c-proy-menu").isVisible());
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
