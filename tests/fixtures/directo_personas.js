// «En directo» con varias personas por proyecto: qué siglas se ven en la fila plegada y si caben.
// Uso: node directo_personas.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: Number(ancho), height: 844 } });
  p.setDefaultTimeout(15000);
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => SBT.setView("directo"));
  await p.waitForFunction(() => document.querySelectorAll(".dx-co").length === 3);
  const filas = await p.evaluate(() => [...document.querySelectorAll(".dx-co")].map((d) => {
    const fila = d.querySelector("summary");
    const caja = (e) => e.getBoundingClientRect();
    const siglas = [...fila.querySelectorAll(".av")].filter((e) => e.offsetWidth);
    const nombre = caja(fila.querySelector("h3"));
    return {
      personas: Number.parseInt(fila.querySelector(".sub").textContent, 10),
      siglas: siglas.map((e) => e.textContent),
      sale: Math.max(...[...fila.querySelectorAll(".avs *")].filter((e) => e.offsetWidth).map((e) => caja(e).right)) - caja(fila).right,
      pisa: nombre.right - caja(siglas[0]).left,
      nombre: nombre.width,
      texto: (() => { const t = document.createRange(); t.selectNodeContents(fila.querySelector("h3")); return t.getBoundingClientRect().width; })(), // sin redondear: unas centésimas ya ponen «…»
    };
  }));
  // La vista se repinta sola: se desplaza en la página, de una vez (`scrollIntoViewIfNeeded` puede coger el nodo viejo).
  await p.evaluate(() => [...document.querySelectorAll(".dx-co")].at(-1).scrollIntoView({ block: "nearest" }));
  await p.screenshot({ path: `${carpeta}/directo-personas-${ancho}.png` });
  console.log(JSON.stringify(filas));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
