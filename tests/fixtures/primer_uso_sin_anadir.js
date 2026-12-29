// Sin una config que se pueda editar: ni el paso de añadir ni «+» ni «Añadir una carpeta».
// Uso: node primer_uso_sin_anadir.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  let pedidos = 0;
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("request", (r) => { if (r.url().includes("/api/proyectos")) pedidos++; });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".pu-req", { state: "attached" });
  const pasos = await p.locator(".pu-n").allTextContents();
  await p.screenshot({ path: `${carpeta}/primer-uso-sin-anadir.png` });
  await p.locator(".pu button", { hasText: "Nueva conversación" }).click();
  await p.waitForSelector(".c-empresas .chip");
  const anadir = await p.locator(".c-proy-nuevo, .c-proy-menu button:has-text('Añadir')").count();
  await b.close();
  console.log(JSON.stringify({ pasos, anadir, pedidos, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
