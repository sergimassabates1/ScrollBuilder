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
  const solo = (p) => p.locator('.pr-solo[data-proyecto="p0"]');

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
  res.avance = await bloque(pc).locator(".pr-avance span").textContent();
  await foto(pc, "1280-2-proyectos");

  // La portada: objetivo en grande, lo que espera y las cuatro puertas; cada una en su pantalla y se vuelve
  await bloque(pc).locator(".pr-meta").click();
  await pc.waitForSelector('.pr-puerta[data-puerta="trabajo"] .pr-cifra');
  res.medida = await solo(pc).locator(".pr-med span").textContent();
  res.tramos = [await solo(pc).locator(".pr-tramos i").count(), await solo(pc).locator(".pr-tramos i.on").count()];
  res.te_espera = await pc.locator(".pr-parte .pr-fila").first().textContent();
  res.puertas = await pc.locator(".pr-puerta-n").allTextContents();

  // Cambiar texto y fecha, y que aguante una recarga
  await solo(pc).locator(".pr-med .pr-link").click();
  await solo(pc).locator("textarea").fill("Vender 200 cajas");
  await solo(pc).locator("input[type=date]").fill("2030-03-15");
  await foto(pc, "1280-4-cambiar");
  await solo(pc).locator("button[type=submit]").click();
  await pc.waitForSelector(".pr-editar", { state: "detached" });
  await pc.reload();
  // La recarga devuelve al proyecto que estaba abierto, cuando la app acaba de arrancar: pedir la lista antes
  // de eso la ve o no según quién llegue primero.
  await pc.waitForSelector("html[data-sb-listo]");
  await solo(pc).waitFor();
  res.tras_recargar = [await solo(pc).locator(".pr-obj").textContent(), await solo(pc).locator(".pr-med span").textContent()];

  // Alguien lo cambia en otro sitio con el editor abierto: no se pisa sin avisar
  await solo(pc).locator(".pr-med .pr-link").click();
  await solo(pc).locator("textarea").fill("Lo mío");
  const desdeFuera = () => pc.evaluate(async () => {
    const { proyectos } = await window.BandejaExt.api("/api/proyectos-estado");
    const o = proyectos[0].objetivo;
    await window.BandejaExt.api(`/api/arbol/${o.id}`, { metodo: "PATCH", cuerpo: { if_version: o.version, title: "Desde otro sitio" } });
  });
  await desdeFuera();
  await pc.waitForTimeout(900); // que llegue el aviso de cambios: el editor no se repinta
  res.sigue_escrito = await solo(pc).locator("textarea").inputValue();
  await solo(pc).locator("button[type=submit]").click();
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
  await bloque(movil).locator(".pr-meta").click();
  await movil.waitForSelector('.pr-puerta[data-puerta="trabajo"] .pr-cifra');
  res.movil_desborda = res.movil_desborda || await desborda(movil);
  await foto(movil, "375-3-portada");
  await solo(movil).locator(".pr-med .pr-link").click();
  res.movil_desborda = res.movil_desborda || await desborda(movil);
  await foto(movil, "375-4-cambiar");
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
