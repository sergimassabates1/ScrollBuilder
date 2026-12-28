// El primer mensaje de una conversación nueva falla al instante (sin `claude`). Uso:
// node fallo_al_instante_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
// La respuesta del envío se retrasa: el run ya ha fallado cuando la web abre el directo.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const pendientes = new Set(); // para decir qué se quedó sin llegar si la captura no sale
  p.on("request", (r) => pendientes.add(r));
  p.on("requestfinished", (r) => pendientes.delete(r));
  p.on("requestfailed", (r) => pendientes.delete(r));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await p.click('[data-view="chat"]');
  await p.route("**/api/sesiones", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const respuesta = await route.fetch(); // el PC ya lo tiene, con el run «queued»
    await dormir(800); // lo bastante para que falle antes de que la web escuche
    await route.fulfill({ response: respuesta });
  });
  await p.getByRole("button", { name: /Nueva conversación/ }).first().click();
  await p.fill(".c-componer textarea", "hola");
  await p.press(".c-componer textarea", "Enter");
  await p.waitForSelector(".c-turnos .turno", { timeout: 10000 });
  await p.waitForSelector(".c-turnos .t-error", { timeout: 5000 }).catch(() => null);
  const hilo = await p.locator(".c-turnos").innerText();
  await p.screenshot({ path: `${carpeta}/fallo-al-instante.png` }).catch((e) => {
    console.error(`sin contestar: ${[...pendientes].map((r) => r.url()).join(" ") || "nada"}`);
    throw e;
  });
  console.log(JSON.stringify({ hilo, errores }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
