// «Proyectos» y «Tus proyectos» a 1280 y a 375: node proyectos_navegador.js <playwright> <url> <capturas> <idioma>. Última línea:
// JSON. Datos inventados.
const [, , PW, URL, OUT, IDIOMA] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const res = { errores: [] };
  const entrar = async (opciones) => {
    const p = await (await b.newContext({ ...opciones, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector(".cj-post", { timeout: 20000 });
    await p.evaluate(() => document.fonts.ready);
    return p;
  };
  const foto = (p, nombre) => p.screenshot({ path: `${OUT}/${nombre}-${IDIOMA}.png` });
  const desborda = (p) => p.evaluate(() => document.documentElement.scrollWidth > innerWidth || [...document.querySelectorAll("#content")].some((c) => c.scrollWidth > c.clientWidth));
  const ir = async (p) => { await p.evaluate(() => window.BandejaExt.irA("proyectos")); await p.waitForSelector(".pr-bloque"); };
  const bloque = (p) => p.locator('.pr-bloque[data-proyecto="p0"]');

  // --- ordenador ---
  const pc = await entrar({ viewport: { width: 1280, height: 800 } });
  await pc.waitForSelector(".pr-lado .pr-linea");
  res.lineas = await pc.$$eval(".pr-linea b", (l) => l.map((x) => x.textContent));
  res.ver = await pc.locator(".pr-lado .pr-link").textContent();
  res.solapa = await pc.evaluate(() => document.querySelector(".pr-lado").getBoundingClientRect().left < document.querySelector(".cj-post").getBoundingClientRect().right);
  res.desborda = await desborda(pc);
  await foto(pc, "1280-1-feed");
  await pc.locator(".pr-lado .pr-link").click();
  await pc.waitForSelector(".pr-bloque");
  res.bloques = await pc.locator(".pr-bloque").count();
  res.lado_fuera_del_feed = await pc.locator(".pr-lado").count();
  res.medida = await bloque(pc).locator(".pr-med span").textContent();
  res.tramos = [await bloque(pc).locator(".pr-tramos i").count(), await bloque(pc).locator(".pr-tramos i.on").count()];
  await foto(pc, "1280-2-proyectos");
  await bloque(pc).locator(".pr-obj").click();
  await pc.waitForSelector(".pr-volver");
  res.te_espera = await pc.locator(".pr-parte .pr-fila").first().textContent();
  await foto(pc, "1280-3-detalle");
  await pc.locator(".pr-volver").click();

  // Cambiar texto y fecha, y que aguante una recarga
  await bloque(pc).locator(".pr-med .pr-link").click();
  await bloque(pc).locator("textarea").fill("Vender 200 cajas");
  await bloque(pc).locator("input[type=date]").fill("2030-03-15");
  await foto(pc, "1280-4-cambiar");
  await bloque(pc).locator("button[type=submit]").click();
  await pc.waitForSelector(".pr-editar", { state: "detached" });
  await pc.reload();
  await pc.waitForFunction(() => window.BandejaExt && document.querySelector("#content"));
  await ir(pc);
  res.tras_recargar = [await bloque(pc).locator(".pr-obj").textContent(), await bloque(pc).locator(".pr-med span").textContent()];

  // Alguien lo cambia en otro sitio con el editor abierto: no se pisa sin avisar
  await bloque(pc).locator(".pr-med .pr-link").click();
  await bloque(pc).locator("textarea").fill("Lo mío");
  const desdeFuera = () => pc.evaluate(async () => {
    const { proyectos } = await window.BandejaExt.api("/api/proyectos-estado");
    const o = proyectos[0].objetivo;
    await window.BandejaExt.api(`/api/arbol/${o.id}`, { metodo: "PATCH", cuerpo: { if_version: o.version, title: "Desde otro sitio" } });
  });
  await desdeFuera();
  await pc.waitForTimeout(900); // que llegue el aviso de cambios: el editor no se repinta
  res.sigue_escrito = await bloque(pc).locator("textarea").inputValue();
  await bloque(pc).locator("button[type=submit]").click();
  await pc.waitForSelector(".pr-fallo");
  res.aviso = await pc.locator(".pr-fallo").textContent();
  res.guardado = await pc.evaluate(async () => (await window.BandejaExt.api("/api/proyectos-estado")).proyectos[0].objetivo.titulo);
  await foto(pc, "1280-5-choque");
  await pc.locator(".pr-acciones button[type=button]").click();
  await pc.evaluate(() => window.BandejaExt.irA("cartas"));
  await pc.waitForSelector(".pr-lado .pr-linea");
  await pc.setViewportSize({ width: 375, height: 667 });
  await pc.waitForTimeout(400);
  res.al_estrechar = await pc.locator(".pr-lado").count();

  // --- móvil ---
  const movil = await entrar({ viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  await movil.waitForTimeout(900);
  res.movil_resumen = await movil.locator(".pr-lado").count();
  await foto(movil, "375-1-feed");
  await ir(movil);
  res.movil_desborda = await desborda(movil);
  await foto(movil, "375-2-proyectos");
  await bloque(movil).locator(".pr-obj").click();
  await movil.waitForSelector(".pr-volver");
  res.movil_desborda = res.movil_desborda || await desborda(movil);
  await foto(movil, "375-3-detalle");
  await movil.locator(".pr-bloque .pr-med .pr-link").click();
  res.movil_desborda = res.movil_desborda || await desborda(movil);
  await foto(movil, "375-4-cambiar");
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
