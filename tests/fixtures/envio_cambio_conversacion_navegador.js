// Enviar un mensaje y cambiar de conversación antes de que acabe el envío (el caso del dictado: «Enviar»
// espera a que termine la transcripción). Uso: node envio_cambio_conversacion_navegador.js <ruta de playwright>
// <url> <carpeta de capturas>. Última línea: JSON. Hay dos conversaciones, «Conversación A» y «Conversación B».
// El envío se retiene hasta que la B está abierta. El mensaje es de la A: no debe salir en la B.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await p.click('[data-view="chat"]');
  const abrir = async (titulo) => {
    await p.mouse.move(700, 450); // sin el ratón encima de la barra lateral: abierta, tapa la lista
    await p.locator(".c-ses", { hasText: titulo }).first().click();
    await p.waitForSelector(`.c-ses-fila.on .c-ses-tt:text("${titulo}")`, { timeout: 10000 });
    await p.waitForSelector(".c-componer textarea", { timeout: 10000 });
    await dormir(400);
  };
  const turnos = () => p.locator(".c-turnos").innerText();

  await abrir("Conversación A");
  let soltar;
  const abiertaB = new Promise((r) => { soltar = r; });
  await p.route("**/api/sesiones/*/mensajes", async (route) => {
    if (route.request().method() === "POST") await abiertaB;
    await route.continue();
  });
  await p.fill(".c-componer textarea", "mensaje de A");
  await p.press(".c-componer textarea", "Enter");
  await abrir("Conversación B"); // el envío de A sigue en vuelo
  soltar(); // ahora acaba el envío de A
  await dormir(1500);
  const out = { enB: await turnos(), textareaB: await p.inputValue(".c-componer textarea") };
  await p.screenshot({ path: `${carpeta}/envio-cambio-conversacion-b.png` });
  await quitar(p, "**/api/sesiones/*/mensajes");
  await abrir("Conversación A");
  out.enA = await turnos();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
