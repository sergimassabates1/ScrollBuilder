// «Tus webs»: retirar la privada, quitar la clave, «Cambiar la clave» y los textos en cada idioma.
// Uso: node publicar_remates_navegador.js <ruta de playwright> <url> <carpeta> <ancho> <es|en>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho, idioma] = process.argv.slice(3);
const T = idioma === "en"
  ? { detalle: "See details", retirar: "Take down", volver: "Go back to this one", quitar: "Remove", si: "Yes, remove", cambiar: "Change the key", cerrar: "Close" }
  : { detalle: "Ver detalle", retirar: "Retirarla", volver: "Volver a esta", quitar: "Quitar", si: "Sí, quitar", cambiar: "Cambiar la clave", cerrar: "Cerrar" };

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, locale: idioma === "en" ? "en-US" : "es-ES" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const out = { errores: [], fuera: [], pequenos: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  const pub = p.locator(".pub");
  const hoja = p.locator(".pub-hoja[open]");
  const estado = (e) => p.waitForSelector(`.pub[data-estado="${e}"]`);
  const boton = (donde, name) => donde.getByRole("button", { name, exact: true });
  const enlaceWeb = () => p.evaluate(() => fetch("/w/web/_estado").then((r) => r.status));
  const foto = async (n) => {
    await p.waitForTimeout(250);
    if (!(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth))) out.fuera.push(n);
    out.pequenos.push(...await p.evaluate((n) => [...document.querySelectorAll(".pub button,.pub a,.pub-hoja[open] button")].filter((x) => x.offsetHeight < 44).map((x) => `${n}: ${x.textContent}`), n));
    await p.screenshot({ path: `${carpeta}/remates-${idioma}-${ancho}-${n}.png` });
  };
  const detalle = async () => { await boton(pub, T.detalle).click(); await hoja.waitFor(); };

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("publicar"));

  // La privada: horas, «‹ Todas», retirarla y recuperarla
  await p.locator('[data-web="web"]').click();
  await estado("publicado");
  out.todas = (await p.locator(".pub-cab button").innerText()).trim();
  await detalle();
  out.horas = (await hoja.locator(".pub-caja").nth(1).locator(".pub-v").allInnerTexts()).map((t) => t.trim());
  await foto("1-detalle-privada");
  await boton(hoja, T.retirar).click();
  await estado("listo");
  out.retirada = await pub.getAttribute("data-estado");
  out.textoRetirada = await pub.innerText();
  out.enlaceCerrado = await enlaceWeb();
  await foto("2-retirada");
  await detalle();
  await boton(hoja, T.volver).first().click();
  await estado("publicado");
  out.vuelta = await enlaceWeb();

  // Cloudflare: «No ha salido» con una versión anterior
  await p.locator(".pub-cab button").click();
  await estado("webs");
  const real = await p.evaluate(() => fetch("/api/publicar/nube").then((r) => r.json()));
  const version = { id: "20270101T120000-abcdef", at: "20270101T120000", destino: real.receta.destino, antes: null, puedeVolver: false };
  const puesta = { ...real, aprobada: true, publicada: true, actual: version.id, versiones: [version] };
  await p.route("**/api/publicar/nube", (r) => r.fulfill({ json: { ...puesta, fallo: "Cloudflare" } }));
  await p.locator('[data-web="nube"]').click();
  await estado("nosalio");
  out.nosalio = [await boton(pub, T.cambiar).isVisible(), await boton(pub, T.detalle).isVisible()];
  await foto("3-no-ha-salido");
  await quitar(p, "**/api/publicar/nube");

  // Quitar la clave de una web ya publicada
  await p.route("**/api/publicar/nube", async (r) => {
    const ahora = await (await r.fetch()).json();
    return r.fulfill({ json: { ...puesta, clave: ahora.clave } });
  });
  await p.locator(".pub-cab button").click();
  await estado("webs");
  await p.locator('[data-web="nube"]').click();
  await estado("publicado");
  await detalle();
  out.claveAntes = (await hoja.innerText()).includes("9a2c");
  await foto("4-detalle-clave");
  await boton(hoja, T.quitar).click();
  out.confirma = await boton(hoja, T.si).isVisible();
  await foto("5-confirmar");
  await boton(hoja, T.si).click();
  await estado("clave");
  out.sinClave = await pub.getAttribute("data-estado");
  out.abrirSinClave = await boton(pub, T.detalle).isVisible();
  await foto("6-sin-clave");
  out.claveDespues = await p.evaluate(() => fetch("/api/publicar/nube").then((r) => r.json()).then((f) => f.clave));
  await quitar(p, "**/api/publicar/nube");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
