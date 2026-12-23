// La ficha en pausa y la que quedó sin nadie ofrecen salida en un toque.
// Uso: node pausa_ficha_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 800 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  const ficha = () => p.evaluate(() => ({
    ficha: document.querySelector("#sheet-host .sheet").innerText,
    botones: [...document.querySelectorAll("#sheet-host .sh-acts button")].map((x) => x.textContent.trim()),
  }));
  const abrir = async (id) => {
    await p.goto(base + "#" + id);
    await p.reload();
    await p.waitForSelector('#sheet-host [data-act="tquien"][data-v="claude"].pri', { timeout: 10000 });
  };
  const out = {};
  await abrir("DEM-1");
  out.pausa = await ficha();
  await dormir(800);
  await p.screenshot({ path: carpeta + "/ficha-en-pausa.png" });
  await p.click('#sheet-host [data-act="tquien"][data-v="claude"]');
  await p.waitForSelector('#sheet-host [data-act="tquien"][data-v="claude"]', { state: "detached", timeout: 10000 });
  out.tras = await ficha();
  await abrir("DEM-2");
  out.suelta = await ficha();
  await dormir(800);
  await p.screenshot({ path: carpeta + "/ficha-sin-nadie.png" });
  await p.click('#sheet-host [data-act="tquien"][data-v="yo"]');
  await p.waitForSelector('#sheet-host [data-act="tquien"][data-v="claude"].pri', { state: "detached", timeout: 10000 });
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})();
