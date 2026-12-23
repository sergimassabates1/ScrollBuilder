// La pestaña «Terminal» en un navegador real. Uso: node terminal_navegador.js <ruta de playwright> <url>
// <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1100, height: 700 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(String(e)));
  p.on("console", (m) => { if (m.type() === "error" && !/401/.test(m.text())) errores.push(m.text()); /* el 401 de antes de entrar es normal */ });
  const entrar = async () => {
    await p.goto(base);
    // `#root` se ve desde el primer momento («Cargando…»): la señal de que ya está dentro es `data-sb-listo`.
    await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
    if (await p.$("#login:not([hidden])")) {
      await p.fill('input[name="usuario"]', "ana");
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
    }
    await p.waitForSelector("#root:not([hidden])");
    if (!(await p.$('[data-view="terminal"]'))) await p.click(".nav-mas"); // la Terminal va tras «Ver más» en la barra lateral
    await p.waitForSelector('[data-view="terminal"]', { state: "attached" });
    await p.evaluate(() => document.querySelector('[data-view="terminal"]').click());
    await p.waitForSelector(".tm .xterm-screen");
  };
  const pantalla = () => p.evaluate(() => document.querySelector(".tm-host:not([hidden]) .xterm-rows").innerText);
  const hasta = async (texto) => { for (let i = 0; i < 80; i++) { if ((await pantalla()).includes(texto)) return true; await p.waitForTimeout(100); } return false; };

  await entrar();
  await p.waitForTimeout(600);
  await p.click(".tm-host:not([hidden]) .xterm-screen");
  await p.keyboard.type("echo calculado=$((6*7))\n");
  const ejecuta = await hasta("calculado=42");
  await p.screenshot({ path: `${carpeta}/terminal.png` });
  const pestanas = await p.$$eval(".tm-tab", (t) => t.length);

  // «Texto…»: el último comando con su salida (sin el prompt nuevo) y todo el texto, como texto seleccionable.
  await p.keyboard.type("echo uno; echo dos\n");
  await hasta("dos");
  await p.waitForTimeout(300);
  await p.click(".tm-acciones .tm-tecla:last-child");
  await p.click('.tm-panel [data-modo="ultimo"]');
  const ultimo = await p.$eval(".tm-texto", (e) => e.textContent);
  const seleccionable = await p.$eval(".tm-texto", (e) => getComputedStyle(e).userSelect);
  await p.click('.tm-panel [data-modo="todo"]');
  const todo = await p.$eval(".tm-texto", (e) => e.textContent);
  await p.screenshot({ path: `${carpeta}/terminal-texto.png` });
  await p.click(".tm-panel .tm-cerrar");
  const panelCerrado = await p.$eval(".tm-panel", (e) => e.hidden);

  // Recargar la página: la terminal sigue viva y recupera la pantalla.
  await entrar();
  const recupera = await hasta("calculado=42");
  const tras = await p.$$eval(".tm-tab", (t) => t.length);

  // Una segunda terminal y cerrar la primera.
  await p.click(".tm-barra .btn.pri");
  await p.waitForFunction(() => document.querySelectorAll(".tm-tab").length === 2);
  await p.click(".tm-tab:first-child .tm-x");
  await p.waitForFunction(() => document.querySelectorAll(".tm-tab").length === 1);
  const cerrada = await p.$$eval(".tm-tab", (t) => t.length);

  // En el móvil la Terminal vive en la hoja «Más», con su nota fija sobre Tailscale (el servidor es quien lo impone).
  const m = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })).newPage();
  await m.goto(base);
  await m.fill('input[name="usuario"]', "ana"); // contexto nuevo: siempre hay que entrar
  await m.fill('input[name="password"]', "una-contraseña-larga");
  await m.click("#form-login button[type=submit]");
  await m.waitForSelector(".bbar");
  await m.click('.bbar [data-act="mas"]');
  await m.waitForSelector('.mas-fila[data-view="terminal"]');
  const notaTerminal = await m.$eval('.mas-fila[data-view="terminal"] .mf-nota', (e) => e.textContent);
  await m.screenshot({ path: `${carpeta}/terminal-mas-movil.png` });

  console.log(JSON.stringify({ ultimo, seleccionable, todo, panelCerrado, ejecuta, pestanas, recupera, tras, cerrada, notaTerminal, errores }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
