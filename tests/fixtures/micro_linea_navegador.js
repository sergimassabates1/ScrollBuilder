// La línea de estado del micrófono no tapa el Feed ni el chat, aunque cambie mientras no se ve.
// Uso: node micro_linea_navegador.js <playwright> <url> <carpeta> <ancho>x<alto>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas.js");
const [base, carpeta, tam] = process.argv.slice(3);
const [width, height] = tam.split("x").map(Number);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width, height }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
  await ctx.addInitScript(() => { navigator.mediaDevices.getUserMedia = async () => { throw new DOMException("no", "NotAllowedError"); }; });
  const p = await ctx.newPage();
  p.setDefaultTimeout(45000);
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  // Claude «sigue en ello» hasta que la prueba lo suelta.
  let acabado = false;
  await p.route("**/api/sesiones/*/mensajes?limite=1", async (ruta) => {
    const r = await ruta.fetch(), json = await r.json();
    if (!acabado) for (const m of json.mensajes || []) Object.assign(m, { status: "running", steps: [] });
    await ruta.fulfill({ response: r, json });
  });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".cj-post");
  const escribir = async (texto) => {
    await p.click(".bb-mic");
    await p.fill(".mic-hoja textarea", texto);
    await p.locator(".mic-hoja textarea").blur();
    await dormir(700);
    await p.click(".mic-hoja .mic-enviar");
  };
  const dice = (re) => p.waitForFunction((r) => new RegExp(r).test(document.querySelector(".mic-dice").textContent), re);
  // Lo que pisa la línea: cada botón o cuadro que se le mete debajo, y el contenido si llega hasta ella.
  const pisa = () => p.evaluate(() => {
    const l = document.querySelector(".mic-linea").getBoundingClientRect();
    if (!l.height) return ["la línea no se ve"];
    const bajo = [...document.querySelectorAll("#content, .c-componer button, .c-componer textarea")].filter((x) => {
      const r = x.getBoundingClientRect();
      return r.height > 0 && r.bottom > l.top + 0.5 && r.top < l.bottom - 0.5;
    });
    return bajo.map((x) => x.id || x.getAttribute("aria-label") || x.className);
  });

  await escribir("Prepara el recibo");
  await dice("en ello");
  await p.click(".bb-mic"); // la hoja, abierta antes de que acabe
  acabado = true;
  await dice("Hecho");
  await p.click(".mic-hoja .mic-x");
  await p.click('.bbar [data-view="directo"]'); // en el Feed lo dice la lista «Lo que has pedido»
  await dormir(500);
  out.feed = await pisa();
  await p.screenshot({ path: `${carpeta}/linea-feed-${tam}.png` });
  await p.locator(".mic-linea .btn").click();
  await p.waitForSelector(".c-componer textarea");
  await dormir(800);
  out.chat = await pisa();
  await p.screenshot({ path: `${carpeta}/linea-chat-${tam}.png` });
  // Con el teclado abierto la línea no está; al cerrarlo, vuelve sin pisar nada.
  await p.focus(".c-componer textarea");
  await p.setViewportSize({ width, height: height - 300 });
  await dormir(600);
  await p.locator(".c-componer textarea").blur();
  await p.setViewportSize({ width, height });
  await dormir(800);
  out.tras_teclado = await pisa();

  // Sin conexión queda guardado; cuando sale, la línea deja de decirlo.
  await p.evaluate(() => window.SBT.setView("cartas"));
  const cortar = (ruta) => (ruta.request().method() === "POST" ? ruta.abort() : ruta.continue());
  await p.route("**/api/sesiones", cortar);
  await escribir("Y avisa a las familias");
  await dice("Guardado");
  out.guardado = await p.locator(".mic-dice").textContent();
  await quitar(p, "**/api/sesiones", cortar);
  await dice("Enviado|Hecho|en ello");
  out.despues = await p.locator(".mic-dice").textContent();
  await p.evaluate(() => window.SBT.setView("directo"));
  await dormir(500);
  out.conversacion = await p.locator(".mic-linea .btn").isVisible();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
