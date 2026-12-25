// Ajustes › «Por proyecto» cuando el guardado no recibe respuesta, y el foco al guardar con Intro.
// Uso: node ajustes_proyecto_espera_navegador.js <playwright> <url> <carpeta> <usuario>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })).newPage();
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
  await p.waitForSelector('.pp [data-bloque="git"]');
  await p.waitForTimeout(600);

  let colgar = true;
  await p.route(/\/api\/proyectos\/demo\/git$/, (ruta) => (colgar ? null : ruta.continue()));
  const boton = '.pp [data-bloque="git"] .pp-guardar';
  const foco = () => p.evaluate(() => {
    const x = document.activeElement;
    const bloque = x && x.closest("[data-bloque]");
    return bloque ? `${bloque.dataset.bloque}:${x.className}` : "fuera";
  });
  const res = {};
  await p.click('.pp .pp-gfila[data-c="push"] .aj-op[data-op="no"]');
  await p.focus(boton);
  await p.keyboard.press("Enter");
  await p.waitForSelector('.pp [data-bloque="git"] .aj-aviso.mal');
  res.aviso = await p.textContent('.pp [data-bloque="git"] .aj-aviso');
  res.boton = await p.textContent(boton);
  res.focoSinRespuesta = await foco();
  await p.screenshot({ path: `${carpeta}/sin-respuesta-390.png` });
  colgar = false;
  await p.keyboard.press("Enter"); // reintentar
  await p.waitForSelector('.pp [data-bloque="git"] .aj-aviso.ok');
  res.focoGuardado = await foco();
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
