// Los avisos vienen encendidos: el primer toque pide el permiso; se apagan en Ajustes y siguen apagados al recargar.
// node avisos_encendidos_navegador.js <playwright> <url> <carpeta de capturas>. Última línea: JSON con lo visto.
// El permiso y el servicio de push del navegador son simulados: en un Chromium sin ventana no existen.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const { quitar } = require("./rutas.js");
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const abrir = async (contesta, tras) => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true, serviceWorkers: "block" });
    const llamadas = [];
    await ctx.exposeFunction("__apunta", (x) => { llamadas.push(x); });
    await ctx.addInitScript((c) => {
      const permiso = () => localStorage.getItem("prueba-permiso") || "default";
      Object.defineProperty(Notification, "permission", { get: permiso });
      Notification.requestPermission = async () => { window.__apunta("permiso"); if (c !== "default") localStorage.setItem("prueba-permiso", c); return c; };
      const sub = { endpoint: "https://fcm.googleapis.com/x", toJSON: () => ({ endpoint: "https://fcm.googleapis.com/x" }), unsubscribe: async () => { window.__apunta("quitada"); return true; } };
      Object.defineProperty(navigator.serviceWorker, "register", { value: async () => ({}) });
      Object.defineProperty(navigator.serviceWorker, "ready", { get: () => Promise.resolve({ pushManager: { getSubscription: async () => sub } }) });
    }, contesta);
    for (const que of ["suscribir", "probar", "baja"]) await ctx.route(`**/api/push/${que}`, (r) => { llamadas.push(que); return r.fulfill({ json: { ok: true, enviados: 1 } }); });
    const p = await ctx.newPage();
    p.setDefaultTimeout(10000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    const lista = () => p.waitForFunction(() => document.documentElement.dataset.sbListo === "1").then(() => p.waitForTimeout(300));
    await lista();
    const ajustes = async () => {
      await p.evaluate(() => window.SBT.setView("ajustes"));
      await p.locator(".aj-avisos").evaluate((el) => el.scrollIntoView({ block: "center" }));
      await p.waitForTimeout(250);
    };
    const sw = p.locator('.aj-avisos [role="switch"]');
    await tras({ p, llamadas, lista, ajustes, sw, puesto: () => sw.getAttribute("aria-checked") });
    await ctx.close();
  };

  await abrir("granted", async ({ p, llamadas, lista, ajustes, sw, puesto }) => {
    res.alCargar = [...llamadas];
    await p.locator(".cj-post").first().click({ position: { x: 5, y: 5 } }); // un toque cualquiera
    await p.waitForTimeout(400);
    res.primerToque = [...llamadas];
    await ajustes();
    res.encendido = await puesto();
    await p.screenshot({ path: `${OUT}/avisos-encendidos-390.png` });
    llamadas.length = 0;
    await sw.click();
    await p.waitForTimeout(300);
    res.apagar = [...llamadas, await puesto()];
    await p.screenshot({ path: `${OUT}/avisos-apagados-390.png` });
    llamadas.length = 0;
    await p.reload();
    await lista();
    await p.locator("body").click({ position: { x: 5, y: 5 } });
    await ajustes();
    res.recargado = [...llamadas, await puesto()];
    await sw.click();
    await p.waitForTimeout(300);
    res.otraVez = await puesto();
  });
  await abrir("default", async ({ p, llamadas, ajustes, puesto }) => { // cierra la pregunta sin contestar
    await p.locator("body").click({ position: { x: 5, y: 5 } });
    await p.locator("body").click({ position: { x: 5, y: 5 } });
    await p.waitForTimeout(200);
    await ajustes();
    res.sinContestar = [...llamadas, await puesto()];
  });
  await abrir("granted", async ({ p, ajustes, sw, puesto }) => { // acepta, pero el servicio de push falla
    await p.route("**/api/push/suscribir", (r) => r.fulfill({ status: 500, json: {} }));
    await p.locator("body").click({ position: { x: 5, y: 5 } });
    await ajustes();
    res.falla = [await puesto(), await p.locator(".aj-avisos small").textContent()];
    await quitar(p, "**/api/push/suscribir");
    await p.route("**/api/push/probar", (r) => r.fulfill({ status: 500, json: {} })); // sin la prueba, encendidos igual
    await sw.click();
    await p.waitForTimeout(300);
    res.reintento = await puesto();
  });
  // Un corte justo al abrir desde un aviso: la suscripción falla y se repite sola al volver el PC, sin recargar.
  await abrir("granted", async ({ p, llamadas, lista, ajustes, puesto }) => {
    await p.evaluate(() => localStorage.setItem("prueba-permiso", "granted")); // el permiso ya estaba concedido
    const cortadas = ["**/api/push/suscribir", "**/api/salud"];
    for (const ruta of cortadas) await p.route(ruta, (r) => r.abort());
    llamadas.length = 0;
    await p.goto(`${URL.replace(/\/$/, "")}/?abrir=vista:ajustes`);
    await lista();
    await ajustes();
    res.cortado = [...llamadas, await puesto()];
    for (const ruta of cortadas) await quitar(p, ruta);
    await p.locator('.aj-avisos [role="switch"][aria-checked="true"]').waitFor({ timeout: 20000 });
    await p.waitForTimeout(1500);
    res.vuelve = [...llamadas, await puesto()];
    await p.screenshot({ path: `${OUT}/avisos-tras-corte-390.png` });
  });
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
