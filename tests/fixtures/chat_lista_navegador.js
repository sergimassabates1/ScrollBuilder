// Pulsar «Chat» desde otra vista abre la lista de conversaciones, no la última abierta (el bucle del
// historial). Uso: node chat_lista_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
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
  const out = {};
  const hilo = async () => (await p.locator(".con-hilo").count()) > 0; // chat con conversación abierta
  const abrir = async (titulo) => {
    await p.mouse.move(700, 450);
    await p.locator(".c-ses", { hasText: titulo }).first().click();
    await p.waitForSelector(`.c-ses-fila.on .c-ses-tt:text("${titulo}")`, { timeout: 10000 });
    await p.waitForSelector(".c-componer textarea", { timeout: 10000 });
    await dormir(300);
  };

  await p.click('[data-view="chat"]');
  await p.waitForSelector(".c-ses", { timeout: 10000 });
  out.listaAlEntrar = !(await hilo());
  await abrir("Conversación A");
  out.abierta = await hilo();
  // El bucle: con una abierta, a otra vista y vuelta a Chat -> lista.
  await p.click('.nav-i[data-view="bandeja"]');
  await dormir(300);
  out.sbSesionRecordada = await p.evaluate(() => sessionStorage.getItem("sb-sesion"));
  await p.click('.nav-i[data-view="chat"]');
  await p.waitForSelector(".c-ses", { timeout: 10000 });
  await dormir(300);
  out.listaTrasVolver = !(await hilo());
  out.sbSesionTrasVolver = await p.evaluate(() => sessionStorage.getItem("sb-sesion"));
  out.filaMarcada = await p.locator(".c-ses-fila.on").count();
  await p.screenshot({ path: `${carpeta}/chat-lista-tras-volver.png` });
  // Pulsar Chat estando ya dentro de una conversación: también a la lista.
  await abrir("Conversación B");
  await p.click('.nav-i[data-view="chat"]');
  await dormir(500);
  out.listaDesdeDentro = !(await hilo());
  // Recargar dentro de una conversación puede reabrirla.
  await abrir("Conversación A");
  await p.reload();
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await dormir(1200);
  out.recargaReabre = await hilo();
  // La voz: «ve a chat» (BandejaExt.irA) desde una conversación abierta -> lista.
  await p.click('.nav-i[data-view="bandeja"]');
  await dormir(300);
  await p.evaluate(() => window.BandejaExt.irA("chat"));
  await dormir(500);
  out.listaPorVoz = !(await hilo()) && (await p.locator(".c-ses").count()) > 0;
  // A una conversación concreta se llega desde la lista (y desde «abrirSesion»: Ver en el chat, voz).
  await p.click('.nav-i[data-view="bandeja"]');
  await dormir(300);
  await p.evaluate(() => window.BandejaExt.abrirSesion("sa"));
  await dormir(600);
  out.abrirSesionAbre = await hilo();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
