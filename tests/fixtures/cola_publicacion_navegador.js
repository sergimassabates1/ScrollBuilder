// Ajustes › «Por proyecto» › Publicar lo aprobado: encender, apagar la revisión y ver lo apartado.
// Uso: node cola_publicacion_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 900 }, deviceScaleFactor: 2 })).newPage();
  p.setDefaultTimeout(30000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT);
  await p.evaluate(() => window.SBT.setView("ajustes"));
  const bloque = '.pp [data-bloque="cola"]';
  await p.waitForSelector(`${bloque} .pp-gfila`);
  const marcada = (n) => p.getAttribute(`${bloque} .pp-gfila:nth-child(${n}) .aj-op[data-op="si"]`, "aria-checked");
  const res = { apagada: await p.textContent(bloque), filasApagada: await p.locator(`${bloque} .pp-gfila`).count() };
  await p.locator(bloque).screenshot({ path: `${carpeta}/cola-apagada-${ancho}.png` });
  await p.click(`${bloque} .pp-gfila:nth-child(1) .aj-op[data-op="si"]`);
  await p.waitForFunction((s) => document.querySelector(s).getAttribute("aria-checked") === "true",
    `${bloque} .pp-gfila:nth-child(1) .aj-op[data-op="si"]`);
  await p.waitForSelector(`${bloque} input.pp-input`);
  res.antes = [await marcada(1), await marcada(2)];
  res.avisosAntes = await marcada(3);
  res.ayudas = await p.locator(`${bloque} .aj-ayuda:visible`).count();
  res.anchoPruebas = await p.evaluate((s) => document.querySelector(`${s} input.pp-input`).getBoundingClientRect().width
    / document.querySelector(s).getBoundingClientRect().width, bloque);
  await p.fill(`${bloque} input.pp-input`, "./ci-local.sh");
  await p.press(`${bloque} input.pp-input`, "Tab");
  await p.waitForTimeout(500);
  await p.click(`${bloque} .pp-gfila:nth-child(3) .aj-op[data-op="no"]`);
  await p.waitForFunction((s) => document.querySelector(s).getAttribute("aria-checked") === "false",
    `${bloque} .pp-gfila:nth-child(3) .aj-op[data-op="si"]`);
  res.despues = [await marcada(1), await marcada(2)];
  res.avisosDespues = await marcada(3);
  res.texto = await p.textContent(bloque);
  await p.locator(bloque).scrollIntoViewIfNeeded();
  await p.locator(bloque).screenshot({ path: `${carpeta}/cola-${ancho}.png` });
  res.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
