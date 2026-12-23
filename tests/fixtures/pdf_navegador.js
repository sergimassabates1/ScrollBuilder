// Un PDF de la tarjeta en el visor (con dedos de verdad, CDP, y con la rueda) y «Abrir aparte» con su enlace firmado.
// Uso: node pdf_navegador.js <ruta de playwright> <url> <carpeta de capturas> <visual en JSON>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, visual] = [process.argv[3], process.argv[4], JSON.parse(process.argv[5])];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const out = {}, errores = [];
  const entrar = async (opciones) => {
    const ctx = await b.newContext(opciones);
    const p = await ctx.newPage();
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("#root:not([hidden])");
    await dormir(600);
    await p.evaluate((v) => { const t = window.SBV.tarjeta(v, {}); t.el.id = "tarjeta-pdf"; Object.assign(t.el.style, { position: "relative", zIndex: 50 }); document.body.prepend(t.el); t.listo(v); }, visual);
    return { ctx, p };
  };
  const estado = (p) => p.evaluate(() => {
    const el = document.querySelector(".vis-full");
    if (!el) return { abierto: false };
    const m = el.querySelector(".vis-diapo").firstElementChild, t = m.style.transform || "";
    const z = /scale\(([\d.]+)\)/.exec(t), y = /translate\([-\d.e]+px, ([-\d.e]+)px\)/.exec(t);
    const tope = Math.max(0, (m.offsetHeight - el.querySelector(".vis-full-cuerpo").clientHeight) / 2);
    const c = el.querySelector(".vis-full-cuerpo").getBoundingClientRect();
    const enBlanco = [...el.querySelectorAll(".vis-hoja")].filter((x) => { const r = x.getBoundingClientRect(); return r.bottom > c.top + 1 && r.top < c.bottom - 1 && !(x.querySelector("img") || {}).naturalWidth; }).length;
    return { abierto: true, final: !!y && Number(y[1]) <= 1 - tope, zoom: z ? Number(z[1]) : 1, y: y ? Number(y[1]) : 0, pagina: el.querySelector(".vis-pagina").textContent, enBlanco };
  });
  const historial = (p) => p.evaluate(() => (history.state && history.state.sbVisual) || null);

  // En el móvil
  const { ctx, p } = await entrar({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const cdp = await ctx.newCDPSession(p);
  const dedo = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y, id: 0 }] });
  const arrastrar = async (y0, y1) => {
    await dedo("touchStart", 195, y0);
    for (let k = 1; k <= 10; k++) { await dedo("touchMove", 195, y0 + ((y1 - y0) * k) / 10); await dormir(16); }
    await dormir(120); // sin golpe: no hay inercia
    await dedo("touchEnd");
    await dormir(400);
  };
  const doble = async () => { for (let k = 0; k < 2; k++) { await dedo("touchStart", 195, 420); await dedo("touchEnd"); await dormir(80); } await dormir(450); };
  const abrir = async () => { await p.click("#tarjeta-pdf .vis-medio"); await p.waitForSelector(".vis-hojas[data-listo]"); await p.waitForFunction(() => { const i = document.querySelector(".vis-hoja img"); return i && i.naturalWidth; }); await dormir(300); };
  // La píldora «PDF»: en la tarjeta, en la miniatura y en la portada del Feed; no sin vista previa ni en una imagen.
  out.senal = await p.evaluate((v) => {
    const V = window.SBV, tarjeta = (x, o) => { const t = V.tarjeta(x, o); t.listo(x); return t.el; };
    const texto = (el) => { const s = el.querySelector(".vis-pdf"); return s ? s.textContent : null; };
    const sinVista = { ...v, vista: false };
    return { tarjeta: texto(tarjeta(v, {})), mini: texto(tarjeta(v, { compacta: true })), feed: texto(V.portada(v)),
      sinVista: [tarjeta(sinVista, {}), tarjeta(sinVista, { compacta: true }), V.portada(sinVista)].map(texto), imagen: texto(tarjeta({ ...v, clase: "imagen" }, {})) };
  }, visual);
  await abrir();
  out.abre = await estado(p);
  await p.screenshot({ path: `${carpeta}/pdf-abierto.png` });
  await arrastrar(650, 250);
  out.baja = await estado(p);
  await doble();
  out.ampliadoPdf = await estado(p);
  await p.screenshot({ path: `${carpeta}/pdf-ampliado.png` });
  await p.goBack(); await dormir(400);
  out.atrasPdf = await estado(p);
  await p.goBack(); await dormir(400);
  out.atrasOtraPdf = await estado(p);
  await abrir();
  for (let k = 0; k < 20 && !(await estado(p)).final; k++) await arrastrar(750, 100);
  out.final = await estado(p);
  await p.screenshot({ path: `${carpeta}/pdf-final.png` });
  await arrastrar(700, 400);
  out.cierraDedo = await estado(p);
  await abrir(); await doble();
  await p.click(".vis-cerrar"); await dormir(400);
  out.historialPdf = await historial(p);

  // Una imagen: atrás hace lo mismo
  await p.route(/\/api\/visuales\/a{32}$/, (r) => r.fulfill({ contentType: "image/svg+xml", body: '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="1600"><rect width="1200" height="1600" fill="#1baf7a"/></svg>' }));
  const imagen = async () => { await p.evaluate(() => window.SBV.abrir({ id: "a".repeat(32), clase: "imagen", titulo: "Pantalla" })); await dormir(500); await doble(); };
  await imagen();
  out.ampliadoImagen = await estado(p);
  await p.goBack(); await dormir(400);
  out.atrasImagen = await estado(p);
  await p.goBack(); await dormir(400);
  out.atrasOtraImagen = await estado(p);
  await imagen();
  await p.click(".vis-cerrar"); await dormir(400);
  out.historialImagen = await historial(p);

  // En el ordenador: la rueda, y «Abrir aparte»
  const pc = await entrar({ viewport: { width: 1280, height: 800 } });
  await pc.p.click("#tarjeta-pdf .vis-medio");
  await pc.p.waitForSelector(".vis-hojas[data-listo]");
  await pc.p.mouse.move(640, 450);
  for (let k = 0; k < 60; k++) { await pc.p.mouse.wheel(0, 400); await dormir(10); } // de un tirón, pasado el final
  await pc.p.waitForFunction(() => { const i = [...document.querySelectorAll('.vis-hoja')].pop().querySelector('img'); return i && i.naturalWidth; });
  out.ruedaLlega = await estado(pc.p);
  await pc.p.screenshot({ path: `${carpeta}/pdf-pc.png` });
  await dormir(400);
  for (let k = 0; k < 3; k++) { await pc.p.mouse.wheel(0, 120); await dormir(40); }
  await dormir(400);
  out.cierraRueda = await estado(pc.p);
  const pedidas = [];
  pc.ctx.on("response", (r) => { if (/\/api\/visuales\/[0-9a-f]{32}(\/enlace)?(\?t=|$)/.test(r.url())) pedidas.push({ ruta: r.url().replace(base, "/").replace(/[0-9a-f]{32}/, "<id>").replace(/t=.*/, "t=<firma>"), estado: r.status() }); });
  await Promise.all([pc.ctx.waitForEvent("page", { timeout: 8000 }), pc.p.click("#tarjeta-pdf a[target=_blank]")]);
  await dormir(1500);
  out.pedidas = pedidas;
  out.sinCookie = (await (await b.newContext()).request.get(`${base}api/visuales/${visual.id}`)).status();
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})();
