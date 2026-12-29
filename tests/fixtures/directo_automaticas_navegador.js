// «Tareas automáticas» en «En directo»: se encienden, se cambian y se apagan sin ir a Ajustes.
// Uso: node directo_automaticas_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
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
  const out = { ...linea, sinElegir: await ok.getAttribute("aria-disabled"), equipoAntes: await p.locator(".dxc").isVisible() };
  await foto("1-apagadas");
  await sw("tienda").click();
  // Ni cuántas ni hasta qué %: eso son las barras de «Tu equipo»
  out.numeros = /\d+ ?%|a la vez/.test(await p.locator(".aut").innerText());
  out.sinPulsar = envios.length; // elegir no gasta nada
  await foto("2-elegido");
  await ok.focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelector(".aut-estado").textContent !== "Apagadas");
  out.focoTras = await p.evaluate(() => document.activeElement.dataset.foco);
  out.encendidas = await estado.textContent();
  out.envios = envios.map((e) => e[0]);
  await p.locator(".dxc").waitFor();
  // Las barras: el punto derecho es el máximo; arrastrado o con el teclado, se guarda solo
  if (!(await p.locator("#dxc-filas").isVisible())) await p.locator(".dxc .hilo-mas").click();
  const maxi = p.locator('[data-asa="max"]'), mini = p.locator('[data-asa="min"]');
  const rotulo = p.locator('[data-c="tareas"] .dxc-n');
  const puesto = (vale) => p.waitForFunction(async (v) => { const c = (await BandejaExt.api("/api/automaticas")).concurrencia; return c.max === v[0] && c.min === v[1] && c.techo === v[2]; }, vale);
  out.maxAntes = await maxi.getAttribute("aria-valuenow");
  await foto("3-encendidas");
  const caja = await p.locator('[data-c="tareas"] .hilo-l').boundingBox(), a = await maxi.boundingBox();
  await p.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
  await p.mouse.down();
  await p.mouse.move(caja.x + caja.width * 18 / 40, a.y + a.height / 2, { steps: 5 });
  await p.mouse.up();
  await puesto([18, 4, null]);
  await mini.focus();
  await p.keyboard.press("Home");
  await p.locator('[data-asa="techo"]').focus();
  await p.keyboard.press("End");
  await puesto([18, 0, 100]);
  await p.waitForFunction(() => !document.querySelector(".dxc").classList.contains("pendiente"));
  out.barra = await rotulo.textContent();
  await maxi.focus();
  await p.keyboard.press("Home"); // el máximo no baja de 1
  await puesto([1, 0, 100]);
  await p.keyboard.press("End");
  await puesto([40, 0, 100]);
  await foto("4-barras");
  await p.locator('[data-foco="abrir"]').click();
  out.focoSigue = await p.evaluate(() => document.activeElement.dataset.foco);
  // Otra pantalla enciende otro proyecto mientras esta tiene algo elegido: no se guarda encima
  await sw("blog").click();
  await p.evaluate(async () => { const d = await BandejaExt.api("/api/automaticas"); await BandejaExt.api("/api/automaticas/proyectos", { metodo: "PUT", cuerpo: { if_version: d.version, proyectos: ["tienda", "app"] } }); });
  if (await ok.isVisible()) await ok.click();
  await p.waitForFunction(() => document.querySelector(".aut-mal").textContent.startsWith("Otra pantalla") && document.querySelector(".aut-estado").textContent.includes(","));
  out.trasChoque = await estado.textContent();
  errores.splice(0, errores.length, ...errores.filter((e) => !/409/.test(e)));
  await sw("tienda").click();
  await sw("app").click();
  out.boton = await ok.textContent();
  await ok.click();
  await p.waitForFunction(() => document.querySelector(".aut-estado").textContent === "Apagadas");
  out.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
