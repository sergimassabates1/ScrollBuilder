// Sin el sí no sale nada: clave guardada sin consentimiento, «Llamar», y la casilla en Integraciones.
// Uso: node llamada_consentimiento_navegador.js <ruta de playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const contexto = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const p = await contexto.newPage();
  const errores = [];
  const fuera = []; // lo que el navegador intenta mandar a otro sitio
  p.on("pageerror", (e) => errores.push(String(e)));
  p.on("request", (r) => { if (!r.url().startsWith(base) && !/^(data|blob):/.test(r.url())) fuera.push(r.url()); });
  p.on("websocket", (w) => fuera.push(w.url()));
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForFunction(() => window.SBLLAMADA && window.SBLLLIVE && window.SBLLLIVE.llamar);
  await p.evaluate(() => window.BandejaExt.api("/api/integraciones/gemini", { metodo: "POST", cuerpo: { clave: "clave-de-prueba-4321" } }));
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.click(".cj-vista .ll-llamar");
  await p.waitForFunction(() => /tienes que dar tu sí/.test(document.body.innerText));
  const aviso = await p.locator(".ll-live").innerText();
  await p.screenshot({ path: `${carpeta}/consentimiento-sin-si.png` });
  await p.evaluate(() => window.SBLLLIVE.cerrar());
  await p.keyboard.press("Escape");
  await p.evaluate(() => window.SBT.setView("integraciones"));
  await p.setViewportSize({ width: 390, height: 1100 }); // que la casilla quepa en la captura
  await p.click('.in-card[data-id="gemini"]');
  const casilla = p.locator(".in-consiente input");
  const marcadaDeSerie = await casilla.isChecked();
  const texto = await p.locator(".in-consiente").innerText();
  // La casilla y el principio de su texto, a la vista.
  await p.locator(".in-consiente").evaluate((e) => e.scrollIntoView({ block: "center" }));
  await p.waitForTimeout(600); // la hoja termina de entrar
  await p.screenshot({ path: `${carpeta}/consentimiento-casilla.png` });
  await casilla.check();
  await p.click(".in-guardar");
  await p.waitForFunction(() => /Guardado/.test((document.querySelector(".in-res") || {}).textContent || ""));
  await p.click('.in-hoja .in-acts button:text-is("Probar")'); // ya con el sí, la prueba sí llega a Google
  await p.waitForFunction(() => /Conectado/.test((document.querySelector(".in-res") || {}).textContent || ""));
  await b.close();
  console.log(JSON.stringify({ aviso, texto, marcadaDeSerie, fuera, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
