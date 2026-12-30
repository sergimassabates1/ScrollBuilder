// «El hilo» de «En directo»: números, detalle, arrastre y teclado.
// Uso: node hilo_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, colorScheme: "light" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("console", (m) => { if (m.type() === "error") errores.push(m.text()); });
  const foto = async (n) => { await p.waitForTimeout(400); await p.screenshot({ path: `${carpeta}/hilo-${ancho}-${n}.png` }); };
  const rechazo = p.waitForEvent("console", (m) => /401/.test(m.text()));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await rechazo;
  errores.length = 0;
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("directo"));
  await p.waitForSelector(".hilo:not(.dxc) .hilo-f");
  await p.waitForSelector(".dxa-c");
  await p.mouse.move(Number(ancho) - 20, 700);
  const out = { deEntrada: await p.locator(".hilo:not(.dxc) .hilo-punto").count() };
  await p.locator(".hilo:not(.dxc) [data-mas]").click();
  out.numeros = await p.locator(".hilo:not(.dxc) .hilo-n").allTextContents();
  const filas = () => p.locator(".hilo:not(.dxc) .hilo-nom").evaluateAll((es) => es.map((e) => [...e.children].filter((x) => x.tagName !== "BUTTON" && !x.classList.contains("hilo-sw")).map((x) => x.textContent).join(" · ")));
  out.filas = await filas();
  const ver = p.locator('[data-tareas="tienda"]');
  await ver.click();
  out.tareas = await p.locator(".hilo-tareas h3").allTextContents();
  await foto("7-tareas");
  await ver.click();
  out.cabecera = await p.locator(".hilo:not(.dxc) .hilo-cab h2, .hilo-cols span").allTextContents();
  await foto("1");
  await p.locator(".hilo-modo").waitFor();
  out.equipoPlegado = !(await p.locator(".dxc .hilo-ls").isVisible());
  await p.locator(".dxc .hilo-mas").click();
  out.equipo = await p.locator(".dxc .hilo-nom > span").allTextContents();
  await foto("8-equipo");
  await p.locator(".dxc .hilo-mas").click();
  out.automodePlegado = !(await p.locator(".dx-ap").isVisible());
  await p.locator(".hilo-modo").click();
  out.automodeAbierto = await p.locator(".dx-ap").isVisible();
  await p.locator(".hilo-modo").click();
  await p.locator('[data-ver="blog"]').click();
  await p.locator('[data-pausar="blog"]').click();
  await p.locator(".hilo-nom small").waitFor();
  out.enPausa = (await filas()).filter((t) => t.includes("en pausa"));
  await foto("9-pausa");
  await p.locator('[data-pausar="blog"]').click();
  await p.locator(".hilo-nom small").waitFor({ state: "detached" });
  out.detalle = await p.locator(".hilo-d").textContent();
  await foto("2-detalle");
  await p.locator(".hilo-nom", { hasText: "Blog" }).click(); // el nombre también lo abre y lo cierra
  out.cerrado = await p.locator(".hilo-d").count() === 0;
  const guardado = () => p.waitForResponse((r) => r.request().method() === "PUT" && /directo\/semana/.test(r.url()));
  const llevar = async (id, frac) => {
    // Tras guardar la vista se repinta: se espera a que el punto esté puesto.
    const caja = async (sel) => { for (;;) { const c = await p.locator(sel).boundingBox(); if (c) return c; await p.waitForTimeout(50); } };
    await p.waitForTimeout(400);
    const l = await caja(`[data-linea="${id}"]`), k = await caja(`[data-punto="${id}"]`);
    const y = k.y + k.height / 2, g = guardado();
    await p.mouse.move(k.x + k.width / 2, y);
    await p.mouse.down();
    await p.mouse.move(l.x + l.width * frac, y, { steps: 5 });
    await p.mouse.up();
    await g;
  };
  // Un toque descentrado en el punto, sin mover, no cambia nada; un repintado a medias no lo corta.
  const k0 = await p.locator('[data-punto="tienda"]').boundingBox();
  await p.mouse.move(k0.x + k0.width / 2 + 12, k0.y + k0.height / 2);
  await p.mouse.down(); await p.mouse.move(k0.x + k0.width / 2 + 13, k0.y + k0.height / 2); await p.mouse.up();
  await p.waitForTimeout(600);
  const l0 = await p.locator('[data-linea="app"]').boundingBox(), a0 = await p.locator('[data-punto="app"]').boundingBox(), g0 = guardado();
  await p.mouse.move(a0.x + a0.width / 2, a0.y + a0.height / 2);
  await p.mouse.down(); await p.mouse.move(l0.x + l0.width * 0.8, a0.y + a0.height / 2, { steps: 3 });
  await p.evaluate(() => window.SBT.render());
  await p.mouse.move(l0.x + l0.width * 0.6, a0.y + a0.height / 2, { steps: 3 }); await p.mouse.up();
  await g0;
  await llevar("blog", 0.5);
  await p.locator('[data-punto="tienda"]').focus();
  const g = guardado();
  await p.keyboard.press("ArrowLeft");
  await g;
  await p.evaluate(() => window.SBT.render());
  out.foco = await p.evaluate(() => document.activeElement.dataset.punto || "");
  await llevar("blog", 1);
  // Con un guardado en camino, volver a lo de antes también se envía, y después: manda lo último.
  let envios = 0;
  await p.route("**/api/directo/semana/tienda", async (r) => { if (!envios++) await new Promise((ok) => setTimeout(ok, 1500)); await r.continue(); });
  const sale = p.waitForRequest((r) => r.method() === "PUT");
  await p.locator('[data-punto="tienda"]').focus();
  await p.keyboard.press("ArrowLeft");
  await sale;
  const l1 = await p.locator('[data-linea="tienda"]').boundingBox(), k1 = await p.locator('[data-punto="tienda"]').boundingBox(), y1 = k1.y + k1.height / 2;
  const los2 = guardado().then(() => guardado());
  await p.mouse.move(k1.x + k1.width / 2, y1); await p.mouse.down();
  await p.mouse.move(l1.x + l1.width * 0.6, y1, { steps: 3 }); await p.mouse.move(l1.x + (l1.width * 39) / 90, y1, { steps: 3 }); await p.mouse.up();
  await los2;
  await p.waitForTimeout(300);
  out.ultimo = await p.locator('[data-punto="tienda"]').getAttribute("aria-valuenow");
  out.sinScrollLateral = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  await p.emulateMedia({ colorScheme: "dark" });
  await p.mouse.move(Number(ancho) - 20, 700);
  await foto("3-oscuro");
  // Los extremos: muchos proyectos, uno con el nombre largo, uno al tope y lo de fuera.
  await p.emulateMedia({ colorScheme: "light" });
  if (await p.locator(".hilo:not(.dxc) [data-mas]").count()) await p.locator(".hilo:not(.dxc) [data-mas]").click(); // «Ver menos»
  // El id es el del proyecto (el de las automáticas, si lo tiene): «Tienda» es «tienda»
  const hilo = (nombre, color, pct, limite) => ({ id: nombre.split(" ")[0].toLowerCase(), name: nombre, color, pct, dia: 1, limite, conLimite: limite !== null, enMarcha: 0 });
  await p.route("**/api/directo/semana", (r) => r.fulfill({ json: { u: 80, techo: 90, at: new Date().toISOString(), resetsAt: null, porHora: null, resto: 6, limitable: true, quitable: true,
    proyectos: [hilo("Tienda", "#2a78d6", 30, 30), hilo("Blog de recetas de temporada para toda la familia", "#eb6834", 16, 40), hilo("App", "#2a78d6", 12, null), hilo("Web", "#1baf7a", 9, 20), hilo("Docs", "#b88a00", 4, null), hilo("Taller", "#c9557a", 2, null), hilo("Notas", "#00929e", 0.6, null), hilo("Otro", "#8a6f52", 0, null)] } }));
  await p.evaluate(() => window.SBN.refrescarSecciones("directo"));
  await p.waitForSelector(".hilo:not(.dxc) .hilo-f.tope"); // los datos nuevos, no los de antes
  out.extremos = { filas: await p.locator(".hilo:not(.dxc) .hilo-punto").count(), tope: await p.locator(".hilo-f.tope").count() };
  await foto("4-extremos");
  const mas = p.locator(".hilo:not(.dxc) [data-mas]");
  out.extremos.mas = [await mas.textContent()];
  await mas.click();
  out.extremos.todas = await p.locator(".hilo:not(.dxc) .hilo-punto").count();
  out.extremos.mas.push(await mas.textContent());
  await foto("5-todos");
  await mas.click();
  // Un reparto propio: el punto es la parte de cada uno, y pasarse no es un aviso.
  await p.route("**/api/directo/semana", (r) => r.fulfill({ json: { u: 40, techo: 90, at: new Date().toISOString(), resetsAt: null, porHora: null, resto: 0, limitable: true, quitable: false, partes: true,
    proyectos: [hilo("Tienda", "#2a78d6", 30, 20), hilo("Blog", "#eb6834", 10, 70), hilo("App", "#1baf7a", 0, 0)] } }));
  await p.evaluate(() => window.SBN.refrescarSecciones("directo"));
  await p.waitForSelector('[data-ver="blog"]');
  await p.locator(".hilo:not(.dxc) [data-mas]").click(); // son tres: el tercero, tras «Ver los 3 proyectos»
  await p.locator('[data-ver="tienda"]').click();
  out.partes = { filas: await filas(), cabecera: await p.locator(".hilo:not(.dxc) .hilo-cab h2, .hilo-cols span").allTextContents(), detalle: await p.locator(".hilo-d").textContent(), tope: await p.locator(".hilo-f.tope").count(), punto: await p.locator('[data-punto="app"]').getAttribute("aria-valuetext") };
  await foto("6-partes");
  out.sinScrollLateral = out.sinScrollLateral && await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
