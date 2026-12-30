// La foto de los objetivos y la lámina común, en el Feed y en el chat, en claro y en oscuro:
// node feed_objetivos_navegador.js <playwright> <url> <carpeta de capturas>. Última línea: JSON. Datos ficticios.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2, colorScheme: "dark", serviceWorkers: "block" })).newPage();
  const res = { errores: [] };
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector(".cj-post .pz-metas", { timeout: 15000 });
  await p.evaluate(() => document.fonts.ready);
  await p.waitForTimeout(500);
  const visibles = (sel) => p.$$eval(sel, (l) => l.filter((x) => x.offsetParent).map((x) => x.textContent));
  // El aspecto de cada lámina con texto: el mismo en un post suelto y en un grupo
  const estilos = (raiz) => p.$$eval(`${raiz} .pz-lamina`, (l) => l.map((x) => {
    const c = getComputedStyle(x), m = getComputedStyle(x.querySelector(".pz-mas") || x.parentElement.querySelector(".pz-mas"));
    return [c.backgroundColor, c.borderTopColor, c.borderRadius, m.color, m.fontSize, m.fontWeight].join("|");
  }));
  res.fotos = await p.locator(".cj-post .pz-metas").count();
  res.plegada = await visibles(".pz-meta-t");
  res.cambios = await visibles(".pz-cambio");
  res.sueltos = await p.$$eval(".cj-post dl:not(.cj-cifras)", (l) => l.filter((x) => !x.closest(".pz-lamina")).length);
  res.estrellas = await p.locator(".cj-post .pz-rec").count();
  const foto = p.locator(".cj-post").first();
  await foto.screenshot({ path: `${OUT}/objetivos-plegada.png` });
  for (const [k, post] of (await p.locator(".cj-post").all()).entries()) await post.screenshot({ path: `${OUT}/objetivos-post-${k}.png` });
  let todos = await estilos(".cj-post");
  await p.locator(".pz-metas .pz-mas").click();
  await p.waitForTimeout(200);
  res.abierta = (await visibles(".pz-meta-t")).length;
  res.texto_boton = await p.locator(".pz-metas .pz-mas").textContent();
  await foto.screenshot({ path: `${OUT}/objetivos-abierta.png` });
  await p.emulateMedia({ colorScheme: "light" });
  await foto.screenshot({ path: `${OUT}/objetivos-claro.png` });
  await p.emulateMedia({ colorScheme: "dark" });
  res.desborda = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  for (const [w, alto] of [[375, 667], [1280, 800], [390, 844]]) {
    await p.setViewportSize({ width: w, height: alto });
    await p.waitForTimeout(300);
    await p.screenshot({ path: `${OUT}/objetivos-vista-${w}.png` });
    res.desborda = res.desborda || await p.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  }
  await p.evaluate(() => window.BandejaExt.abrirSesion("s3"));
  await p.locator(".turno .pq-post .pz-texto > .pz-mas, .turno .pq-post .pq-q > .pz-mas").first().click();
  await p.waitForSelector(".turno .pq-post .pz-lamina");
  await p.waitForTimeout(300);
  todos = todos.concat(await estilos(".turno .pq-post"));
  await p.locator(".turno .pq-post").first().screenshot({ path: `${OUT}/objetivos-chat.png` });
  res.estilos = [...new Set(todos)];
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
