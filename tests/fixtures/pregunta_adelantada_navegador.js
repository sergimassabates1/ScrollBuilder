// Con el chat abierto, se escribe otra cosa (o no, con `solo`) y DESPUÉS el turno en marcha pregunta.
// Uso: node pregunta_adelantada_navegador.js <ruta de playwright> <url> <carpeta de capturas> <suelto|solo>.
// Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, modo] = [process.argv[3], process.argv[4], process.argv[5]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  const estados = () => p.locator(".con-hilo .pq-estado").allTextContents();
  const abrirChat = async () => {
    await p.evaluate(() => window.BandejaExt.abrirSesion("s1"));
    await p.waitForSelector(".con-hilo .turno", { timeout: 10000 });
  };
  const out = {};
  await abrirChat();
  if (modo === "suelto") {
    await p.fill('.con-hilo textarea[aria-label="Mensaje"]', "mejor otra cosa");
    await p.press('.con-hilo textarea[aria-label="Mensaje"]', "Enter");
  }
  await p.waitForSelector(".con-hilo .pq-estado", { state: "attached", timeout: 10000 });
  await dormir(500);
  out.enDirecto = await estados();
  await p.screenshot({ path: `${carpeta}/pregunta-directo-${modo}.png` });
  await p.reload();
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await abrirChat();
  await p.waitForSelector(".con-hilo .pq-estado", { state: "attached", timeout: 10000 });
  await dormir(500);
  out.trasRecargar = await estados();
  await p.evaluate(() => window.BandejaExt.irA("bandeja"));
  await dormir(1000);
  out.enFeed = await p.locator("[data-pregunta]:visible").evaluateAll((l) => [...new Set(l.filter((e) => !e.closest(".con-hilo")).map((e) => e.dataset.pregunta))]);
  await p.screenshot({ path: `${carpeta}/pregunta-feed-${modo}.png` });
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
