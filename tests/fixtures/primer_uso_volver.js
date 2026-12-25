// Quien ya tiene proyectos y conversaciones no ve la guía; con `?guia`, sí, y solo esa vez.
// Uso: node primer_uso_volver.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 844 } })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const listo = () => p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await listo();
  const sin = await p.locator(".pu").count();
  await p.evaluate(() => sessionStorage.setItem("sb-sesion", "s0")); // venía leyendo una conversación
  await p.goto(`${base}?guia`);
  await listo();
  await p.waitForSelector(".pu");
  const con = await p.locator(".pu").count();
  const caja = await p.locator(".pu h2").boundingBox();
  const aLaVista = !!caja && caja.y >= 0 && caja.y < 844;
  await p.screenshot({ path: `${carpeta}/guia-pedida-${ancho}.png` });
  await p.reload();
  await listo();
  const trasRecargar = await p.locator(".pu").count();
  await b.close();
  console.log(JSON.stringify({ sin, con, aLaVista, trasRecargar, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
