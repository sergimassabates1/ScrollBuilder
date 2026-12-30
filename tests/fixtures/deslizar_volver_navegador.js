// Deslizar a la derecha dentro de una conversación vuelve a la lista (móvil, toques de verdad por CDP).
// Uso: node deslizar_volver_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const p = await ctx.newPage();
  const cdp = await ctx.newCDPSession(p);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('.bbar [data-view="chat"]', { timeout: 10000 });
  await p.tap('.bbar [data-view="chat"]');
  const out = {};
  const hilo = async () => (await p.locator(".chat.con-hilo").count()) > 0;
  const limpio = () => p.evaluate(() => !document.querySelector(".chat.deslizando") && !document.querySelector(".c-hilo").style.transform);
  const abrir = async () => {
    await p.locator(".c-ses", { hasText: "Conversación A" }).first().tap();
    await p.waitForSelector(".chat.con-hilo .c-componer textarea", { timeout: 10000 });
    await dormir(400);
  };
  const toque = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" || type === "touchCancel" ? [] : [{ x, y }] });
  const deslizar = async ([x0, y0], [x1, y1], { ms = 400, pasos = 10, amedias } = {}) => {
    await toque("touchStart", x0, y0);
    for (let i = 1; i <= pasos; i++) { await toque("touchMove", x0 + ((x1 - x0) * i) / pasos, y0 + ((y1 - y0) * i) / pasos); await dormir(ms / pasos); }
    if (amedias) await amedias();
    await toque("touchEnd");
    await dormir(900);
  };

  await p.waitForSelector(".c-ses", { timeout: 10000 });
  await abrir();
  out.abierta = await hilo();
  await deslizar([60, 400], [120, 400], { ms: 800 });
  out.cortoSeQueda = (await hilo()) && (await limpio());
  await deslizar([200, 300], [230, 600]);
  out.verticalSeQueda = (await hilo()) && (await limpio());
  await deslizar([300, 400], [60, 400]);
  out.izquierdaSeQueda = (await hilo()) && (await limpio());
  await deslizar([8, 400], [300, 400]);
  out.bordeVuelve = !(await hilo()) && (await limpio()); // desde el borde también vuelve (volver.js)
  await abrir();
  const c = await p.locator(".c-componer textarea").boundingBox();
  await deslizar([c.x + 20, c.y + 15], [c.x + 280, c.y + 15]);
  out.cuadroSeQueda = (await hilo()) && (await limpio());
  await p.evaluate(() => {
    const d = document.createElement("div");
    d.id = "ancho"; d.style.cssText = "overflow-x:auto;height:60px"; d.innerHTML = '<div style="width:2000px;height:50px"></div>';
    document.querySelector(".c-turnos").prepend(d); document.querySelector(".c-turnos").scrollTop = 0; d.scrollLeft = 900;
  });
  const a = await p.locator("#ancho").boundingBox();
  await deslizar([80, a.y + 25], [330, a.y + 25]);
  out.porDentroSeQueda = (await hilo()) && (await limpio());
  await p.evaluate(() => document.querySelector("#ancho").remove());
  await deslizar([60, 400], [330, 410], {
    amedias: async () => {
      out.listaDebajo = await p.locator(".c-ses").first().isVisible();
      await p.screenshot({ path: `${carpeta}/deslizar-a-medias.png` });
    },
  });
  out.vuelve = !(await hilo()) && (await limpio()) && (await p.locator(".c-ses").first().isVisible());
  await p.screenshot({ path: `${carpeta}/deslizar-lista.png` });
  await abrir();
  await deslizar([60, 400], [150, 400], { ms: 30, pasos: 3 });
  out.rapidoVuelve = !(await hilo()) && (await limpio());
  await abrir();
  out.reabre = await hilo();
  // Claude escribiendo: el párrafo bajo el dedo se repinta (sale del documento) a mitad del gesto.
  const parrafo = () => p.evaluate(() => {
    let d = document.querySelector("#vivo");
    if (!d) { d = document.createElement("div"); d.id = "vivo"; document.querySelector(".c-turnos").prepend(d); }
    const x = document.createElement("p"); x.textContent = "Texto que llega en directo"; d.replaceChildren(x);
  });
  await parrafo();
  const v = await p.locator("#vivo p").boundingBox();
  const y = v.y + v.height / 2;
  await toque("touchStart", 60, y); await parrafo(); await toque("touchEnd"); // un toque suelto no deja nada a medias
  await dormir(400);
  await toque("touchStart", 60, y);
  for (const x of [80, 100, 120]) await toque("touchMove", x, y);
  await parrafo();
  await toque("touchCancel", 0, 0);
  await dormir(600);
  out.canceladoSeQueda = (await hilo()) && (await limpio());
  await toque("touchStart", 60, y);
  for (const x of [80, 120, 160]) await toque("touchMove", x, y);
  await parrafo();
  for (const x of [220, 280, 330]) await toque("touchMove", x, y);
  await toque("touchEnd");
  await dormir(900);
  out.escribiendoVuelve = !(await hilo()) && (await limpio());
  await abrir();
  await p.evaluate(() => {
    const d = document.createElement("div");
    d.id = "carrusel"; d.style.cssText = "overflow-x:auto;scroll-snap-type:x mandatory;height:60px"; d.innerHTML = '<div style="width:900px;height:50px"></div>';
    document.querySelector(".c-turnos").prepend(d);
  });
  const k = await p.locator("#carrusel").boundingBox();
  await deslizar([60, k.y + 25], [330, k.y + 25]);
  out.carruselSeQueda = (await hilo()) && (await limpio());
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
