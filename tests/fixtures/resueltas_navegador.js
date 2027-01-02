// Una fallida que se cerró sola sale en la limpieza con su motivo y se deshace de un toque.
// Uso: node resueltas_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 844 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => SBT.setView("directo"));
  const linea = p.locator("#dx-sec-limpieza");
  await linea.locator("summary").click();
  await linea.locator(".limp-hechas").click();
  const fila = linea.locator(".limp-fila.hecha");
  await fila.waitFor();
  const texto = await fila.innerText();
  const cabe = await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  await fila.evaluate((n) => n.scrollIntoView({ block: "center" }));
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/resueltas-${ancho}.png` });
  await fila.locator("button").click();
  await fila.waitFor({ state: "detached" });
  await b.close();
  console.log(JSON.stringify({ texto, cabe, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
