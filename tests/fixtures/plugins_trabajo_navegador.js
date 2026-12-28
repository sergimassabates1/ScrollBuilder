// Un trazo con el dedo, unas teclas o solo el tabulador, y el plugin se actualiza con él abierto.
// Uso: node plugins_trabajo_navegador.js <playwright> <url> <capturas> <sha nuevo>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, , sha] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], aviso: {} };
  const entrar = async () => {
    const c = await b.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, reducedMotion: "reduce" });
    const p = await c.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("p-mio"));
    await p.frameLocator(".pl-abierto iframe").locator("#lienzo").waitFor();
    return p;
  };
  const paginas = {};
  for (const que of ["trazo", "teclas", "tabulador"]) paginas[que] = await entrar();

  // El dedo, de verdad: un arrastre táctil no da `click`.
  const r = await paginas.trazo.frameLocator(".pl-abierto iframe").locator("#lienzo").boundingBox();
  const cdp = await paginas.trazo.context().newCDPSession(paginas.trazo);
  const dedo = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: x === undefined ? [] : [{ x, y }] });
  await dedo("touchStart", r.x + 20, r.y + 20);
  for (let i = 1; i <= 5; i++) await dedo("touchMove", r.x + 20 + i * 20, r.y + 20 + i * 15);
  await dedo("touchEnd");

  // El teclado, sin tocar nada: el foco entra en el marco y se juega.
  for (const [que, tecla] of [["teclas", "ArrowUp"], ["tabulador", "Tab"]]) {
    const p = paginas[que];
    await p.locator(".pl-abierto iframe").focus();
    await p.keyboard.press(tecla);
  }
  await paginas.trazo.waitForTimeout(500);

  await paginas.tabulador.evaluate(async (commit) => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const r = await fetch("/api/plugins/instalar", { method: "POST", body: JSON.stringify({ origen: "eva/a", commit, permisos: [] }), headers: { "x-csrf": csrf, "content-type": "application/json" } });
    if (!r.ok) throw new Error(`instalar ${r.status} ${await r.text()}`);
  }, sha);
  for (const [que, p] of Object.entries(paginas)) {
    await p.evaluate(() => window.dispatchEvent(new Event("focus")));
    out.aviso[que] = await p.locator(".pl-cambiado").waitFor({ timeout: 5000 }).then(() => true, () => false);
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
