// Las tareas automáticas, en «En directo» («Más ajustes»), se rehacen solas: con un campo a medio escribir, ni pierde lo
// tecleado ni el foco, y lo nuevo sale al salir de él. Uso: node ajustes_repintado_navegador.js <playwright> <url>.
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
  const repartir = au.locator('[aria-label="Repartir el límite en la semana"]');
  const antesRepartir = await repartir.getAttribute("aria-checked");
  out.repartirAntes = antesRepartir;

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
  // Otra pestaña cambia «Repartir el límite en la semana»: lo que cambia se ve al salir del campo, no antes
  const otraPestana = () => p.evaluate(async () => {
    const d = await BandejaExt.api("/api/automaticas");
    await BandejaExt.api("/api/automaticas", { metodo: "PUT", cuerpo: { if_version: d.version, proyectos: d.proyectos.filter((x) => x.activo).map((x) => x.id), aLaVez: d.aLaVez, limite: d.limite, repartir: !d.repartir } });
  });

  // El reparto, a medio escribir, mientras otra pestaña cambia el repartir
  const cuota = await coger(cajas.nth(0));
  await p.keyboard.type("7");
  await otraPestana();
  await repintar();
  out.cuota = await sigue(cuota);
  out.repartirMientras = await repartir.getAttribute("aria-checked");
  await p.keyboard.type("0");
  await cajas.nth(1).fill("20");
  await cajas.nth(2).fill("10");
  const guardar = au.locator(".au-reparto .au-cab .btn.sm").last();
  out.sinGuardar = await guardar.isDisabled();
  await guardar.click();
  await au.locator(".au-reparto .au-cab").first().locator(".btn").waitFor(); // «A partes iguales»
  // Lo nuevo, al salir del campo: el interruptor ya dice lo de la otra pestaña
  await p.waitForFunction((antes) => document.querySelector('[aria-label="Repartir el límite en la semana"]').getAttribute("aria-checked") !== antes, antesRepartir);
  out.repartirTras = await repartir.getAttribute("aria-checked");

  // Un tope, que se guarda con su botón
  const gpu = au.getByLabel("Memoria de GPU máxima (GB)");
  const max = await coger(gpu);
  await p.keyboard.type("5");
  await repintar();
  out.tope = await sigue(max);
  // Con Intro se guarda y se ve
  const guardado = () => p.waitForResponse((r) => r.url().endsWith("/api/automaticas/concurrencia"));
  let puesto = guardado();
  await p.keyboard.press("Enter");
  await puesto;
  out.trasIntro = await p.evaluate(() => document.activeElement.tagName); // fuera del campo: se ve cómo quedó
  // Al pasar a otro campo, lo del primero sigue escrito y el foco donde está
  await coger(gpu);
  await p.keyboard.type("6");
  const otro = await coger(au.getByLabel("Tope por tarea (millones de tokens)"));
  await p.keyboard.type("5");
  await repintar();
  out.siguiente = await sigue(otro);
  puesto = guardado();
  await au.locator(".au-guardar-topes").click();
  await puesto;
  await b.close();
  console.log(JSON.stringify(out));
})();
