// Ajustes › «Tareas automáticas» se rehace sola: con un campo a medio escribir, ni pierde lo tecleado ni
// el foco, y lo nuevo sale al salir de él. Uso: node ajustes_repintado_navegador.js <playwright> <url>.
const { chromium } = require(process.argv[2]);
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
  await p.evaluate(() => window.BandejaExt.irA("ajustes"));
  const out = { errores };
  const au = p.locator(".au");
  const cajas = au.locator(".au-pct");
  await cajas.first().waitFor();

  // Lo que hace llegar un cambio de tareas (la relectura, a los 2 s) y un repintado del tablero
  const repintar = async () => {
    const leida = p.waitForResponse((r) => r.url().endsWith("/api/automaticas") && r.request().method() === "GET");
    await p.evaluate(() => { window.SBAJ.cambios([["tasks", "x"]]); window.BandejaExt.repintar(); });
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
  await p.keyboard.type("0");
  await cajas.nth(1).fill("20");
  await cajas.nth(2).fill("10");
  const guardar = au.locator(".au-reparto .au-cab .btn.sm").last();
  out.sinGuardar = await guardar.isDisabled();
  await guardar.click();
  await au.locator(".au-reparto .au-cab").first().locator(".btn").waitFor(); // «A partes iguales»
  await au.getByRole("button", { name: "Reanudar todo" }).waitFor(); // lo nuevo, al salir del campo

  // Los topes, que se guardan con su botón
  await au.getByRole("radio", { name: "Más" }).click();
  const max = await coger(au.getByLabel("Como mucho a la vez"));
  await p.keyboard.type("5");
  await repintar();
  out.tope = await sigue(max);
  // Con Intro se guarda y se ve
  const guardado = () => p.waitForResponse((r) => r.url().endsWith("/api/automaticas/concurrencia"));
  let puesto = guardado();
  await p.keyboard.press("Enter");
  await puesto;
  out.trasIntro = await p.evaluate(() => document.activeElement.tagName); // fuera del campo: se ve cómo quedó
  // Con el tabulador se pasa al siguiente: lo del primero sigue escrito, y el foco donde está
  await coger(au.getByLabel("Como mucho a la vez"));
  await p.keyboard.type("6");
  await p.keyboard.press("Tab");
  const otro = await p.evaluateHandle(() => document.activeElement);
  await p.keyboard.press("Control+a");
  await p.keyboard.type("5");
  await repintar();
  out.siguiente = await sigue(otro);
  puesto = guardado();
  await p.keyboard.press("Enter");
  await puesto;
  await b.close();
  console.log(JSON.stringify(out));
})();
