// Una publicación del Feed que nombra una tarea: se toca y se abre su ficha.
// node feed_tareas_navegador.js <playwright> <url> <carpeta de capturas>
const [, , PW, url, dir] = process.argv;
const { chromium } = require(PW);
(async () => {
  const nav = await chromium.launch();
  const ctx = await nav.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2, serviceWorkers: "block" });
  const p = await ctx.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(url);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const enlace = p.locator(".cj-post .sb-ref[data-open]");
  await enlace.first().waitFor();
  const enlaces = await enlace.allTextContents();
  await p.screenshot({ path: `${dir}/feed-tarea.png` });
  await enlace.last().click();
  const ficha = p.getByText("Cambiar el logo de la portada").last();
  await ficha.waitFor();
  await p.waitForTimeout(600);
  await p.screenshot({ path: `${dir}/feed-tarea-abierta.png` });
  console.log(JSON.stringify({ errores, enlaces }));
  await nav.close();
})();
