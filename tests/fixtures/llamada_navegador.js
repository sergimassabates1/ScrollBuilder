// La llamada en directo del paquete en un navegador real: micro falso de Chromium y la voz `falso`.
// Uso: node llamada_navegador.js <ruta de playwright> <url> <carpeta> <ticket>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ticket] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
  const contexto = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const p = await contexto.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(String(e)));
  // El token lo daría el proveedor: aquí es un ticket de la voz de prueba; todo lo demás es el núcleo real.
  await p.route("**/api/llamada/live/token", (r) => r.fulfill({ json: { token: ticket, ws: "/api/llamada/live/falso", modelo: "falso-live", usuario: { nombre: "Ana", tipo: "usuario" } } }));
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForFunction(() => window.SBLLLIVE && window.SBLLLIVE.llamar);
  await p.evaluate(() => window.SBLLLIVE.llamar());
  await p.waitForSelector('.ll-panel.ll-live[data-estado="escuchando"]');
  await p.waitForSelector(".ll-live-encargo", { timeout: 20000 });
  await p.waitForFunction(() => document.querySelectorAll(".ll-live-linea").length >= 2);
  const transcripcion = await p.$$eval(".ll-live-linea", (l) => l.map((x) => x.querySelector("b").textContent + x.querySelector("b + span").textContent));
  const encargo = await p.$eval(".ll-live-encargo-t b", (e) => e.textContent);
  const scripts = await p.$$eval('script[src*="/ext/llamada/"]', (s) => s.map((x) => x.getAttribute("src")));
  await p.screenshot({ path: `${carpeta}/llamada-en-directo.png` });
  await p.evaluate(() => window.SBLLLIVE.colgar());
  await b.close();
  console.log(JSON.stringify({ transcripcion, encargo, scripts, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
