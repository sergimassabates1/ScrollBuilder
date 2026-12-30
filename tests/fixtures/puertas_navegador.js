// Las cuatro puertas de un proyecto a 390 y a 1280: node puertas_navegador.js <playwright> <url> <capturas>.
// Última línea: JSON. Datos inventados.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const res = { errores: [], desbordan: [], textos: {} };
  for (const [ancho, alto, movil] of [[390, 844, true], [1280, 800, false]]) {
    const p = await (await b.newContext({ viewport: { width: ancho, height: alto }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector("#content", { timeout: 20000 });
    await p.evaluate(() => document.fonts.ready);
    const foto = async (nombre) => {
      await p.waitForTimeout(500);
      if (await p.evaluate(() => document.documentElement.scrollWidth > innerWidth || [...document.querySelectorAll("#content")].some((c) => c.scrollWidth > c.clientWidth))) res.desbordan.push(`${ancho}-${nombre}`);
      await p.screenshot({ path: `${OUT}/${ancho}-${nombre}.png` });
    };
    const ir = async () => { await p.evaluate(() => window.BandejaExt.irA("proyectos")); await p.waitForSelector(".pr-bloque"); };
    await p.waitForFunction(() => window.BandejaExt);
    await ir();
    await foto("1-lista");
    for (const [id, nombre] of [["cafe", "lleno"], ["huerta", "vacio"]]) {
      await p.locator(`.pr-bloque[data-proyecto="${id}"] .pr-nombre`).click();
      await p.waitForSelector('.pr-puerta[data-puerta="trabajo"] .pr-cifra');
      await foto(`2-portada-${nombre}`);
      for (const puerta of ["marca", "trabajo", "finanzas", "contenido"]) {
        await p.locator(`.pr-puerta[data-puerta="${puerta}"]`).click();
        await p.waitForFunction(() => !document.querySelector(".pr .loading"));
        if (puerta === "trabajo") await p.waitForSelector(".pr-grande", { timeout: 20000 });
        res.textos[`${nombre}-${puerta}`] = await p.locator(".pr").innerText();
        await foto(`3-${puerta}-${nombre}`);
        await p.locator(".pr-volver").click();
        res.foco = await p.evaluate(() => document.activeElement.dataset.foco);
      }
      await p.locator(".pr-volver").click();
    }
    // El botón del vacío deja el mensaje escrito en ese proyecto, sin enviarlo
    await p.locator('.pr-bloque[data-proyecto="huerta"] .pr-nombre').click();
    await p.locator('.pr-puerta[data-puerta="marca"]').click();
    await p.locator(".pr-nada .btn").click();
    await p.waitForFunction(() => [...document.querySelectorAll("textarea")].some((t) => t.value.includes("Huerta")));
    await p.waitForTimeout(300);
    res.pedido = await p.evaluate(() => [...document.querySelectorAll("textarea")].map((t) => t.value).find((v) => v.includes("Huerta")));
    await p.screenshot({ path: `${OUT}/${ancho}-4-pedir.png` });
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
