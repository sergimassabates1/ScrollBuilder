// Las tareas automáticas, en «En directo» («Más ajustes»), se rehacen solas: con un campo a medio escribir (el reparto), ni
// pierde lo tecleado ni el foco, y lo nuevo sale al salir de él. Uso: node ajustes_repintado_navegador.js <playwright> <url>.
const { chromium } = require(process.argv[2]);
const { abrirFilas } = require("./rutas");
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  await p.evaluate(() => window.BandejaExt.irA("directo"));
  await abrirFilas(p);
  await p.locator(".aut-abrir").click();
  const out = { errores };
  const au = p.locator(".aut");
  const cajas = au.locator(".au-pct");
  await cajas.first().waitFor();
  const estado = au.locator(".au-estado");
  out.estadoAntes = await estado.textContent();
  // Lo que hace llegar un cambio de tareas (la relectura, a los 2 s) y un repintado del tablero
  const repintar = async () => {
    const leida = p.waitForResponse((r) => r.url().endsWith("/api/automaticas") && r.request().method() === "GET");
    await p.evaluate(() => { window.SBN_AUTO.cambios([["config", "automaticas"]]); window.BandejaExt.repintar(); });
    await (await leida).finished();
    await p.evaluate(() => new Promise((ok) => setTimeout(ok, 0)));
  };
  // ¿Sigue siendo el mismo campo, con el cursor dentro? Y qué lleva escrito.
  const sigue = (campo) => campo.evaluate((e) => [e.isConnected && document.activeElement === e, e.value]);
  const coger = async (loc) => { await loc.click(); await loc.fill(""); return loc.elementHandle(); };

  // El reparto, a medio escribir, mientras otra pestaña lo pausa todo
  const cuota = await coger(cajas.nth(0));
  await p.keyboard.type("7");
  await p.evaluate(() => window.SBN.api("/api/automaticas/pausa", { metodo: "PUT", cuerpo: { todo: true } }));
  await repintar();
  out.cuota = await sigue(cuota);
  out.estadoMientras = await estado.textContent();
  await p.keyboard.type("0");
  await cajas.nth(1).fill("20");
  await cajas.nth(2).fill("10");
  const guardar = au.locator(".au-reparto .au-cab .btn.sm").last();
  out.sinGuardar = await guardar.isDisabled();
  await guardar.click();
  await au.locator(".au-reparto .au-cab").first().locator(".btn").waitFor(); // «A partes iguales»
  // Lo nuevo, al salir del campo
  await p.waitForFunction((antes) => document.querySelector(".aut .au-estado").textContent !== antes, out.estadoAntes);
  out.estadoTras = await estado.textContent();

  await b.close();
  console.log(JSON.stringify(out));
})();
