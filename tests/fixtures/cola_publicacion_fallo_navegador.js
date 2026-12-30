// Encender la cola cuando el equipo no puede: se dice el motivo y sigue apagada.
// Uso: node cola_publicacion_fallo_navegador.js <playwright> <url> <carpeta> <usuario>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, , usuario] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 900 }, deviceScaleFactor: 2 })).newPage();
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
  const si = `${bloque} .pp-gfila:nth-child(1) .aj-op[data-op="si"]`;
  await p.click(si);
  await p.waitForSelector(`${bloque} .aj-error`);
  const res = { aviso: await p.textContent(`${bloque} .aj-error`), encendida: await p.getAttribute(si, "aria-checked") };
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
