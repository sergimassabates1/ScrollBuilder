// «En directo» cuenta lo mismo que el Feed: publicaciones, no consultas. node directo_feed_navegador.js <playwright> <url> <capturas>
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  for (const [nombre, viewport] of [["movil", { width: 390, height: 844 }], ["pc", { width: 1280, height: 900 }]]) {
    const ctx = await b.newContext({ serviceWorkers: "block", viewport });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    await p.waitForTimeout(800);
    const feed = await p.locator(".cj-post:not(.sale)").count();
    await p.screenshot({ path: `${OUT}/directo-feed-${nombre}-1-feed.png` });
    await p.evaluate(() => window.SBT.setView("directo"));
    const boton = p.locator("[data-dxh=feed], [data-act=dxfeed]");
    // plegada o desplegada, la sección dice lo mismo en su línea de resumen
    const linea = p.getByText(/te esperan? en el Feed|más en el Feed/).filter({ visible: true });
    await linea.first().waitFor();
    // sin tareas no hay secciones: lo dice la portada; con ellas, se despliega «Te esperan a ti»
    const seccion = p.getByText("Te esperan a ti", { exact: true }).filter({ visible: true });
    if (await seccion.count() && !(await boton.count())) await seccion.first().click();
    await p.waitForTimeout(1200);
    const lineas = await linea.allTextContents();
    await p.screenshot({ path: `${OUT}/directo-feed-${nombre}-2-directo.png` });
    res[nombre] = { feed, lineas, filas: await p.locator(".dxh-fila").count(), boton: await boton.count() };
    // recargando ya en «En directo», el número es el mismo aunque las cartas lleguen después
    await p.reload();
    await linea.first().waitFor();
    await p.waitForTimeout(2500);
    res[nombre].trasRecargar = await linea.allTextContents();
    // con la lista abierta (el caso más estrecho) la línea se lee entera
    if (!(await boton.count())) { await seccion.first().click(); await p.waitForTimeout(600); }
    res[nombre].cortada = await linea.last().evaluate((x) => x.scrollWidth > x.clientWidth);
    await p.screenshot({ path: `${OUT}/directo-feed-${nombre}-3-abierta.png` });
    // el botón lleva de verdad al Feed
    await boton.first().click();
    await p.locator(".cj-post").first().waitFor();
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
