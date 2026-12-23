// Los anillos de las suscripciones y su panel, en 375 y 1280 px, claro y oscuro.
// Uso: node suscripciones_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = {};
  for (const ancho of [375, 1280]) {
    for (const tema of ["light", "dark"]) {
      const movil = ancho < 760;
      const ctx = await b.newContext({ viewport: { width: ancho, height: movil ? 667 : 800 }, colorScheme: tema, isMobile: movil, hasTouch: movil, deviceScaleFactor: 2 });
      await ctx.addInitScript(() => { try { localStorage.setItem("sb.bandeja.vista", "lista"); sessionStorage.setItem("sb-vista", "bandeja"); } catch (_) { /* nada */ } });
      const p = await ctx.newPage();
      p.setDefaultTimeout(15000);
      const r = (out[`${ancho}-${tema}`] = { errores: [] });
      p.on("pageerror", (e) => r.errores.push(e.message));
      await p.goto(base);
      await p.fill('input[name="usuario"]', "ana");
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
      const anillos = () => p.$$eval(".uso-btn .uso-s", (els) => els.map((e) => e.dataset.id));
      await p.waitForFunction(() => document.querySelectorAll(".uso-btn .uso-s").length === 3);
      // Con ratón la cabecera se esconde: se acerca el puntero al borde de arriba.
      const cabecera = async () => { if (!movil) { await p.mouse.move(ancho / 2, 300); await p.mouse.move(ancho / 2, 3, { steps: 3 }); await p.waitForTimeout(400); } };
      await cabecera();
      r.orden = await anillos();
      r.titulo = await p.getAttribute(".uso-btn", "aria-label");
      const dentro = (sel) => p.$eval(sel, (e) => { const c = e.getBoundingClientRect(); return c.width > 0 && c.left >= 0 && c.right <= innerWidth && c.top >= 0 && c.bottom <= innerHeight; });
      r.botonDentro = await dentro(".uso-btn");
      r.ajustesDentro = await dentro(".top-aj");
      // En el móvil, la cabecera en una sola fila y la cifra sin partir: también sin conexión, y en la
      // vista de una empresa con una sola suscripción (título largo, que se ve entero).
      const unaFila = () => p.$eval(".top", (e) => new Set([...e.querySelectorAll("h1,.uso,#sync,.top-aj")].map((x) => { const c = x.getBoundingClientRect(); return Math.round((c.top + c.bottom) / 16); })).size === 1 && e.querySelector(".uso-btn").getBoundingClientRect().height < 40 && e.querySelector(".top-aj").getBoundingClientRect().right <= innerWidth);
      r.unaFila = !movil || await unaFila();
      const html = await p.$eval(".top", (e) => e.innerHTML);
      await p.$eval("#sync", (e) => { e.lastChild.textContent = "Sin conexión con el PC"; });
      r.unaFilaSinConexion = !movil || await unaFila();
      await p.$eval(".top", (e, antes) => {
        e.innerHTML = antes;
        e.querySelector("h1").textContent = "Mi tienda online";
        e.querySelector(".uso").classList.remove("varias");
        [...e.querySelectorAll(".uso-s")].slice(1).forEach((x) => x.remove());
      }, html);
      r.tituloEntero = !movil || (await unaFila() && await p.$eval(".top h1", (e) => e.scrollWidth <= e.clientWidth));
      await p.reload();
      await p.waitForFunction(() => document.querySelectorAll(".uso-btn .uso-s").length === 3);
      await cabecera();
      r.sinDesborde = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
      await p.screenshot({ path: `${carpeta}/cabecera-${ancho}-${tema}.png`, clip: { x: movil ? 0 : ancho - 640, y: 0, width: movil ? ancho : 640, height: 60 } });
      await p.focus(".uso-btn");
      await p.keyboard.press("Enter");
      await p.waitForSelector(".uso-pop:not([hidden]) .uso-sus");
      await p.waitForTimeout(400);
      r.panelDentro = await dentro(".uso-pop");
      await p.screenshot({ path: `${carpeta}/panel-${ancho}-${tema}.png` });
      await p.click('[aria-label="Hacer principal OpenCode Go"]');
      await p.waitForFunction(() => document.querySelector(".uso-btn .uso-s").dataset.id === "opencode-go");
      r.abiertoTras = await p.isVisible(".uso-pop");
      await p.keyboard.press("Escape");
      r.cerrado = await p.isHidden(".uso-pop");
      r.foco = await p.evaluate(() => document.activeElement.className);
      r.ordenTras = await anillos();
      await cabecera();
      await p.screenshot({ path: `${carpeta}/cabecera-opencode-${ancho}-${tema}.png`, clip: { x: movil ? 0 : ancho - 640, y: 0, width: movil ? ancho : 640, height: 60 } });
      // De vuelta a Claude, para la siguiente pasada.
      await p.click(".uso-btn");
      await p.click('[aria-label="Hacer principal Claude"]');
      await p.waitForFunction(() => document.querySelector(".uso-btn .uso-s").dataset.id === "claude");
      await ctx.close();
    }
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
