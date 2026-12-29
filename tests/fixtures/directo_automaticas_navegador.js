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
  const barras = p.locator("#dxc-filas"), equipoAntes = await p.locator(".dxc").isVisible();
  await p.locator('[data-foco="abrir"]').click();
  await barras.waitFor(); // el tope se ve antes de encender
  await p.locator('[data-foco="abrir"]').click();
  await barras.waitFor({ state: "hidden" });
  await p.locator('[data-foco="abrir"]').click();
  await barras.waitFor();
  // Sin nada elegido no hay un botón muerto: la frase de arriba dice qué tocar
  const botonMuerto = await p.locator('.aut-panel button[aria-disabled="true"]').count();
  const out = { ...linea, botonMuerto, pide: await p.locator(".aut > .aut-nota").first().textContent(), equipoAntes };
  await foto("1-apagadas");
  await sw("tienda").click();
  // Ni cuántas ni hasta qué %: eso son las barras de «Tu equipo»
  out.numeros = /\d+ ?%|a la vez/.test(await p.locator(".aut").innerText());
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
  await ok.focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelector(".aut-estado").textContent !== "Apagadas");
  out.focoTras = await p.evaluate(() => document.activeElement.dataset.foco);
  out.encendidas = await estado.textContent();
  out.envios = envios.map((e) => e[0]);
  await p.locator(".dxc").waitFor();
  // Las barras: el punto derecho es el máximo; arrastrados o con el teclado, se guardan solos
  if (!(await p.locator("#dxc-filas").isVisible())) await p.locator(".dxc .hilo-mas").click();
  const maxi = p.locator('[data-asa="max"]'), mini = p.locator('[data-asa="min"]');
  const poner = (cuerpo) => p.evaluate((c) => BandejaExt.api("/api/automaticas/concurrencia", { metodo: "PUT", cuerpo: c }), cuerpo);
  // Lo guardado de verdad, leído del servidor: [máximo, mínimo, techo]
  const puesto = async (vale) => {
    let hay;
    for (let i = 0; i < 80; i += 1) {
      hay = await p.evaluate(async () => { const c = (await BandejaExt.api("/api/automaticas")).concurrencia; return [c.max, c.min, c.techo]; });
      if (JSON.stringify(hay) === JSON.stringify(vale)) return;
      await p.waitForTimeout(100);
    }
    throw new Error(`se esperaba ${JSON.stringify(vale)} y hay ${JSON.stringify(hay)}`);
  };
  const quieta = () => p.waitForFunction(() => !document.querySelector(".dxc").classList.contains("pendiente"));
  // Coge el punto por su centro, esté o no el otro encima, y lo lleva `n` tareas en una línea de `escala`
  const arrastrar = async (asa, n, escala) => {
    const l = await p.locator('[data-c="tareas"] .hilo-l').boundingBox(), c = await asa.boundingBox();
    const x = c.x + c.width / 2, y = c.y + c.height / 2;
    await p.mouse.move(x, y);
    await p.mouse.down();
    await p.mouse.move(x + l.width * n / escala, y, { steps: 5 });
    await p.mouse.up();
  };
  out.maxAntes = await maxi.getAttribute("aria-valuenow");
  await foto("3-encendidas");
  await arrastrar(maxi, 10, 20);
  await puesto([18, 4, null]);
  await quieta();
  out.barra = await p.locator('[data-c="tareas"] .dxc-n').textContent();
  // La línea crece al guardar; con el punto otra vez en la mano, no: el mismo sitio daría el doble
  await poner({ min: 0, media: 0, max: 3 });
  await p.evaluate(() => SBN_CONC.recargar());
  await p.waitForFunction(() => document.querySelector('[data-asa="max"]').getAttribute("aria-valuemax") === "10");
  let entregar;
  const retenida = new Promise((r) => { entregar = r; });
  await p.route("**/api/concurrencia", async (r) => { if (r.request().method() === "PUT") await retenida; await r.continue(); });
  const enviado = p.waitForRequest((r) => r.method() === "PUT" && r.url().endsWith("/api/concurrencia"));
  await arrastrar(maxi, 7, 10);
  await enviado;
  const linea10 = await p.locator('[data-c="tareas"] .hilo-l').boundingBox(), c10 = await maxi.boundingBox();
  const y10 = c10.y + c10.height / 2, x9 = c10.x + c10.width / 2 - linea10.width / 10;
  await p.mouse.move(c10.x + c10.width / 2, y10);
  await p.mouse.down();
  await p.mouse.move(x9, y10, { steps: 3 });
  const llega = p.waitForResponse((r) => r.request().method() === "PUT" && r.url().endsWith("/api/concurrencia"));
  entregar();
  await (await llega).finished();
  await p.waitForTimeout(100);
  await p.mouse.move(x9 + 2, y10);
  await p.mouse.up();
  await puesto([9, 0, null]);
  await quieta();
  await quitar(p, "**/api/concurrencia");
  // Con el máximo pegado, se coge el mínimo; y con los dos juntos decide hacia dónde se tira
  await poner({ min: 2, media: 2, max: 3 });
  await p.evaluate(() => SBN_CONC.recargar());
  await p.waitForFunction(() => document.querySelector('[data-asa="max"]').getAttribute("aria-valuenow") === "3");
  await arrastrar(mini, 1, 10);
  await puesto([3, 3, null]);
  await quieta();
  await arrastrar(mini, -1, 10);
  await puesto([3, 2, null]);
  await quieta();
  // En la línea larga, 16 y 17 quedan a menos de un punto y el máximo tapa al mínimo: tirar hacia abajo baja el mínimo
  await poner({ min: 16, media: 16, max: 17 });
  await p.evaluate(() => SBN_CONC.recargar());
  await p.waitForFunction(() => document.querySelector('[data-asa="min"]').getAttribute("aria-valuenow") === "16" && document.querySelector('[data-asa="max"]').getAttribute("aria-valuenow") === "17");
  await mini.scrollIntoViewIfNeeded();
  out.encima = await mini.evaluate((el) => { const r = el.getBoundingClientRect(); return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).dataset.asa; });
  await arrastrar(mini, -1, Number(await maxi.getAttribute("aria-valuemax")));
  await puesto([17, 15, null]);
  await quieta();
  // Otra pantalla baja el máximo: mover aquí el mínimo no lo vuelve a subir
  await p.route("**/api/concurrencia", (r) => (r.request().method() === "GET" ? r.abort() : r.continue()));
  await poner({ min: 1, media: 1, max: 2 });
  await mini.focus();
  await p.keyboard.press("Home");
  await puesto([2, 0, null]);
  await quitar(p, "**/api/concurrencia");
  await quieta();
  await p.locator('[data-asa="techo"]').focus();
  await p.keyboard.press("End");
  await puesto([2, 0, 100]);
  await maxi.focus();
  await p.keyboard.press("Home"); // el máximo no baja de 1
  await puesto([1, 0, 100]);
  await p.keyboard.press("End"); // la línea corta crece al soltar en el final
  await puesto([10, 0, 100]);
  await quieta();
  out.crece = await maxi.getAttribute("aria-valuemax");
  await foto("4-barras");
  await p.locator('[data-foco="abrir"]').click();
  out.focoSigue = await p.evaluate(() => document.activeElement.dataset.foco);
  // Otra pantalla enciende otro proyecto mientras esta tiene algo elegido: no se guarda encima
  await sw("blog").click();
  await p.evaluate(async () => { const d = await BandejaExt.api("/api/automaticas"); await BandejaExt.api("/api/automaticas/proyectos", { metodo: "PUT", cuerpo: { if_version: d.version, proyectos: ["tienda", "app"] } }); });
  if (await ok.isVisible()) await ok.click();
  await p.waitForFunction(() => document.querySelector(".aut-mal").textContent.startsWith("Otra pantalla") && document.querySelector(".aut-estado").textContent.includes(","));
  out.trasChoque = await estado.textContent();
  errores.splice(0, errores.length, ...errores.filter((e) => !/409|ERR_FAILED/.test(e)));
  await sw("tienda").click();
  await sw("app").click();
  out.boton = await ok.textContent();
  await ok.click();
  await p.waitForFunction(() => document.querySelector(".aut-estado").textContent === "Apagadas");
  // Se corta la red al guardar y, al releer, otra pantalla había cambiado algo: nada queda elegido
  await p.locator('[data-foco="abrir"]').click();
  await sw("blog").click();
  await p.evaluate(async () => { const d = await BandejaExt.api("/api/automaticas"); await BandejaExt.api("/api/automaticas", { metodo: "PUT", cuerpo: { if_version: d.version, proyectos: [], aLaVez: d.aLaVez, limite: d.limite, repartir: !d.repartir } }); });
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
