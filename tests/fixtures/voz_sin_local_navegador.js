// Sin el dictado local: la tarjeta da el comando para añadirlo (con «Copiar») y deja las opciones de nube.
// Uso: node voz_sin_local_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone", "clipboard-read", "clipboard-write"] })).newPage();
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
  await p.waitForTimeout(1200);
  await p.click(".c-componer .voz-btn");
  await p.waitForSelector(".vz-hoja .vz-orden", { timeout: 15000 });
  await p.waitForTimeout(600);
  await p.screenshot({ path: `${carpeta}/voz-sin-local.png` });
  await p.click(".vz-hoja .vz-copiar");
  const out = await p.evaluate(async () => {
    const boton = document.querySelector(".vz-copiar").getBoundingClientRect();
    return {
      copiado: await navigator.clipboard.readText(),
      nube: [...document.querySelectorAll(".vz-hoja button.vz-fila:not(:disabled) b")].map((x) => x.textContent),
      fuera: boton.right > innerWidth || document.documentElement.scrollWidth > innerWidth,
    };
  });
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
