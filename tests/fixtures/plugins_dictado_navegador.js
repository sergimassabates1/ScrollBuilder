// Dictar en el chat acoplado de un plugin. Uso: node … <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 }, permissions: ["microphone"], colorScheme: "light", reducedMotion: "reduce" })).newPage();
  const out = { errores: [], desborda: [] };
  p.setDefaultTimeout(20000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("p-hilos"));
  const f = p.frameLocator('iframe[src*="/hilos/"]');
  const sobre = (n) => p.locator(".pl-ac-sobre", { hasText: `asunto ${n}` }).waitFor();
  const oido = () => p.waitForFunction(() => /corto/i.test(document.querySelector(".pl-ac-campo").value));
  const graba = async () => { await p.click(".pl-ac .voz-btn"); await p.waitForSelector('.pl-ac .voz-caja[data-voz="grabando"]'); };
  const foto = async (n) => {
    out.desborda.push(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1 || document.querySelector(".pl-ac-fila").scrollWidth > document.querySelector(".pl-ac-fila").clientWidth + 1));
    await p.screenshot({ path: `${carpeta}/${n}.png` });
  };
  await sobre("uno");
  await p.waitForTimeout(1200);
  if (process.argv[5] === "nube") {
    // Sin texto en vivo, el campo sigue vacío hasta parar: «Enviar» para, espera y envía.
    await graba();
    await p.waitForTimeout(1200);
    out.vacio = await p.inputValue(".pl-ac-campo");
    await p.click(".pl-ac-enviar");
    await p.locator(".pl-ac-estado[data-e=ok]").waitFor();
    // Sin conexión, la tira de lo guardado no tapa el cuadro.
    await p.setViewportSize({ width: 390, height: 844 });
    await graba();
    await p.waitForTimeout(1200);
    await p.route("**/api/voz/**", (r) => r.abort());
    await p.click(".pl-ac .voz-btn");
    await p.locator(".pend-fila").first().waitFor({ timeout: 30000 });
    await p.waitForTimeout(400);
    // Ni el cuadro ni sus botones («Conversación ›», «Nueva»), con la tira ya quieta.
    await p.waitForTimeout(600);
    out.tapa = await p.evaluate(() => {
      const t = document.querySelector("#pend-envio").getBoundingClientRect();
      return [...document.querySelectorAll(".pl-ac, .pl-ac button, .pl-ac textarea, .pl-ac select")].some((x) => {
        const r = x.getBoundingClientRect();
        return r.height > 0 && r.top < t.bottom - 0.5 && r.bottom > t.top + 0.5;
      });
    });
    await p.screenshot({ path: `${carpeta}/dictado-sin-pc-390.png` });
    out.sencilla = (await p.locator(".app.simple").count()) > 0;
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  await p.screenshot({ path: `${carpeta}/dictado-reposo-1280.png` });
  // Enviar sin haber parado.
  await p.fill(".pl-ac-campo", "Hazlo ");
  await graba();
  await oido();
  await foto("dictado-1280");
  await p.click(".pl-ac-enviar");
  await p.locator(".pl-ac-estado[data-e=ok]").waitFor();
  // Dictando se toca otro asunto: el chat no cambia hasta que acaba, y lo dictado no salta de uno a otro.
  await p.setViewportSize({ width: 390, height: 844 });
  await p.screenshot({ path: `${carpeta}/dictado-reposo-390.png` });
  await graba();
  await oido();
  await foto("dictado-390");
  await f.locator("#dos").click();
  await p.waitForTimeout(700);
  out.mientras = [await p.textContent(".pl-ac-sobre")];
  await p.click(".pl-ac .voz-btn");
  await f.locator("#dos").click();
  await sobre("dos");
  out.mientras.push((await p.textContent(".pl-ac-sobre")).replace("Sobre: ", ""));
  await p.waitForTimeout(1500);
  out.dos = await p.inputValue(".pl-ac-campo");
  await f.locator("#uno").click();
  await sobre("uno");
  out.uno = await p.inputValue(".pl-ac-campo");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
