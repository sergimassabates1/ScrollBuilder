// Los títulos de día de la lista de conversaciones (SB-936-FECHA), a 390 px. Uso: node dia_lista_navegador.js
// <ruta de playwright> <url> <carpeta de capturas> <idioma>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.locator('[data-view="chat"]:visible').first().click();
  await p.waitForSelector(".c-grp.c-dia", { timeout: 10000 });
  const dias = await p.locator(".c-grp.c-dia").allTextContents();
  await p.screenshot({ path: `${carpeta}/dia-lista-${idioma}.png` });
  await b.close();
  console.log(JSON.stringify({ dias, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
