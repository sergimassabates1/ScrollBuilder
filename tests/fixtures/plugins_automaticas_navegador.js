// «Usar también en tareas automáticas»: apagado, el aviso y encendido, en móvil y escritorio; y la línea
// del hilo de una automática que las cargó.
// Uso: node plugins_automaticas_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], medidas: {} };
  for (const [ancho, alto] of [[390, 844], [1280, 860]]) {
    const movil = ancho < 760;
    const p = await (await b.newContext({ viewport: { width: ancho, height: alto }, isMobile: movil, hasTouch: movil, reducedMotion: "reduce" })).newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("plugins"));
    await p.click('.pl-tab:has-text("Instalados")');
    const fila = p.locator('.pl-item[data-id="notas"]');
    await fila.locator(".pl-txt").click();
    const sw = fila.locator('[role="switch"]');
    const foto = async (estado) => {
      await fila.locator(".pl-auto").evaluate((e) => e.scrollIntoView({ block: "center" }));
      await p.screenshot({ path: `${carpeta}/auto-${ancho}-${estado}.png` });
    };
    const m = (out.medidas[ancho] = { antes: await sw.getAttribute("aria-checked") });
    await foto("apagado");
    await sw.click();
    await fila.locator(".pl-riesgo").waitFor();
    m.aviso = await fila.locator(".pl-riesgo").textContent();
    m.conElAviso = await sw.getAttribute("aria-checked");
    await foto("aviso");
    await fila.locator('.pl-riesgo button:has-text("Encender")').click();
    await fila.locator('[role="switch"][aria-checked="true"]').waitFor();
    await foto("encendido");
    m.desborde = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    await p.evaluate(() => window.BandejaExt.abrirSesion("s-auto"));
    const linea = p.locator(".t-plugins");
    await linea.waitFor();
    m.linea = await linea.textContent();
    await p.screenshot({ path: `${carpeta}/auto-${ancho}-hilo.png` });
    await p.evaluate(() => window.SBT.setView("plugins"));
    await p.click('.pl-tab:has-text("Instalados")');
    if (!(await sw.count())) await fila.locator(".pl-txt").click();
    await sw.click(); // apagar no pide confirmar
    await fila.locator('[role="switch"][aria-checked="false"]').waitFor();
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
