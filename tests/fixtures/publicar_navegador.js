// Vista «Publicar»: del Feed a la web en la calle, volver atrás, lo que para y cada estado.
// Uso: node publicar_navegador.js <ruta de playwright> <url> <carpeta> <ancho> <carpeta de la web> <dirección de la web>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const fs = require("fs");
const path = require("path");
const { quitar } = require("./rutas");
const [base, carpeta, ancho, web, calle] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, locale: "es-ES" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const out = { errores: [], fuera: [], pequenos: [], calle: [], estados: {} };
  p.on("pageerror", (e) => out.errores.push(e.message));
  const estado = (e) => p.waitForSelector(`.pub[data-estado="${e}"]`);
  const texto = () => p.locator(".pub").innerText();
  const boton = (t) => p.locator(".pub").getByRole("button", { name: t });
  const servida = async () => out.calle.push(await (await fetch(`${calle}/index.html`, { cache: "no-store" })).text());
  const foto = async (n) => {
    await p.waitForTimeout(250);
    if (!(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth))) out.fuera.push(n);
    out.pequenos.push(...await p.evaluate((n) => [...document.querySelectorAll(".pub button,.pub a,.pub input,.pub-hoja[open] button")].filter((x) => x.offsetHeight < 44).map((x) => `${n}: ${x.textContent}`), n));
    await p.screenshot({ path: `${carpeta}/publicar-${ancho}-${n}.png` });
  };

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => BandejaExt.irA("cartas"));

  // Del Feed a la calle
  const revisar = p.locator('[data-resp="revisar"]').first();
  await revisar.waitFor();
  out.carta = await p.locator("body").innerText();
  await foto("1-feed");
  await revisar.click();
  await estado("revisar");
  out.revisar = await texto();
  await foto("2-revisar");
  await boton("Aprobar y publicar").click();
  await estado("publicado");
  await servida();
  await foto("3-publicado");
  fs.writeFileSync(path.join(web, "index.html"), "<h1>dos</h1>");
  await boton("Publicar los cambios").click();
  await p.waitForFunction(() => /Volver a la/.test(document.querySelector(".pub").innerText));
  await estado("publicado");
  await servida();
  await boton(/^Volver a la/).click();
  await estado("vuelta");
  await servida();
  await foto("4-vuelta");
  await boton("Volver a la última").click();
  await estado("publicado");
  await servida();

  // Lo que para
  fs.writeFileSync(path.join(web, ".env"), "A=1");
  await boton("Publicar los cambios").click();
  await estado("bloqueo");
  out.bloqueo = await texto();
  await foto("5-bloqueo");
  fs.unlinkSync(path.join(web, ".env"));
  fs.writeFileSync(path.join(web, "menu.pdf"), "x");
  await p.evaluate(() => BandejaExt.irA("chat"));
  await p.evaluate(() => BandejaExt.irA("publicar"));
  await estado("cambio");
  out.cambio = await texto();
  await foto("6-cambio");
  fs.unlinkSync(path.join(web, "menu.pdf"));
  await p.evaluate(() => BandejaExt.irA("chat"));
  await p.evaluate(() => BandejaExt.irA("publicar"));
  await p.waitForFunction(() => ["publicado", "nosalio"].includes(document.querySelector(".pub").dataset.estado));

  // El detalle
  await boton("Ver detalle").click();
  await p.waitForSelector(".pub-hoja[open]");
  out.volverA = await p.locator(".pub-hoja").getByRole("button", { name: "Volver a esta" }).count();
  await foto("7-detalle");
  await p.keyboard.press("Escape");
  await p.waitForSelector(".pub-hoja[open]", { state: "hidden" });
  out.foco = await p.evaluate(() => document.activeElement.textContent === "Ver detalle");
  await boton("Ver detalle").click();
  await p.locator(".pub-hoja").getByRole("button", { name: "Retirar" }).click();
  await estado("revisar");
  out.trasRetirar = await p.locator(".pub").getAttribute("data-estado");
  await boton("Aprobar y publicar").click();
  await estado("publicado");
  await p.evaluate(() => BandejaExt.irA("cartas"));
  await p.waitForFunction(() => !document.querySelector('[data-resp="revisar"]'));
  out.sinCarta = await p.locator('[data-resp="revisar"]').count();
  await p.evaluate(() => BandejaExt.irA("publicar"));

  // Las demás webs
  const webs = () => p.locator("[data-web]").evaluateAll((x) => x.map((e) => e.dataset.web));
  await boton("‹ Tus webs").click();
  await p.waitForSelector("[data-web]");
  out.lista = await webs();
  await boton("Publicar otra web").click();
  out.otras = await webs();
  await foto("8-webs");

  // Cada estado, con lo que diría el servidor
  const real = await p.evaluate(() => fetch("/api/publicar/taller").then((r) => r.json()));
  const cf = { ...real.receta, destino: { tipo: "cloudflare", proyecto: "taller", cuenta: "a".repeat(32), url: "https://tallernube.example" } };
  const dato = (i) => ({ id: `d${i}`, que: "correo", fichero: "contacto.html", muestra: "ho…e.es" });
  const nueva = { versiones: [], actual: null, publicada: false, anterior: null };
  const casos = {
    clave: { ...nueva, receta: cf, clave: null, aprobada: false },
    revisar: { ...nueva, aprobada: false, vista: { ...real.vista, hallazgos: [1, 2, 3, 4, 5].map(dato) } },
    nada: { ...nueva, vista: { ...real.vista, ficheros: 0 } },
    listo: nueva,
    fallo: { ...nueva, receta: cf, clave: "cf…9a2c", fallo: "No se pudo publicar: Cloudflare no ha aceptado la clave." },
    publicando: { fase: "subiendo", vista: null },
    dudoso: { publicada: false, fallo: `Se ha enviado, pero ${calle} aún no enseña la versión nueva. Puedes volver a la anterior.` },
    nosalio: { fallo: "No se pudo publicar: tardó demasiado" },
  };
  let mandada = null;
  for (const [nombre, cambio] of Object.entries(casos)) {
    await p.route("**/api/publicar/taller", (r) => r.fulfill({ json: { ...real, ...cambio } }));
    await p.locator('[data-web="taller"]').click();
    await p.waitForSelector('.pub:not([data-estado="cargando"]):not([data-estado="webs"])');
    out.estados[nombre] = await p.locator(".pub").getAttribute("data-estado");
    await foto(`9-${nombre}`);
    if (nombre === "revisar") {
      await boton("Ver los 5 datos").click();
      out.estados.datos = await p.locator(".pub").getAttribute("data-estado");
      await foto("9-datos");
    }
    if (nombre === "clave") {
      await p.route("**/api/publicar/taller/clave", (r) => { mandada = r.request().postDataJSON(); return r.fulfill({ json: { ...real, ...cambio } }); });
      await p.locator(".pub-campo").fill("cf-de-ejemplo");
      await p.locator(".pub-campo").press("Enter");
      await p.waitForFunction(() => document.querySelector(".pub-campo").value === "");
      out.clave = mandada;
    }
    await quitar(p, "**/api/publicar/taller");
    await boton("‹ Tus webs").click();
    await p.waitForSelector('.pub[data-estado="webs"] [data-web]');
  }
  await p.route("**/api/publicar/taller", (r) => r.abort());
  await p.locator('[data-web="taller"]').click();
  await estado("sinred");
  out.estados.sinred = "sinred";
  await foto("9-sinred");
  await quitar(p, "**/api/publicar/taller");
  await boton("Reintentar").click();
  await estado("publicado");

  // Sin preparar: el encargo queda escrito en un chat, sin enviar
  await boton("‹ Tus webs").click();
  await p.waitForSelector('.pub[data-estado="webs"] [data-web="blog"]');
  await p.locator('[data-web="blog"]').click();
  await estado("sin");
  await foto("9-sin");
  await boton("Que la prepare Claude").click();
  await p.waitForFunction(() => [...document.querySelectorAll("textarea")].some((t) => /publicar_web/.test(t.value)));
  out.encargo = await p.evaluate(() => [...document.querySelectorAll("textarea")].find((t) => /publicar_web/.test(t.value)).value);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
