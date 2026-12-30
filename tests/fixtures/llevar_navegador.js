// Llevar una conversación sin proyecto a un proyecto, en móvil y escritorio: menú de opciones,
// elegir proyecto, el resumen escrito sin enviar y el enlace en la original.
// Uso: node llevar_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const errores = [], envios = [];
  let antes = envios;
  const out = {};
  for (const [nombre, opciones] of [["movil", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }], ["pc", { viewport: { width: 1280, height: 860 } }]]) {
    antes = envios;
    const p = await (await b.newContext(opciones)).newPage();
    p.on("pageerror", (e) => errores.push(e.message));
    p.on("request", (r) => { if (r.method() === "POST" && /\/(mensajes|sesiones)$/.test(r.url())) antes.push(r.url()); });
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { timeout: 15000 });
    await p.locator('[data-view="chat"]:visible').first().click();
    await p.locator(".c-ses", { hasText: `Charla ${nombre}` }).click();
    await p.locator(".c-opciones > summary").click();
    await p.getByRole("button", { name: "Llevar a un proyecto…" }).click();
    await p.waitForSelector(".lv-dialogo[open]");
    await p.screenshot({ path: `${carpeta}/llevar-${nombre}-elegir.png` });
    await p.locator(".lv-chips .chip", { hasText: "Demo" }).click();
    await p.waitForSelector(".lv-estado.vivo");
    await p.screenshot({ path: `${carpeta}/llevar-${nombre}-resumiendo.png` });
    await p.waitForSelector(".lv-borrador", { timeout: 15000 });
    await p.waitForTimeout(500);
    out[nombre] = { cuadro: await p.locator(".c-componer textarea").inputValue(), nota: await p.locator(".lv-borrador").innerText() };
    await p.screenshot({ path: `${carpeta}/llevar-${nombre}-escrito.png` });
    // La original: enlace a la nueva; desde él se vuelve a ella con el borrador puesto.
    // En el móvil, «‹» vuelve a donde se estaba: la conversación original.
    if (nombre === "movil") await p.locator(".c-volver").click();
    else await p.locator(".c-ses-fila", { hasText: `Charla ${nombre}` }).filter({ hasText: "Sin proyecto" }).locator(".c-ses").click();
    await p.waitForSelector(".lv-nota .tlink");
    out[nombre].enlace = await p.locator(".lv-nota").innerText();
    await p.screenshot({ path: `${carpeta}/llevar-${nombre}-original.png` });
    await p.locator(".lv-nota .tlink").click();
    await p.waitForSelector(".lv-borrador");
    out[nombre].alVolver = await p.locator(".c-componer textarea").inputValue();

    // Lo editado se conserva al recargar.
    await p.locator(".c-componer textarea").press("Control+End");
    await p.locator(".c-componer textarea").pressSequentially("seguir con el logo");
    await p.reload();
    await p.waitForSelector(".lv-borrador", { timeout: 15000 });
    out[nombre].trasRecargar = await p.locator(".c-componer textarea").inputValue();

    antes = []; // hasta aquí, nada se había enviado
    // Enviar, salir y volver enseguida: el resumen no reaparece. En el móvil, además, sin conexión.
    const sinRed = nombre === "movil";
    // Sin conexión: el envío no sale (queda en «Pendiente de enviar»); leer sigue, para poder navegar.
    if (sinRed) await p.route("**/mensajes", (ruta) => (ruta.request().method() === "POST" ? ruta.abort() : ruta.continue()));
    await p.locator(".c-componer .c-enviar").click();
    const salirYVolver = async () => {
      // El aviso del corte y «Pendiente de enviar» tapan botones: se pulsa sin ratón.
      if (nombre === "movil") await p.locator(".c-volver").dispatchEvent("click");
      await p.locator(".c-ses-fila", { hasText: `Charla ${nombre}` }).filter({ hasText: "Sin proyecto" }).locator(".c-ses").dispatchEvent("click");
      await p.waitForSelector(".lv-nota .tlink");
      await p.locator(".lv-nota .tlink").dispatchEvent("click");
      await p.waitForSelector(".c-componer textarea");
      await p.waitForTimeout(300);
      return { cuadro: await p.locator(".c-componer textarea").inputValue(), nota: await p.locator(".lv-borrador").count() };
    };
    if (sinRed) {
      await p.waitForSelector("#pend-envio:not([hidden])", { timeout: 20000 });
    } else {
      await p.waitForFunction(() => document.querySelector(".c-componer textarea").value === "");
    }
    out[nombre].trasEnviar = await salirYVolver();
    out[nombre].textosGuardados = await p.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("sb.lv.texto.")));
    await p.screenshot({ path: `${carpeta}/llevar-${nombre}-enviado.png` });
    if (sinRed) {
      await p.reload();
      await p.waitForSelector(".c-componer textarea", { timeout: 15000 });
      await p.waitForTimeout(500);
      out[nombre].sinRedTrasRecargar = { cuadro: await p.locator(".c-componer textarea").inputValue(), nota: await p.locator(".lv-borrador").count() };
      await quitar(p, "**/mensajes");
      // Tras recargar, lo guardado se ofrece reenviar: con la red de vuelta llega una sola vez.
      await p.locator("#pend-envio button", { hasText: /Reenviar|Reintentar ya/ }).first().dispatchEvent("click");
      await p.waitForSelector("#pend-envio", { state: "hidden", timeout: 40000 });
    }
  }
  out.envios = envios;
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
