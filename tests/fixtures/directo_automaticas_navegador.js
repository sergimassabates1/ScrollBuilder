// «Tareas automáticas» en «En directo»: se encienden, se apagan, se priorizan, se paran, se vetan y se reparten
// desde la vista, sin ir a Ajustes. Uso: node directo_automaticas_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar, unaVez, abrirFilas } = require("./rutas");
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
  p.on("request", (r) => { if (r.method() !== "GET" && r.url().includes("/api/automaticas")) envios.push(`${r.method()} ${new URL(r.url()).pathname}`); });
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
  await abrirFilas(p);
  const sw = (id) => p.locator(`[data-sw="${id}"]`);
  const abierta = (id) => p.locator(`[data-mando="${id}"]`);
  const estadoDe = (id) => sw(id).getAttribute("aria-checked");
  // Lo guardado de verdad, leído del servidor
  const servidor = () => p.evaluate(() => BandejaExt.api("/api/automaticas"));
  const foco = () => p.evaluate(() => document.activeElement.dataset.sw || document.activeElement.dataset.prio || document.activeElement.dataset.pausar || document.activeElement.dataset.ver || document.activeElement.dataset.foco || null);
  await sw("tienda").waitFor();
  await sw("app").waitFor();
  await foto("0-linea");
  const out = {};
  out.apagadas = (await p.locator(".hilo-cab p").first().textContent());
  out.interruptoresApagados = await p.locator("[data-sw]").evaluateAll((els) => els.every((e) => e.getAttribute("aria-checked") === "false"));

  // Encender y apagar: un toque, sin confirmar, y con «Más ajustes» cerrado
  await sw("tienda").click();
  await p.waitForFunction(() => document.querySelector('[data-sw="tienda"]').getAttribute("aria-checked") === "true");
  out.encendida = await estadoDe("tienda");
  out.servidorEncendida = (await servidor()).proyectos.find((x) => x.id === "tienda").activo;
  out.envios = envios.slice();
  out.automodeTras = await p.locator(".dx-ap-b.on").textContent();
  await foto("1-encendida");

  // La fila abierta: prioritario, pausa y veto, cada uno con su envío y su foco
  await p.locator('[data-ver="tienda"]').click();
  await abierta("tienda").waitFor();
  await p.locator('[data-prio="tienda:1"]').click();
  await p.waitForFunction(() => document.querySelector('[data-prio="tienda:1"]').getAttribute("aria-checked") === "true");
  out.prioFoco = await foco();
  out.prioServidor = (await servidor()).proyectos.find((x) => x.id === "tienda").soloPrioritario;
  await p.locator('[data-pausar="tienda"]').click();
  await p.waitForFunction(() => document.querySelector('[data-pausar="tienda"]').textContent === "Reanudar");
  out.pausaFoco = await foco();
  out.pausaServidor = (await servidor()).pausa.scopes.includes("tienda");
  out.enPausaFila = await p.locator(".hilo-f:has([data-ver=\"tienda\"])").textContent();
  await p.locator('[data-pausar="tienda"]').click();
  await p.waitForFunction(() => document.querySelector('[data-pausar="tienda"]').textContent === "Pausar");
  out.pausaQuitada = (await servidor()).pausa.scopes.includes("tienda") === false;
  await p.locator('.au-sel[data-orden="tienda"]').selectOption("veto:tech");
  await p.locator(".au-orden").first().waitFor();
  out.vetoServidor = (await servidor()).directivas.some((x) => x.proyecto === "tienda" && x.tipo === "veto");
  await p.locator(".au-orden button").filter({ hasText: "Quitar" }).first().click();
  await p.waitForFunction(() => document.querySelectorAll(".au-orden").length === 0);
  out.vetoQuitado = (await servidor()).directivas.every((x) => !(x.proyecto === "tienda" && x.tipo === "veto"));
  await foto("2-fila");

  // Con dos encendidos sale el reparto, en «Más ajustes» (sigue siendo «En directo»)
  await sw("blog").click();
  await p.waitForFunction(() => document.querySelector('[data-sw="blog"]').getAttribute("aria-checked") === "true");
  await p.locator(".aut-abrir").click();
  await p.locator(".au-reparto").waitFor();
  await p.locator('.au-pct[aria-label="% de Tienda"]').fill("60");
  await p.locator('.au-pct[aria-label="% de Blog"]').fill("40");
  await p.locator(".au-guardar").click();
  await p.waitForFunction(async () => (await BandejaExt.api("/api/automaticas")).reparto.pct.tienda === 60);
  out.repartoServidor = (await servidor()).reparto.pct;
  await foto("3-reparto");

  // Ajustes ya no tiene el bloque: ni el texto ni sus controles
  await p.evaluate(() => BandejaExt.irA("ajustes"));
  await p.waitForTimeout(600);
  out.textoEnAjustes = await p.evaluate(() => document.body.innerText.includes("Tareas automáticas"));
  out.controlesEnAjustes = await p.evaluate(() => document.querySelectorAll("[data-sw], .aut, .aut-abrir, .au-reparto").length);
  await p.evaluate(() => BandejaExt.irA("directo"));
  await abrirFilas(p);
  await sw("tienda").waitFor();

  // Apagar los dos: vuelve a la frase de «Apagadas»
  await sw("tienda").click();
  await p.waitForFunction(() => document.querySelector('[data-sw="tienda"]').getAttribute("aria-checked") === "false");
  await sw("blog").click();
  await p.waitForFunction(() => document.querySelector('[data-sw="blog"]').getAttribute("aria-checked") === "false");
  out.apagadasTras = await p.locator(".hilo-cab p").first().textContent();
  out.servidorApagado = (await servidor()).proyectos.every((x) => !x.activo);

  // Choque: otra pestaña cambió el encendido antes. Se dice, se relee, y el foco se queda en el interruptor
  await unaVez(p, "**/api/automaticas/proyectos", (r) => r.fulfill({ status: 409, contentType: "application/json", body: '{"error":"conflicto"}' }));
  await sw("app").focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelector(".au-aviso").textContent.startsWith("Otra pestaña"));
  out.focoChoque = await foco();
  out.estadoChoque = await estadoDe("app");
  errores.length = 0;
  envios.length = 0;

  // Un guardado que sale bien: el foco vuelve al mismo interruptor
  await sw("app").focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelector('[data-sw="app"]').getAttribute("aria-checked") === "true");
  out.focoTras = await foco();
  out.envios = envios.slice();

  // Las barras de «Tu equipo» (el máximo y el mínimo) se guardan aparte, con su teclado y su arrastre
  await p.locator(".dxc").waitFor();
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
  await foto("4-encendidas");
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
  await maxi.press("Home"); // el máximo no baja de 1
  await puesto([1, 0, 100]);
  await maxi.press("End"); // la línea corta crece al soltar en el final; la vista puede repintarse y quitar el foco
  await puesto([10, 0, 100]);
  await quieta();
  out.crece = await maxi.getAttribute("aria-valuemax");
  await foto("5-barras");

  // Otra pantalla enciende otro proyecto mientras esta pestaña tiene el suyo viejo: no se guarda encima
  // Hasta que esta pestaña mande lo suyo no lee nada: el aviso del cambio la pondría al día a los 2 s y no habría choque
  let mandado = false;
  await p.route("**/api/automaticas", (r) => (mandado || r.request().method() !== "GET" ? r.continue() : r.abort()));
  // Lo pone «la otra pantalla»: con `?otra`, que la ruta de arriba no coge
  await p.evaluate(async () => { const d = await BandejaExt.api("/api/automaticas?otra"); await BandejaExt.api("/api/automaticas/proyectos", { metodo: "PUT", cuerpo: { if_version: d.version, proyectos: ["tienda", "app"] } }); });
  await p.route("**/api/automaticas/proyectos", (r) => { mandado = true; return r.continue(); });
  envios.length = 0;
  await sw("blog").click();
  await p.waitForFunction(() => document.querySelector(".au-aviso").textContent.startsWith("Otra pestaña"));
  // El interruptor se repinta al soltar la pulsación, un instante después del aviso
  await p.waitForFunction(() => document.querySelector('[data-sw="tienda"]').getAttribute("aria-checked") === "true");
  out.trasChoque = [await estadoDe("blog"), await estadoDe("app"), await estadoDe("tienda")];
  out.envioTrasChoque = envios.slice();
  await quitar(p, "**/api/automaticas/proyectos");
  await quitar(p, "**/api/automaticas");
  errores.splice(0, errores.length, ...errores.filter((e) => !/409|ERR_FAILED/.test(e)));

  // Lo encendido en la prueba del choque se apaga aquí, para que lo de después no mire nada encendido
  await sw("tienda").click();
  await p.waitForFunction(() => document.querySelector('[data-sw="tienda"]').getAttribute("aria-checked") === "false");
  await sw("app").click();
  await p.waitForFunction(() => document.querySelector('[data-sw="app"]').getAttribute("aria-checked") === "false");
  // Se corta la red al guardar y no llega: se dice, y lo que se tocó no queda encendido a medias
  const mal = p.locator(".au-aviso");
  const cortado = async (id, llega) => {
    await p.route("**/api/automaticas/proyectos", async (r) => {
      if (llega) await r.fetch({ postData: JSON.stringify(llega(r.request().postDataJSON())) });
      await r.abort();
    });
    await sw(id).click();
    await p.waitForFunction(() => document.querySelector(".au-aviso").textContent.startsWith("Sin conexión al guardar"));
    await p.waitForTimeout(200);
    const visto = [await mal.textContent(), await estadoDe("blog"), await estadoDe("app")];
    await quitar(p, "**/api/automaticas/proyectos");
    await mal.locator("p").click();
    return visto;
  };
  out.redSinLlegar = await cortado("blog");
  // Mientras tanto otra pantalla enciende un proyecto: se ve sin recargar
  out.redConCambio = await cortado("blog", (c) => ({ ...c, proyectos: ["app"] }));
  // Lo guardado llega y se pierde la respuesta: sale encendido, no «no se ha guardado»
  out.redLlegada = await cortado("blog", (c) => c);
  for (const id of ["blog", "app"]) {
    await sw(id).click();
    await p.waitForFunction((x) => document.querySelector(`[data-sw="${x}"]`).getAttribute("aria-checked") === "false", id);
  }

  // Con el PC colgado (no contesta ni al guardar ni al releer) el aviso no se hace esperar
  await p.clock.install();
  await p.clock.pauseAt(Date.now() + 1000); // solo avanza lo que se le pide
  let colgadas = 0;
  await p.route(/\/api\/automaticas(\/proyectos)?$/, () => { colgadas++; });
  await sw("blog").click();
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
