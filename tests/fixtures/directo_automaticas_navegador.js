// «Tareas automáticas» en «En directo»: se encienden, se cambian y se apagan sin ir a Ajustes.
// Uso: node directo_automaticas_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, colorScheme: "light" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [], envios = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("console", (m) => { if (m.type() === "error") errores.push(m.text()); });
  p.on("request", (r) => { if (r.method() === "PUT" && r.url().includes("/api/automaticas")) envios.push([new URL(r.url()).pathname, r.postDataJSON()]); });
  const foto = async (n) => { await p.waitForTimeout(400); await p.screenshot({ path: `${carpeta}/automaticas-${ancho}-${n}.png` }); };
  const rechazo = p.waitForEvent("console", (m) => /401/.test(m.text()));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await rechazo;
  errores.length = 0;
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("directo"));
  const estado = p.locator(".aut-estado"), ok = p.locator(".aut-ok"), sw = (id) => p.locator(`[data-foco="p-${id}"]`);
  await p.locator('[data-foco="abrir"]').waitFor();
  await foto("0-linea");
  const linea = { apagadas: await estado.textContent(), plegado: await ok.count() === 0 };
  await p.locator('[data-foco="abrir"]').click();
  await p.locator(".aut .au-lista").waitFor();
  // Sin nada elegido no hay un botón muerto: la frase de arriba dice qué tocar
  const botonMuerto = await p.locator('.aut-panel button[aria-disabled="true"]:not([data-foco^="n"])').count();
  const out = { ...linea, botonMuerto, pide: await p.locator(".aut > .aut-nota").first().textContent(), equipoAntes: await p.locator(".dxc").isVisible() };
  await foto("1-apagadas");
  await sw("tienda").click();
  out.propone = await p.locator(".aut-paso output").textContent();
  await p.locator('[data-foco="n-1"]').click();
  out.sinPulsar = envios.length; // elegir no gasta nada
  await foto("2-elegido");
  out.falta = await p.locator(".aut > .aut-nota").first().textContent();
  // Un choque con las tres apagadas vacía lo elegido y «Encender» se va: el foco no se queda en la nada
  await p.route("**/api/automaticas/proyectos", (r) => r.fulfill({ status: 409, contentType: "application/json", body: '{"error":"conflicto"}' }), { times: 1 });
  await ok.focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelector(".aut-mal").textContent.startsWith("Otra pantalla") && !document.querySelector(".aut-ok"));
  out.focoChoque = await p.evaluate(() => document.activeElement.dataset.foco || null);
  errores.length = 0;
  envios.length = 0;
  await sw("tienda").click();
  await p.locator('[data-foco="n-1"]').click();
  await ok.focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelector(".aut-estado").textContent !== "Apagadas");
  out.focoTras = await p.evaluate(() => document.activeElement.dataset.foco);
  out.encendidas = await estado.textContent();
  out.envios = envios.map((e) => e[0]);
  await p.locator(".dxc").waitFor();
  await foto("3-encendidas");
  await p.locator('[data-foco="abrir"]').click();
  out.focoSigue = await p.evaluate(() => document.activeElement.dataset.foco);
  // Otra pantalla sube el número mientras esta tiene algo elegido: no se guarda encima
  await sw("blog").click();
  await p.evaluate(() => BandejaExt.api("/api/automaticas/concurrencia", { metodo: "PUT", cuerpo: { max: 12 } }));
  if (await ok.isVisible()) await ok.click();
  await p.waitForFunction(() => document.querySelector(".aut-mal").textContent.startsWith("Otra pantalla") && document.querySelector(".aut-estado").textContent.includes("12"));
  out.trasChoque = await estado.textContent();
  errores.splice(0, errores.length, ...errores.filter((e) => !/409/.test(e)));
  await sw("tienda").click();
  out.boton = await ok.textContent();
  await ok.click();
  await p.waitForFunction(() => document.querySelector(".aut-estado").textContent === "Apagadas");
  // Se corta la red al guardar y, al releer, otra pantalla había cambiado algo: nada queda elegido
  await p.locator('[data-foco="abrir"]').click();
  await sw("blog").click();
  await p.evaluate(() => BandejaExt.api("/api/automaticas/concurrencia", { metodo: "PUT", cuerpo: { max: 6 } }));
  await p.route("**/api/automaticas/proyectos", (r) => r.abort());
  await ok.click();
  const mal = p.locator(".aut-mal");
  await mal.filter({ hasText: /\S/ }).waitFor();
  out.redConCambio = [await mal.textContent(), await sw("blog").getAttribute("aria-checked")];
  // Con el PC colgado (no contesta ni al guardar ni al releer) el aviso no se hace esperar
  await sw("blog").click();
  await quitar(p, "**/api/automaticas/proyectos");
  await p.clock.install();
  await p.clock.pauseAt(Date.now() + 1000); // solo avanza lo que se le pide
  let colgadas = 0;
  await p.route(/\/api\/automaticas(\/proyectos)?$/, () => { colgadas++; });
  await ok.click();
  await p.clock.runFor(20100);
  for (let i = 0; i < 100 && colgadas < 2; i++) await new Promise((r) => setTimeout(r, 50));
  await p.clock.runFor(4400); // 24,5 s en total: el resto hasta 25 es del equipo
  for (let i = 0; i < 20 && !(out.colgado = await mal.textContent()); i++) await new Promise((r) => setTimeout(r, 50));
  errores.splice(0, errores.length, ...errores.filter((e) => !/ERR_FAILED|Failed to load/.test(e)));
  out.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  out.errores = errores;
  await p.unrouteAll({ behavior: "ignoreErrors" }); await p.context().close();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
