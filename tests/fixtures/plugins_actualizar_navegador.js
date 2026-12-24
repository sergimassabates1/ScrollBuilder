// Un plugin de la Bandeja instalado antes de que trajera skills: sigue abriendo y las gana al aceptarlas.
// Uso: node plugins_actualizar_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const skills = () => p.evaluate(async () => (await (await fetch("/api/skills?scope=")).json()).skills.filter((s) => s.de).map((s) => s.nombre));
  out.antes = await skills();
  await p.evaluate(() => window.SBT.setView("p-competidores"));
  await p.frameLocator(".pl-abierto iframe").locator("button").first().waitFor();
  await p.evaluate(() => window.SBT.setView("plugins"));
  await p.click('.pl-tab:has-text("Instalados")');
  const fila = p.locator('.pl-item[data-id="competidores"]');
  await fila.locator('button:has-text("Actualizar")').click();
  await fila.locator(".pl-nuevo").waitFor();
  out.nuevos = await fila.locator("li:has(> .pl-nuevo)").allTextContents();
  out.detalle = await fila.locator(".pl-det").textContent();
  await p.screenshot({ path: `${carpeta}/actualizar-incluido-390.png` });
  out.sinAceptar = await skills();
  await fila.locator('button:has-text("Actualizar ahora")').click();
  await fila.locator('[data-foco="act-competidores"]').waitFor({ state: "detached" });
  out.despues = await skills();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
