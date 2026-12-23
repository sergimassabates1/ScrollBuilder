// Conectar un móvil: en el PC, Ajustes → Acceso → «Conectar un móvil»; el móvil abre lo que dice el
// QR y queda dentro. Uso: node movil_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const errores = [];
  const pagina = async (viewport, extra) => {
    const p = await (await b.newContext({ viewport, ...extra })).newPage();
    p.on("pageerror", (e) => errores.push(e.message));
    return p;
  };
  const entrar = async (p) => {
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { timeout: 15000 });
  };
  const aAjustes = async (p) => {
    // La vista la recuerda la sesión del navegador: se deja puesta y se recarga.
    await p.evaluate(() => sessionStorage.setItem("sb-vista", "ajustes"));
    await p.reload();
    await p.waitForSelector("#aj-movil", { timeout: 15000 });
    await p.locator("#aj-movil").scrollIntoViewIfNeeded();
  };

  const out = {};
  const pc = await pagina({ width: 1280, height: 860 });
  await entrar(pc);
  await aAjustes(pc);
  const creado = pc.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith("/api/movil"));
  await pc.getByRole("button", { name: "Conectar un móvil" }).click();
  const { url } = await (await creado).json();
  await pc.waitForSelector(".mv-qr");
  await pc.locator(".mv-qr").evaluate((i) => i.decode());
  out.anchoQr = await pc.locator(".mv-qr").evaluate((i) => i.naturalWidth);
  out.bloque = await pc.locator("#aj-movil").innerText();
  await pc.screenshot({ path: `${carpeta}/movil-pc-qr.png` });

  const tel = await pagina({ width: 390, height: 844 }, { isMobile: true, hasTouch: true });
  // El QR apunta al nombre de fuera: aquí se abre lo mismo contra el servidor de la prueba.
  await tel.goto(`${base}movil#${new URL(url).hash.slice(1)}`);
  await tel.waitForSelector("html[data-sb-listo]", { timeout: 15000 });
  out.urlTelefono = tel.url();
  await tel.screenshot({ path: `${carpeta}/movil-telefono-dentro.png` });

  await pc.waitForSelector(".mv-aviso:not([hidden])", { timeout: 15000 });
  out.aviso = await pc.locator(".mv-aviso").innerText();
  out.trasCanje = await pc.locator("#aj-movil").innerText();
  await pc.screenshot({ path: `${carpeta}/movil-pc-conectado.png` });
  await pc.getByRole("button", { name: "Entendido" }).click();
  await pc.waitForSelector(".mv-aviso", { state: "hidden" });

  await aAjustes(tel);
  await tel.getByRole("button", { name: "Conectar un móvil" }).click();
  await tel.waitForSelector(".mv-qr");
  await tel.screenshot({ path: `${carpeta}/movil-telefono-qr.png` });

  const otro = await pagina({ width: 390, height: 844 });
  await otro.goto(`${base}movil#${new URL(url).hash.slice(1)}`);
  await otro.waitForSelector("#movil-entrar:visible", { timeout: 10000 });
  out.usado = await otro.locator("#movil-estado").innerText();
  out.urlUsado = otro.url();
  await otro.screenshot({ path: `${carpeta}/movil-telefono-usado.png` });
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
