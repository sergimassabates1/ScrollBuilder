// La llamada en directo del paquete en un navegador real: micro falso de Chromium y la voz `falso`.
// Uso: node llamada_navegador.js <ruta de playwright> <url> <carpeta> <ticket> <llamada>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ticket] = [process.argv[3], process.argv[4], process.argv[5]];
const llamada = process.argv[6]; // el documento que el token de verdad habría creado: sin él no hay eventos ni audio

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const contexto = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const p = await contexto.newPage();
  const errores = [];
  const audios = [];
  p.on("response", async (r) => { if (r.url().includes("/api/llamada/live/audio")) audios.push(await r.json()); });
  p.on("pageerror", (e) => errores.push(String(e)));
  // El token lo daría el proveedor: aquí es un ticket de la voz de prueba; todo lo demás es el núcleo real.
  await p.route("**/api/llamada/live/token", (r) => r.fulfill({ json: { token: ticket, ws: "/api/llamada/live/falso", modelo: "falso-live", llamada, usuario: { nombre: "Ana", tipo: "usuario" } } }));
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForFunction(() => window.SBLLAMADA && window.SBLLLIVE && window.SBLLLIVE.llamar);
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.waitForSelector(".cj-vista .ll-llamar");
  await p.waitForFunction(() => document.querySelectorAll(".cj-vista select.ll-modelo option").length === 3);
  const modelos = await p.$$eval(".cj-vista select.ll-modelo option", (os) => os.map((o) => o.textContent));
  const herramientas = await p.waitForFunction(() => !!window.SBLLLIVE_HERR).then(() => true);
  await p.screenshot({ path: `${carpeta}/llamada-boton.png` });
  await p.click(".cj-menu-cab .cj-menu-b");
  await p.waitForSelector(".cj-menu-voz select.ll-modelo");
  await p.screenshot({ path: `${carpeta}/llamada-selector.png` });
  await p.click(".cj-menu-cab .cj-menu-b");
  await p.click(".cj-vista .ll-llamar");
  await p.waitForSelector('.ll-panel.ll-live[data-estado="escuchando"]');
  await p.screenshot({ path: `${carpeta}/llamada-flotante.png` });
  await p.evaluate(() => window.SBLLLIVE.ponerModo("completa")); // en el móvil nace como pastilla
  await p.waitForSelector(".ll-live-encargo", { timeout: 20000 });
  await p.waitForFunction(() => document.querySelectorAll(".ll-live-linea").length >= 2);
  const transcripcion = await p.$$eval(".ll-live-linea", (l) => l.map((x) => x.querySelector("b").textContent + x.querySelector("b + span").textContent));
  const encargo = await p.$eval(".ll-live-encargo-t b", (e) => e.textContent);
  const scripts = await p.$$eval('script[src*="/ext/llamada/"]', (s) => s.map((x) => x.getAttribute("src")));
  await p.screenshot({ path: `${carpeta}/llamada-en-directo.png` });
  // Las cartas por voz: hasta que la voz acaba su guion.
  await p.waitForFunction(() => [...document.querySelectorAll(".ll-live-linea")].some((x) => x.textContent.includes("Listo.")), null, { timeout: 45000 });
  await p.screenshot({ path: `${carpeta}/llamada-cartas.png` });
  await p.evaluate(() => window.SBLLAMADA.colgar());
  await p.waitForSelector(".ll-live-guardada");
  await p.screenshot({ path: `${carpeta}/llamada-colgada.png` });
  await p.waitForTimeout(1500); // la subida del audio y lo retenido por voz salen al colgar
  await p.evaluate(() => window.SBLLLIVE.cerrar());
  await p.keyboard.press("Escape"); // el Feed a pantalla completa tapa las pestañas
  await p.screenshot({ path: `${carpeta}/llamada-despues.png` });
  // El registro: apartado «Llamadas» de «Reuniones».
  await p.evaluate(() => window.SBT.setView("reunion"));
  await p.getByRole("tab", { name: "Llamadas" }).click();
  await p.locator('[data-registro="llamadas"] .rn-filas button').first().click();
  await p.getByRole("heading", { name: "Conversación" }).waitFor();
  const registro = await p.locator('[data-registro="llamadas"] .rn-det').innerText();
  await p.screenshot({ path: `${carpeta}/llamada-registro.png` });
  await p.goto(`${base}#llamadas-afinar`);
  await p.waitForSelector(".llv-item");
  const afinar = await p.locator(".llv").innerText();
  await b.close();
  console.log(JSON.stringify({ transcripcion, encargo, scripts, errores, modelos, herramientas, registro, afinar, audios }));
})().catch((e) => { console.error(e); process.exit(1); });
