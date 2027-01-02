// La primera vez que se dicta, con el modelo aún bajándose: se espera con el audio y el texto llega solo.
// Uso: node voz_primera_vez_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("chat"));
  await p.locator(".c-ses", { hasText: "Conversación A" }).first().click();
  await p.click(".c-componer .voz-btn");
  await p.waitForSelector('.c-componer .voz-caja[data-voz="grabando"]');
  await p.waitForTimeout(1500);
  await p.click(".c-componer .voz-btn");
  const out = { avisos: [] };
  const mirar = setInterval(async () => {
    const vistos = await p.$$eval("[role=status],[role=alert]", (xs) => xs.filter((x) => x.checkVisibility()).map((x) => x.innerText).filter(Boolean)).catch(() => []);
    for (const v of vistos) if (!out.avisos.includes(v)) out.avisos.push(v);
  }, 150);
  await p.locator(".pend-fila", { hasText: "descargar la voz" }).waitFor({ timeout: 15000 });
  out.tira = await p.locator(".pend-fila").first().innerText();
  // El servidor deja de contestar: el último porcentaje no se queda escrito como si siguiera bajando.
  await p.route("**/api/voz/config", (route) => route.abort());
  await p.locator(".pend-fila", { hasText: "al volver la conexión" }).waitFor({ timeout: 8000 });
  out.tiraSinPc = await p.locator(".pend-fila").first().innerText();
  await quitar(p, "**/api/voz/config");
  await p.waitForTimeout(700);
  out.libre = await p.evaluate(() => document.querySelector(".c-componer .voz-caja").dataset.voz === "reposo" && !document.querySelector(".c-componer .voz-btn").disabled);
  await p.screenshot({ path: `${carpeta}/voz-primera-vez.png` });
  // Lo que se escribe mientras tanto se ve: la tira no lo pisa en ninguna pantalla.
  await p.fill(".c-componer textarea", "escribo otra cosa ");
  out.pisa = [];
  for (const [width, height] of [[1280, 800], [375, 667], [390, 844]]) {
    await p.setViewportSize({ width, height });
    await p.waitForTimeout(300);
    out.pisa.push(await p.evaluate(() => {
      const tira = document.querySelector("#pend-envio").getBoundingClientRect(), caja = document.querySelector(".c-componer textarea").getBoundingClientRect();
      return tira.bottom > caja.top || tira.top < 0;
    }));
  }
  await p.screenshot({ path: `${carpeta}/voz-primera-vez.png` });
  if (process.argv[5] === "falla") {
    await p.locator(".pend-fila", { hasText: "Reenviar" }).waitFor({ timeout: 20000 }); // el audio no se pierde
    await p.waitForTimeout(500);
  } else await p.waitForFunction(() => /verdad/.test(document.querySelector(".c-componer textarea").value), null, { timeout: 20000 });
  clearInterval(mirar);
  out.texto = await p.inputValue(".c-componer textarea");
  out.tarjetas = await p.locator(".vz-hoja").count();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
