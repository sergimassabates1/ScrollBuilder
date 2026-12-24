// El permiso `datos.ver` más largo que admite un manifiesto, antes de instalar y ya instalado.
// Uso: node … <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch(), out = { errores: [] };
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("plugins"));
  const fila = p.locator('.pl-item[data-repo="luz/bandeja-plugin-largo"]');
  await fila.locator('button:has-text("Instalar")').click();
  out.antes = await fila.locator(".pl-permisos").innerText();
  await p.screenshot({ path: `${carpeta}/permiso-limite.png`, fullPage: true });
  await fila.locator(".pl-pie .btn.pri").click();
  await fila.locator(".pl-pie .pl-hecho").waitFor();
  await p.click('.pl-tab:has-text("Instalados")');
  await p.click('.pl-item[data-id="largo"] .pl-txt');
  out.instalado = await p.locator('.pl-item[data-id="largo"] .pl-permisos').innerText();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
