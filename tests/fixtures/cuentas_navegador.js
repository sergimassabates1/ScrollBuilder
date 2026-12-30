// Vincular esta bandeja a una cuenta y entrar desde un dispositivo nuevo, con el servicio de cuentas real en local.
// Uso: node cuentas_navegador.js <playwright> <url bandeja> <carpeta de capturas> <url servicio> <log del servicio>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const fs = require("node:fs");
const [base, carpeta, servicio, registro] = process.argv.slice(3);
const CLAVE = "una-contraseña-larga";

(async () => {
  const b = await chromium.launch();
  const errores = [];
  const nuevo = async (ancho, alto, movil, tema = "light") => {
    const p = await (await b.newContext({ viewport: { width: ancho, height: alto }, isMobile: movil, hasTouch: movil, locale: "es-ES", colorScheme: tema })).newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errores.push(e.message));
    p.on("console", (m) => { if (m.type() === "error" && /Content Security/.test(m.text())) errores.push(m.text()); });
    return p;
  };
  const foto = async (p, n) => { await p.waitForTimeout(300); await p.screenshot({ path: `${carpeta}/cuentas-${n}.png` }); };
  let vistos = 0;
  const codigo = async (p, correo) => {
    await p.fill('input[name="correo"]', correo);
    await p.click('form[action="/correo"] button');
    await p.waitForSelector('input[name="codigo"]');
    const todos = [...fs.readFileSync(registro, "utf8").matchAll(/CORREO \S+: (\d{6})/g)];
    if (todos.length <= vistos) throw new Error("no llegó el código");
    vistos = todos.length;
    return todos.at(-1)[1];
  };
  const dentro = (p) => p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const r = {};

  // 1. En el ordenador: contraseña, Ajustes → Cuenta → Vincular.
  const pc = await nuevo(1280, 800, false);
  await pc.goto(base);
  await pc.waitForSelector("#form-login");
  r.botonAntes = await pc.locator("#login-cuenta").isVisible();
  await pc.fill('input[name="usuario"]', "ana");
  await pc.fill('#form-login input[name="password"]', CLAVE);
  await pc.click("#form-login button[type=submit]");
  await dentro(pc);
  const ajustes = async (p) => { await p.evaluate(() => window.SBT.setView("ajustes")); await p.click('.aj-sec:has-text("Cuenta")'); };
  await ajustes(pc);
  await pc.waitForSelector('button:has-text("Vincular este equipo")');
  await foto(pc, "1-ajustes-sin-vincular");
  await pc.click('button:has-text("Vincular este equipo")');
  await pc.waitForURL(`${servicio}/entrar**`);
  await foto(pc, "2-entrar");
  const c1 = await codigo(pc, "ana@ejemplo.com");
  await foto(pc, "3-codigo");
  await pc.fill('input[name="codigo"]', c1);
  await pc.click('form[action="/correo/codigo"] button');
  await pc.waitForSelector("text=¿Vincular este equipo?");
  await foto(pc, "4-vincular");
  await pc.click('form[action="/vincular"] button');
  await dentro(pc);
  r.vueltaLimpia = !pc.url().includes("codigo");
  await ajustes(pc);
  await pc.waitForSelector("text=ana@ejemplo.com");
  // Este servicio no abre túneles: se dice cómo entrar desde fuera, sin quedarse mudo.
  const abrirFuera = pc.locator('button:has-text("Abrir desde fuera")');
  if (await abrirFuera.count()) await abrirFuera.click();
  await pc.waitForSelector("text=Tu servicio de cuentas no abre túneles");
  await foto(pc, "5-ajustes-vinculada");
  // De serie basta la cuenta: se enciende la contraseña para ver también esa pantalla.
  r.pideDeSerie = await pc.locator("#cta-pass").isChecked();
  await pc.click('label[for="cta-pass"]');
  await pc.waitForSelector("text=Una sola vez por dispositivo");

  // 2. En un móvil nuevo: botón, código, contraseña una vez.
  const movil = await nuevo(390, 844, true);
  await movil.goto(base);
  await movil.waitForSelector("#login-cuenta:not([hidden]) button");
  await foto(movil, "6-login-movil");
  await movil.click("#login-cuenta button");
  await movil.waitForURL(`${servicio}/entrar**`);
  await foto(movil, "7-entrar-movil");
  await movil.fill('input[name="correo"]', "");
  const c2 = await codigo(movil, "ana@ejemplo.com");
  await movil.fill('input[name="codigo"]', c2);
  await movil.click('form[action="/correo/codigo"] button');
  await movil.waitForSelector("#cuenta-pass:not([hidden])");
  await foto(movil, "8-dispositivo-nuevo");
  await movil.fill("#cuenta-pass input", CLAVE);
  await movil.click("#cuenta-seguir");
  await dentro(movil);
  r.movilDentro = true;

  // 3. Otro día (la sesión caducó): desde la lista de equipos no se teclea nada.
  await movil.context().clearCookies({ name: "bandeja_sesion" });
  await movil.goto(servicio);
  await movil.waitForSelector("text=Tus equipos");
  await foto(movil, "9-equipos");
  await movil.goto(`${base}#cuenta`);
  await dentro(movil);
  r.sinTeclear = true;
  await ajustes(movil);
  // con algo sin enviar se avisa, y el aviso se va en cuanto sale
  await movil.route("**/api/prueba-pendiente", (ruta) => ruta.abort());
  await movil.evaluate(() => localStorage.setItem("sb-micro", JSON.stringify({ peticiones: [{ s: "a", a: "demo", texto: "Prepara el recibo", e: "lista", at: Date.now() }] })));
  await movil.evaluate(() => { window.SBN.apiSeguro("/api/prueba-pendiente", { cuerpo: {}, etiqueta: "Prueba" }); });
  await movil.click('button:has-text("Cerrar sesión aquí")');
  await movil.waitForSelector("text=Queda algo sin enviar", { timeout: 20000 });
  await quitar(movil, "**/api/prueba-pendiente");
  await movil.route("**/api/prueba-pendiente", (ruta) => ruta.fulfill({ json: {} }));
  await movil.evaluate(() => window.dispatchEvent(new Event("online")));
  await movil.waitForSelector("text=Queda algo sin enviar", { state: "detached", timeout: 20000 });
  await movil.click('button:has-text("Cerrar sesión aquí")');
  await movil.waitForURL(`${servicio}/salir`);
  await foto(movil, "11-salir");
  await movil.click('form[action="/salir"] button');
  await movil.goto(base);
  r.pedidoBorrado = (await movil.evaluate(() => localStorage.getItem("sb-micro"))) === null; // ni el texto de lo pedido por voz
  await movil.click("#login-cuenta button");
  await movil.waitForSelector("text=Entra en tu cuenta"); // ya no entra con un clic
  r.salidaCompleta = true;

  // 4. Otra persona con su cuenta no pasa.
  const otra = await nuevo(390, 844, true, "dark");
  await otra.goto(base);
  await otra.click("#login-cuenta button");
  const c3 = await codigo(otra, "bea@ejemplo.com");
  await otra.fill('input[name="codigo"]', c3);
  await otra.click('form[action="/correo/codigo"] button');
  await otra.waitForSelector("text=Esta Bandeja es de otra cuenta");
  await foto(otra, "10-otra-cuenta-oscuro");
  await otra.goto(base);
  r.otraFuera = (await otra.evaluate(async () => (await fetch("/api/yo")).status)) === 401;

  // 5. Sin scroll lateral en el móvil estrecho.
  r.desborda = await movil.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  r.errores = errores;
  await b.close();
  console.log(JSON.stringify(r));
})().catch((e) => { console.error(e); process.exit(1); });
