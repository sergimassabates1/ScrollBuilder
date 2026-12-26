// Ajustes › «Por proyecto»: subir imágenes con el cursor en la descripción. El aviso de un fallo se ve aunque se
// siga escribiendo, al acabar se puede guardar al primer toque y ninguna subida quita el cursor.
// Uso: node ajustes_proyecto_subida_navegador.js <playwright> <url> <carpeta> <usuario>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" })).newPage();
  p.setDefaultTimeout(8000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT);
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.waitForSelector('.pp [data-bloque="ide"]');
  await p.waitForTimeout(600);

  // Cada subida se retiene hasta que el guion la suelta, bien o mal
  const retenidas = [];
  await p.route("**/api/adjuntos?**", async (ruta) => {
    const vale = await new Promise((ok) => retenidas.push(ok));
    if (vale) await ruta.continue(); else await ruta.fulfill({ status: 500, json: {} });
  });
  const soltar = async (vale) => {
    for (let i = 0; i < 80 && !retenidas.length; i += 1) await p.waitForTimeout(50);
    retenidas.shift()(vale);
    await p.waitForTimeout(500);
  };
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
  const bloque = '.pp [data-bloque="ide"]';
  const area = p.locator(`${bloque} .pp-area`);
  const subir = (...nombres) => p.setInputFiles(`${bloque} input[type="file"]`, nombres.map((name) => ({ name, mimeType: "image/png", buffer: png })));
  const conCursor = () => p.evaluate(() => document.activeElement.classList.contains("pp-area"));
  const guardar = p.locator(`${bloque} .pp-guardar`);
  const res = {};

  // Con la subida en marcha se vuelve a la descripción, al final de lo escrito
  const volver = async () => { await area.click(); await p.keyboard.press("Control+End"); };

  // Falla y se sigue escribiendo: el aviso se ve
  await subir("a.png");
  await volver();
  await p.keyboard.type("Verde");
  await soltar(false);
  await p.keyboard.type(" y gris");
  res.fallo = { aviso: await p.textContent(`${bloque} .aj-aviso`), cursor: await conCursor(), texto: await area.inputValue() };

  // Con el cursor todavía en la descripción, al acabar bien se puede guardar al primer toque
  const elegirFuera = async (...nombres) => { // fuera del campo: se elige como se elige de verdad
    await p.locator(`${bloque} h3`).click();
    await p.waitForTimeout(600);
    await subir(...nombres);
    await volver();
  };
  await elegirFuera("b.png");
  await soltar(true);
  res.listo = { subir: await p.textContent(`${bloque} .pp-subir`), guardar: await guardar.isEnabled(), cursor: await conCursor() };
  if (res.listo.guardar) {
    await guardar.tap();
    await p.waitForSelector(`${bloque} .aj-aviso.ok`).catch(() => {});
  }

  // Dos imágenes: ni el final de la primera ni el principio de la segunda quitan el cursor
  await elegirFuera("c.png", "d.png");
  await soltar(true);
  await p.keyboard.type(", sin");
  await soltar(true);
  await p.keyboard.type(" sombras");
  res.dos = { cursor: await conCursor(), texto: await area.inputValue() };
  await p.locator(`${bloque} h3`).click(); // las miniaturas salen al dejar el campo
  await p.waitForTimeout(600);
  res.imagenes = await p.locator(`${bloque} .pp-ide-img`).count();
  await p.screenshot({ path: `${carpeta}/subida-390.png` });
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
