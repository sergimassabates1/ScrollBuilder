// La tarjeta del proyecto nuevo y los envíos: el objetivo que se ve es el que se envía, lo descartado se puede volver a
// enviar y salir del chat y volver no envía dos veces.
// Uso: node proyecto_nuevo_tarjeta_navegador.js <playwright> <url> <carpeta> <caso>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, , caso] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })).newPage();
  p.setDefaultTimeout(20000);
  const out = { errores: [], envios: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  p.on("request", (r) => {
    if (r.method() === "POST" && new URL(r.url()).pathname === "/api/sesiones") out.envios.push(r.postDataJSON());
  });
  if (caso === "objetivo") {
    let veces = 0;
    await p.route("**/api/proyecto-nuevo/tarjeta/*", async (r) => {
      const res = await r.fetch(), c = await res.json();
      veces += 1;
      Object.assign(c.recien, veces === 1 ? { esperando: true, objetivo: "" } : { esperando: false, objetivo: "abrir en mayo" });
      await r.fulfill({ response: res, json: c });
    });
  }
  // La petición de la tarjeta se queda esperando: se lee el texto que hay mientras tanto.
  let abrirTarjeta;
  if (caso.startsWith("retenida")) {
    const abierta = new Promise((r) => { abrirTarjeta = r; });
    await p.route("**/api/proyecto-nuevo/tarjeta/*", async (r) => { await abierta; await r.continue(); });
  }
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]");
  await p.locator('[data-view="chat"]:visible').first().click();
  await p.locator("button:visible", { hasText: /^Nueva( conversación)?$/ }).first().click();
  await p.locator(".c-empresas .chip", { hasText: "Faro" }).first().click();
  if (caso.startsWith("retenida")) {
    const texto = () => p.evaluate(() => document.querySelector(".c-turnos>.empty").textContent);
    await p.waitForSelector(".c-turnos>.empty", { state: "attached" });
    out.antes = await texto();
    await p.evaluate(() => window.SBT.setView("ajustes"));
    await p.waitForSelector(".c-form", { state: "detached" });
    await p.evaluate(() => window.SBT.setView("chat"));
    await p.waitForSelector(".c-form");
    out.alRepintar = await texto();
    abrirTarjeta();
    if (caso === "retenida-con") await p.waitForSelector(".pn-tarjeta");
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  await p.waitForSelector(".pn-tarjeta");
  const boton = ".pn-tarjeta .pn-crear";
  const apagado = () => p.locator(boton).isDisabled();
  const salirYVolver = async () => {
    await p.evaluate(() => window.SBT.setView("ajustes"));
    await p.waitForSelector(".c-form", { state: "detached" });
    await p.evaluate(() => window.SBT.setView("chat"));
    await p.waitForSelector(".c-form");
  };
  // El POST de la conversación nueva se queda esperando hasta `soltar()`.
  let soltar;
  const retener = async () => {
    const suelto = new Promise((r) => { soltar = r; });
    await p.route("**/api/sesiones", async (r) => { if (r.request().method() === "POST") await suelto; await r.continue(); });
  };

  if (caso === "objetivo") {
    await p.locator(".pn-t-objetivo", { hasText: "abrir en mayo" }).waitFor({ timeout: 8000 }).catch(() => null);
    out.visto = await p.locator(".pn-tarjeta").innerText();
    await p.click(boton);
    await p.waitForSelector(".pn-tarjeta", { state: "detached" });
  } else if (caso === "descartar") {
    await p.route("**/api/sesiones", (r) => (r.request().method() === "POST" ? r.abort() : r.continue()));
    await p.click(boton);
    await p.locator(".toast, .pend-fila", { hasText: "se enviará al volver la conexión" }).first().waitFor();
    await p.waitForTimeout(11000); // pasada la ventana de envío: queda guardado
    out.guardado = await apagado();
    await salirYVolver();
    await p.waitForSelector(".pn-tarjeta");
    out.alVolver = await apagado();
    await p.locator("#pend-envio button", { hasText: "Descartar" }).click();
    await p.waitForSelector("#pend-envio", { state: "hidden" });
    out.trasDescartar = await apagado();
  } else if (caso === "volver") { // la tarjeta
    await retener();
    await p.click(boton);
    await salirYVolver();
    await p.waitForSelector(".pn-tarjeta");
    out.alVolver = await apagado();
    await p.evaluate((s) => document.querySelector(s).click(), boton);
    await p.waitForTimeout(3000); // lo que tarda un envío en mirar las cuotas antes de salir
    soltar();
    await p.waitForSelector(".pn-tarjeta", { state: "detached" });
  } else { // lo escrito a mano
    await retener();
    await p.fill(".c-form textarea", "hola");
    await p.click(".c-form .c-enviar");
    await salirYVolver();
    await p.click(".c-form .c-enviar");
    await p.waitForTimeout(3000);
    soltar();
    await p.locator(".c-turnos", { hasText: "hola" }).waitFor();
    await p.waitForTimeout(500);
    out.caja = await p.inputValue(".c-form textarea");
  }
  await p.waitForTimeout(500);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
