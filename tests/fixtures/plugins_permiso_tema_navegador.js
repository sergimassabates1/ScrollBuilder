// El permiso de escuchar, el aviso de «Mi Negocio» y el tema en vivo. Última línea: JSON.
// Uso: node … <ruta de playwright> <url> <carpeta de capturas>.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch(), out = { errores: [] };
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, colorScheme: "light", reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const permiso = async (nombre) => {
    const caja = p.locator(".pl-puede").first(), det = caja.locator(".pl-ejemplo", { hasText: "Ver un ejemplo" });
    await caja.waitFor();
    await caja.evaluate((e) => e.scrollIntoView({ block: "start" }));
    const largo = caja.locator(".pl-ejemplo", { hasText: "Instrucciones: " });
    const x = { plegado: !(await det.evaluate((e) => e.open)) && !(await largo.evaluate((e) => e.open)), vista: await caja.innerText(), puntos: await caja.locator(".pl-permisos > li").count() };
    await p.screenshot({ path: `${carpeta}/permiso-${nombre}-plegado.png` });
    await largo.locator("summary").click();
    x.entero = await largo.locator(".pl-entero").innerText();
    await p.screenshot({ path: `${carpeta}/permiso-${nombre}-instrucciones.png` });
    await largo.locator("summary").click();
    await det.locator("summary").click();
    x.detalle = await det.locator("li").allInnerTexts();
    await p.screenshot({ path: `${carpeta}/permiso-${nombre}-abierto.png` });
    return x;
  };
  // Antes de instalar y, después, en la ficha del instalado.
  await p.evaluate(() => window.SBT.setView("plugins"));
  await p.click('.pl-item[data-recomendado="mi-negocio"] button:has-text("Instalar")');
  out.antes = await permiso("antes");
  await p.locator(".pl-pie .btn.pri").click();
  await p.locator('[data-foco="esp-mi-negocio"]').first().waitFor();
  await p.click('.pl-tab:has-text("Instalados")');
  await p.click('.pl-item[data-id="mi-negocio"] .pl-txt');
  out.instalado = await permiso("instalado");

  await p.evaluate(() => window.SBT.setView("p-mi-negocio"));
  const f = p.frameLocator(".pl-abierto iframe");
  await f.locator("#nueva").waitFor();
  // Lo que deja el chat: una cita sin hora.
  await f.locator("#aviso:not([hidden]) span").waitFor({ timeout: 30000 });
  out.aviso = await f.locator("#aviso span").innerText();
  await p.screenshot({ path: `${carpeta}/aviso-cliente.png` });

  await f.locator("#nueva").click();
  await f.locator('[name="cliente"]').fill("A medio escribir");
  const mira = async () => ({ tema: await f.locator("html").getAttribute("data-tema"), fondo: await f.locator("body").evaluate((e) => getComputedStyle(e).backgroundColor), escrito: await f.locator('[name="cliente"]').inputValue() });
  await p.screenshot({ path: `${carpeta}/tema-claro.png` });
  out.claro = await mira();
  await p.emulateMedia({ colorScheme: "dark" });
  await p.waitForTimeout(600);
  out.oscuro = await mira();
  await p.screenshot({ path: `${carpeta}/tema-oscuro.png` });
  await p.emulateMedia({ colorScheme: "light" });
  await p.waitForTimeout(600);
  out.vuelta = await mira();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
