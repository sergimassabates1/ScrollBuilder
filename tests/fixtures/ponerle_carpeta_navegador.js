// «Ponerle carpeta» desde el detalle de «En directo» y desde Ajustes.
// Uso: node ponerle_carpeta_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const fs = require("fs");
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: movil ? 667 : 800 }, hasTouch: movil, isMobile: movil, reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(20000);
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const foto = (n) => p.screenshot({ path: `${carpeta}/carpeta-${ancho}-${n}.png` });
  const dlg = p.locator(".proy-dlg");
  const crear = async () => { await dlg.locator(".btn.pri").first().click(); await dlg.waitFor({ state: "detached" }); };
  const desborda = () => p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);

  await p.evaluate(() => window.SBT.setView("directo"));
  await p.locator('.hilo[aria-label="La suscripción por proyecto"]').waitFor();
  if (await p.locator(".hilo [data-mas]").count()) await p.locator(".hilo [data-mas]").click();
  await p.locator('[data-ver="club"]').first().click();
  const boton = p.locator('[data-carpeta="club"]');
  // la vista se repinta sola: se busca y se desplaza de una vez, sin esperar a que esté quieta
  await boton.evaluate((e) => e.scrollIntoView({ block: "center" }));
  await foto("1-directo");
  out.desborda = await desborda();
  await boton.click();
  await dlg.locator("h2").waitFor();
  await foto("2-dialogo");
  await crear();
  await boton.waitFor({ state: "detached" });
  out.directo = await boton.count();
  await p.waitForFunction(() => document.activeElement && document.activeElement.dataset.ver === "club");
  out.focos = ["club"];
  await p.locator('[data-ver="viejo"]').first().click();
  out.cerrado = await p.locator('[data-carpeta="viejo"]').count();
  await foto("3-directo-hecho");

  await p.evaluate(() => window.SBT.setView("ajustes"));
  const otro = p.locator('[data-sin-carpeta="coro"]');
  await otro.evaluate((e) => e.scrollIntoView({ block: "center" }));
  await foto("4-ajustes");
  out.desborda = out.desborda || await desborda();
  await otro.locator("button").click();
  await crear();
  await otro.waitFor({ state: "detached" });
  out.ajustes = await otro.count();
  // La fila se va antes de que Ajustes termine de recargar: el foco vuelve al acabar, que con carga tarda.
  await p.waitForFunction(() => document.activeElement !== document.body).catch(() => null);
  out.focos.push(await p.evaluate(() => (document.activeElement === document.body ? "BODY" : "BODY no")));
  // Con Ajustes ya cargado: llega otro, y se le pone carpeta desde «En directo».
  const huerto = p.locator('[data-sin-carpeta="huerto"]');
  fs.writeFileSync(`${carpeta}/llega-ajustes`, "");
  await huerto.waitFor({ state: "attached" });
  out.llega = await huerto.count();
  await p.evaluate(() => window.SBT.setView("directo"));
  if (await p.locator('.hilo [data-mas][aria-expanded="false"]').count()) await p.locator(".hilo [data-mas]").click();
  await p.locator('[data-ver="huerto"]').first().click();
  await p.locator('[data-carpeta="huerto"]').click();
  await crear();
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await huerto.waitFor({ state: "detached" });
  out.desdeDirecto = await huerto.count();
  // la lista se repinta al guardar la carpeta: se busca y se desplaza de una vez, sin esperar a que esté quieta
  await p.locator('.pp-tab[data-proyecto="coro"]').evaluate((e) => e.scrollIntoView({ block: "center" }));
  await foto("5-ajustes-hecho");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
