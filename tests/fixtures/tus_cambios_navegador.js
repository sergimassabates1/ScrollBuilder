// «Tus cambios»: se llega desde el aviso del Feed y desde Ajustes, se ven los grupos y se abre lo parado.
// Uso: node tus_cambios_navegador.js <playwright> <url> <carpeta> <usuario> <ancho> <alto>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho, alto] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: Number(alto) }, deviceScaleFactor: 2, hasTouch: Number(ancho) < 500 })).newPage();
  p.setDefaultTimeout(30000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT);
  await p.evaluate(() => window.SBT.setView("cartas"));
  const enlace = p.getByRole("button", { name: "Ver tus cambios" });
  await enlace.first().waitFor();
  await p.screenshot({ path: `${carpeta}/aviso-${ancho}.png` });
  await enlace.first().click();
  await p.waitForSelector(".tc-caja");
  await p.waitForTimeout(300);
  const res = {
    grupos: await p.$$eval(".tc-grupo>.c-grp", (ns) => ns.map((n) => n.textContent)),
    texto: await p.textContent(".tc"),
    // Lo parado y lo que se publica, sin desplazar.
    arriba: await p.$$eval(".tc-parado,.tc-publicando", (ns) => ns.every((n) => n.getBoundingClientRect().bottom <= window.innerHeight - 56)),
  };
  await p.screenshot({ path: `${carpeta}/tus-cambios-${ancho}x${alto}.png` });
  await p.click(".tc-parado .tc-cab");
  res.abierta = await p.textContent(".tc-parado .tc-det");
  await p.screenshot({ path: `${carpeta}/tus-cambios-abierta-${ancho}.png` });
  res.antes = await p.$$eval(".tc-hecho", (ns) => ns.length);
  await p.click(".tc-mas");
  res.despues = await p.$$eval(".tc-hecho", (ns) => ns.length);
  await p.click(".tc-parado .tc-det button:has-text('Volver a probar')");
  await p.waitForFunction(() => !document.querySelector(".tc-parado"));
  res.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.click('.pp [data-bloque="cola"] button:has-text("Ver tus cambios")');
  await p.waitForSelector(".tc-caja");
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
