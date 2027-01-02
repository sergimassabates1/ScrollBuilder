// Con el ordenador apagado, el móvil lo dice y vuelve solo:
// node pc_apagado_navegador.js <playwright> <url> <carpeta de capturas>. Última línea: JSON. Datos ficticios.
// Un puente TCP hace de ordenador: apagado (no acepta), túnel caído (530) o encendido.
const net = require("net");
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const destino = Number(new global.URL(URL).port);
const res = { errores: [] };
let modo = "encendido";
const abiertas = new Set();
const puente = net.createServer((c) => {
  abiertas.add(c);
  c.on("close", () => abiertas.delete(c));
  c.on("error", () => null);
  if (modo === "apagado") return c.destroy();
  if (modo === "tunel") return c.once("data", () => c.end("HTTP/1.1 530 Tunnel\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"));
  const s = net.connect(destino, "127.0.0.1");
  s.on("error", () => c.destroy());
  c.on("close", () => s.destroy());
  c.pipe(s).pipe(c);
});
const poner = (m) => { modo = m; for (const c of abiertas) c.destroy(); };

(async () => {
  await new Promise((r) => puente.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${puente.address().port}/`;
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(20000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  const titulo = p.locator("main h1", { hasText: "Tu ordenador no contesta" });
  const app = p.locator("#app, .app").first();
  await p.goto(base);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await app.waitFor();
  await p.waitForFunction(() => !!navigator.serviceWorker.controller);

  poner("apagado");
  await p.reload();
  await titulo.waitFor();
  res.apagado = true;
  res.sinBarra = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  await p.screenshot({ path: `${OUT}/pc-apagado-390.png` });
  await p.emulateMedia({ colorScheme: "dark" });
  await p.screenshot({ path: `${OUT}/pc-apagado-oscuro-390.png` });
  await p.setViewportSize({ width: 1280, height: 800 });
  await p.emulateMedia({ colorScheme: "light" });
  await p.screenshot({ path: `${OUT}/pc-apagado-1280.png` });
  await p.setViewportSize({ width: 390, height: 844 });
  res.guardado = await p.evaluate(async () => (await caches.keys()).length);

  // una web privada no es cosa de la app: se ve lo que diga el navegador
  const otra = await ctx.newPage();
  res.privada = await otra.goto(`${base}w/demo/`).then(() => otra.locator("main h1").count(), () => 0);
  await otra.close();

  // vuelve solo, sin tocar nada
  poner("encendido");
  await app.waitFor();
  res.vuelve = await titulo.count() === 0;

  poner("tunel");
  await p.reload();
  await titulo.waitFor();
  res.tunel = true;
  poner("encendido");
  await p.click("text=Reintentar ahora");
  await app.waitFor();
  res.boton = await titulo.count() === 0;

  console.log(JSON.stringify(res));
  await b.close();
  puente.close();
  poner("apagado");
})().catch((e) => { console.error(e); process.exit(1); });
