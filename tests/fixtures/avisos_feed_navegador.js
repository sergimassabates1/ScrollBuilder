// El «(2)» del título, el número del icono y Ajustes › Avisos, en un navegador real:
// node avisos_feed_navegador.js <playwright> <url> <carpeta de capturas>
// Última línea: JSON con lo visto. Datos ficticios de test_web_avisos_feed_navegador.py.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.addInitScript(() => {
    window.__sbDeshacerMs = 300;
    window.__icono = [];
    navigator.setAppBadge = async (n) => { window.__icono.push(n); };
    navigator.clearAppBadge = async () => { window.__icono.push(0); };
    // La pestaña «se oculta» sin esperar 30 s de verdad: el reloj de la página corre más deprisa.
    window.__oculta = false;
    Object.defineProperty(document, "hidden", { get: () => window.__oculta });
    Object.defineProperty(document, "visibilityState", { get: () => (window.__oculta ? "hidden" : "visible") });
    const real = window.setTimeout;
    window.setTimeout = (f, ms, ...r) => real(f, window.__oculta && ms > 5000 ? 300 : ms, ...r);
    const ahora = Date.now.bind(Date);
    let extra = 0;
    Date.now = () => ahora() + extra;
    window.__adelantar = (ms) => { extra += ms; };
  });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  res.sinEntrar = await p.title();
  await p.click("button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.locator(".cj-post").first().waitFor();
  const titulo = (n) => p.waitForFunction((x) => document.title.startsWith(x), n ? `(${n}) ` : "Scroll", { timeout: 8000 }).then(() => true, () => false);
  // Al abrir el Feed se ven las dos: ni título ni icono cuentan nada, y siguen en el Feed.
  res.vistas = await titulo(0);
  res.quedan = await p.locator(".cj-post").count();
  res.permiso = await p.evaluate(() => Notification.permission);
  await p.locator(".cj-post", { hasText: "Informe de ventas" }).locator('button[data-resp="aceptar"]').click();
  // Con la pestaña oculta y sin permiso de avisos, algo nuevo cambia el título: cuenta solo lo nuevo.
  await p.evaluate(() => { window.__oculta = true; document.dispatchEvent(new Event("visibilitychange")); window.__adelantar(31000); });
  res.nueva = (await p.request.get(`${URL.replace(/\/$/, "")}/api/prueba/nueva`)).status();
  await p.evaluate(() => window.__adelantar(31000));
  res.oculta = await titulo(1);
  res.icono = await p.evaluate(() => [...window.__icono]);
  // Al volver al Feed ya está vista: el icono y el título se quedan sin número.
  res.alVolver = await p.evaluate(() => { window.__icono.length = 0; window.__oculta = false; document.dispatchEvent(new Event("visibilitychange")); return window.__icono.at(-1); });
  res.trasVolver = await titulo(0);

  // Ajustes: el botón de instalar sale cuando el navegador lo ofrece.
  await p.evaluate(() => { const e = new Event("beforeinstallprompt", { cancelable: true }); e.prompt = async () => { window.__instalada = true; }; e.userChoice = Promise.resolve({ outcome: "accepted" }); window.dispatchEvent(e); });
  await p.evaluate(() => window.SBT.setView("ajustes"));
  const caja = p.locator(".aj-avisos");
  await caja.waitFor();
  await caja.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${OUT}/ajustes-avisos-390.png` });
  res.ajustes = await caja.innerText();
  res.barra = await p.evaluate(() => (document.querySelector('.bb-i[data-view="cartas"] .bb-cnt') || {}).textContent || "");
  await caja.getByRole("button", { name: "Instalar la app" }).click({ timeout: 3000 });
  res.instalada = await p.evaluate(() => window.__instalada === true);
  res.botonFuera = (await caja.getByRole("button", { name: "Instalar la app" }).count()) === 0;
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
