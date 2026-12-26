// «Más» con el teclado en el PC: Tab y Mayús+Tab pasan por los enlaces del pie y no salen del diálogo.
// Uso: node mas_teclado_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]");
  await p.keyboard.press("Control+k");
  await p.waitForSelector("#mas-host .mas-hoja");
  const vueltas = await p.locator("#mas-host :is(input, button, a[href])").count() + 2;
  const recorrer = async (tecla) => {
    const enlaces = new Set();
    let fuera = 0;
    for (let i = 0; i < vueltas; i++) {
      await p.keyboard.press(tecla);
      const f = await p.evaluate(() => ({ dentro: !!document.activeElement.closest("#mas-host"), enlace: document.activeElement.matches("a[href]") ? document.activeElement.textContent : null }));
      if (!f.dentro) fuera++;
      if (f.enlace) enlaces.add(f.enlace);
    }
    return { enlaces: [...enlaces].sort(), fuera };
  };
  // Un dato nuevo repinta la hoja: el foco sigue en el mismo enlace.
  const repintado = await p.evaluate(() => {
    const antes = [...document.querySelectorAll("#mas-host a[href]")].pop();
    antes.focus();
    SBT.render();
    const a = document.activeElement;
    return { otroNodo: a !== antes, dentro: !!a.closest("#mas-host"), texto: a.textContent };
  });
  const out = { adelante: await recorrer("Tab"), atras: await recorrer("Shift+Tab"), repintado, errores };
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
