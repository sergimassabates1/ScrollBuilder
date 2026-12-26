// Sin ningún proyecto, «Crear uno» abre un chat en el proyecto de los plugins, no en el chat sin proyecto.
// Uso: node crear_plugin_sin_proyecto.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  // La bienvenida va antes que la guía: aquí ya se saltó (se prueba en `bienvenida_navegador.js`).
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]");
  await p.evaluate(() => window.SBT.abrirMas());
  await p.click('#mas-host .mas-fila[data-view="plugins"]');
  await p.click(".pl-crear");
  await p.waitForSelector(".c-empresas .chip.on");
  const marcado = await p.locator(".c-empresas .chip.on").allTextContents();
  await p.screenshot({ path: `${carpeta}/crear-plugin-sin-proyecto.png` });
  const envio = p.waitForRequest((r) => r.url().endsWith("/api/sesiones") && r.method() === "POST");
  await p.locator(".c-texto, textarea").first().press("Control+Enter");
  const cuerpo = (await envio).postDataJSON();
  await b.close();
  console.log(JSON.stringify({ marcado, cuerpo, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
