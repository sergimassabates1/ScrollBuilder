// «Volver atrás» tras una vuelta cortada: se deshace con un toque y queda el estado normal.
// Uso: node ajustes_versiones_cortada_navegador.js <playwright> <url> <carpeta> <usuario> <ancho> <alto>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho, alto] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const errores = [];
  // Cada entrada es una visita nueva: lo que ve quien abre Ajustes en ese momento.
  const entrar = async () => {
    const ctx = await b.newContext({ viewport: { width: Number(ancho), height: Number(alto) }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" });
    p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', usuario);
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("[data-view]", { state: "attached" });
    await p.waitForFunction(() => window.SBT);
    await p.evaluate(() => window.SBN.irAAjustes("versiones"));
    await p.waitForSelector(`${bloque} .pp-vv-volver`);
  };
  const bloque = '.pp [data-bloque="versiones"]';
  let p;
  await entrar();
  const ver = async (nombre) => {
    await p.waitForTimeout(500);
    await p.locator(bloque).scrollIntoViewIfNeeded();
    await p.screenshot({ path: `${carpeta}/${nombre}-${ancho}.png` });
    return (await p.textContent(bloque)).replace(/\s+/g, " ");
  };
  const res = { cortada: await ver("cortada") };
  await p.click(`${bloque} .pp-vv-volver`);
  await p.waitForSelector(`${bloque} .aj-aviso`);
  res.deshecha = await ver("deshecha");
  await entrar();
  res.alVolverAEntrar = await ver("al-volver-a-entrar");
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
