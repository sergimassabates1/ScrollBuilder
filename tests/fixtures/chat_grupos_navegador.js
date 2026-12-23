// Chat por estado: rótulos y filas en su orden. Uso: node chat_grupos_navegador.js <ruta de playwright> <url>
// <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.locator('[data-view="chat"]:visible').first().click();
  await p.waitForSelector(".c-ses");
  const leer = () => p.evaluate(() => {
    const out = [];
    for (const e of document.querySelectorAll(".c-grp, .c-ses-tt")) {
      if (e.classList.contains("c-grp")) out.push([e.firstChild.textContent]);
      else out[out.length - 1].push(e.textContent);
    }
    return out;
  });
  const out = { antes: await leer(), etiquetas: await p.locator(".c-ses-fin").allTextContents() };
  await p.screenshot({ path: `${carpeta}/chat-grupos.png` });
  await p.locator(".c-ses", { hasText: "Informe" }).click(); // leerla la saca de «Terminado»
  await p.waitForSelector(".c-componer textarea");
  await p.locator('.nav-i[data-view="chat"]:visible, [data-view="chat"]:visible, .c-volver:visible, button[aria-label*="Volver"]:visible').first().click();
  await p.waitForSelector(".c-ses:visible");
  await p.waitForFunction(() => !document.querySelector('[data-grupo="terminado"]'), null, { timeout: 5000 }).catch(() => null);
  out.despues = await leer();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
