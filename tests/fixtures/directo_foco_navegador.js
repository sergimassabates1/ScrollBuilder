// Al repintarse «En directo», quien usa el teclado no pierde el sitio: el foco vuelve al mismo control de «Tu equipo» y la
// tecla siguiente hace lo suyo. Uso: node directo_foco_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const rechazo = p.waitForEvent("console", (m) => /401/.test(m.text()));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await rechazo;
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("directo"));
  // Con las tareas automáticas apagadas la franja solo sale al pedirla, como al venir de Ajustes
  await p.waitForFunction(() => window.SBN_CONC);
  await p.evaluate(() => SBN_CONC.asomar(true));
  const asa = p.locator('[data-asa="techo"]');
  await asa.waitFor();
  const foco = () => p.evaluate(() => document.activeElement.dataset.asa || document.activeElement.tagName);
  const valor = async () => Number(await asa.getAttribute("aria-valuenow"));
  const guardado = (v) => p.waitForFunction(async (x) => Math.round((await BandejaExt.api("/api/concurrencia")).ajustes.techo * 100) === x, v);
  // Repintar y mirar, en la misma vuelta: dónde queda el foco y cuánto se ha desplazado la vista
  const repintar = () => p.evaluate(() => {
    const antes = document.querySelector("#content").scrollTop;
    SBT.render();
    return { foco: document.activeElement.dataset.asa || document.activeElement.tagName, movido: document.querySelector("#content").scrollTop - antes };
  });

  const out = {};
  await asa.focus();
  await p.keyboard.press("End");
  await guardado(100);
  out.tras = await repintar();
  await p.keyboard.press("ArrowLeft");
  out.tecla = await valor();
  // Con el cambio aún sin guardar: repintar no se lleva lo movido ni la tecla que viene detrás
  out.aMedias = await repintar();
  await p.keyboard.press("ArrowLeft");
  out.dos = await valor();
  await guardado(out.dos);
  // Con la vista desplazada lejos del control, recuperar el foco no la mueve
  await p.evaluate(() => { document.querySelector("#content").scrollTop = 0; });
  out.arriba = await repintar();
  // Quien ya se fue a otro sitio se queda donde está
  await p.evaluate(() => document.activeElement.blur());
  out.fuera = await repintar();
  await p.locator("button.top-aj").focus();
  await p.evaluate(() => SBT.render());
  out.cabecera = await foco();
  out.errores = errores;
  await ctx.close();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
