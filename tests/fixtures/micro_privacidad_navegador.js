// El micrófono del móvil no deja una pista viva sin verse, no envía dos veces y se deja usar con teclado.
// Uso: node micro_privacidad_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas.js");
const [base] = [process.argv[3]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const out = { errores: [], casos: {}, pedidas: {}, siguen: {} };
  let p;
  /* Cada llamada, un móvil limpio (nada guardado de antes). */
  const entrar = async () => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, permissions: ["microphone"], serviceWorkers: "block" });
    await ctx.addInitScript(() => {
      window.__pistas = []; window.__retraso = 0;
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async (o) => {
        await new Promise((r) => setTimeout(r, window.__retraso));
        if (window.__sinMicro) throw new DOMException("no", "NotAllowedError"); // los envíos se prueban con texto escrito
        const f = await real(o);
        window.__pistas.push(...f.getTracks());
        return f;
      };
    });
    p = await ctx.newPage();
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector(".bb-mic");
    await p.waitForSelector(".cj-post");
  };
  await entrar();
  const vivas = () => p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").length);
  const inicio = async () => {
    await p.setViewportSize({ width: 390, height: 844 });
    if (await p.evaluate(() => document.documentElement.classList.contains("mic-abierto"))) await p.keyboard.press("Escape");
    await p.evaluate(() => { Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" }); window.SBT.setView("cartas"); });
    await p.waitForSelector(".bb-mic");
    await dormir(150);
  };
  const salidas = {
    cerrar: () => p.click(".mic-hoja .mic-x"),
    escape: () => p.keyboard.press("Escape"),
    vista: () => p.click('.bbar [data-view="directo"]'),
    mas: () => p.click('.bbar [data-act="mas"]'),
    giro: () => p.setViewportSize({ width: 1280, height: 800 }), /* pasa a la vista de ordenador; tumbar un móvil ya no lo hace (test_web_giro) */
    fondo: () => p.evaluate(() => { Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" }); document.dispatchEvent(new Event("visibilitychange")); }),
  };
  for (const [nombre, salir] of Object.entries(salidas)) {
    for (const retraso of [300, 800, 0]) { // 0: ya grabando
      await inicio();
      await p.evaluate((r) => { window.__retraso = r; }, retraso);
      const antes = await p.evaluate(() => window.__pistas.length);
      await p.click(".bb-mic");
      // Con borrador (lo del caso anterior) no graba solo: se pide dictar.
      await p.evaluate(() => { if (document.querySelector(".mic-hoja .voz-caja").dataset.voz === "reposo" && document.querySelector(".mic-hoja textarea").value) document.querySelector(".mic-hoja .mic-pausa").click(); });
      if (retraso) await dormir(60); else { await p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" }); }
      await salir();
      await dormir(retraso + 700);
      /* Ya grabando, cambiar de vista o dejar la app no corta: se anota lo que sigue vivo y a la vista, y se cierra. */
      if (!retraso && (nombre === "vista" || nombre === "fondo")) {
        out.siguen[nombre] = [await vivas(), await p.locator(".mic-hoja").isVisible()];
        await p.keyboard.press("Escape");
        await dormir(700);
      }
      out.casos[`${nombre}-${retraso}`] = await vivas();
      out.pedidas[`${nombre}-${retraso}`] = (await p.evaluate(() => window.__pistas.length)) - antes; // 0: el caso no probó nada
      if (await p.locator(".mas-hoja").count()) await p.click(".mas-x");
      await p.evaluate(() => { if (document.documentElement.classList.contains("mic-abierto")) document.querySelector(".mic-hoja .mic-x").click(); });
      await dormir(300);
      // Con una pista colgada (ya contada), se sigue en un móvil limpio: así la prueba falla por la cuenta y no esperando.
      if (out.casos[`${nombre}-${retraso}`]) { await p.context().close(); await entrar(); }
      // El siguiente caso abre con el dictado anterior ya escrito (o la pista colgada, que ya se ha contado).
      await p.waitForFunction(() => { const c = document.querySelector(".mic-hoja .voz-caja"); return !c || c.dataset.voz !== "transcribiendo"; });
    }
  }
  // El dictado del chat, con la misma función, no se corta por dejar la app.
  await inicio();
  await p.evaluate(async () => {
    window.__retraso = 0;
    const r = await window.SBN.api("/api/sesiones", { metodo: "POST", cuerpo: { texto: "hola", scope: "demo" } });
    window.BandejaExt.abrirSesion(r.session.id);
  });
  await p.click(".c-componer .voz-btn");
  await p.waitForSelector('.c-componer .voz-caja[data-voz="grabando"]');
  await salidas.fondo();
  await dormir(500);
  out.chatSigue = await vivas();
  await p.click(".c-componer .voz-x");
  await dormir(500);
  out.chatPara = await vivas();

  // Nombre, estado y foco.
  await inicio();
  const boton = () => p.$eval(".bb-mic", (x) => [x.getAttribute("aria-label"), x.getAttribute("aria-expanded")]);
  out.cerrado = await boton();
  await p.evaluate(() => { window.__retraso = 0; });
  await p.click(".bb-mic");
  out.abierto = await boton();
  out.focoDentro = await p.evaluate(() => !!document.activeElement.closest(".mic-hoja"));
  await p.keyboard.press("Escape");
  out.focoAlCerrar = await p.evaluate(() => document.activeElement.className);

  // Doble toque con un borrador a medias: no sale.
  await p.evaluate(() => { window.__sinMicro = true; localStorage.removeItem("sb-micro"); });
  await inicio();
  await p.click(".bb-mic");
  await p.fill(".mic-hoja textarea", "a medias");
  await p.locator(".mic-hoja textarea").blur();
  await p.keyboard.press("Escape"); // cerrar deja el borrador; la X lo tira
  const m = await p.locator(".bb-mic").boundingBox(); // los dos toques caen en el mismo sitio
  await p.touchscreen.tap(m.x + m.width / 2, m.y + m.height / 2);
  await p.touchscreen.tap(m.x + m.width / 2, m.y + m.height / 2);
  await dormir(1200);
  out.dobleBorrador = { queda: await p.inputValue(".mic-hoja textarea"), abierta: await p.locator(".mic-hoja").isVisible() };
  // Se pierde la respuesta del primer envío: sale una sola conversación.
  let cortes = 0;
  await p.route("**/api/sesiones", async (ruta) => {
    if (ruta.request().method() !== "POST" || cortes++) return ruta.continue();
    await ruta.fetch(); await ruta.abort();
  });
  await inicio();
  await p.click(".bb-mic");
  await p.fill(".mic-hoja textarea", "uno solo");
  await p.locator(".mic-hoja textarea").blur();
  await dormir(200);
  await p.click(".mic-hoja .mic-enviar");
  await dormir(9000);
  out.reintentos = cortes;
  await quitar(p, "**/api/sesiones");

  // Lo que se escribe mientras se envía no se borra; y si falla con la hoja cerrada, se ve.
  const lenta = async (ruta) => { if (ruta.request().method() !== "POST") return ruta.continue(); await dormir(900); await ruta.continue(); };
  await p.route("**/api/sesiones", lenta);
  await inicio();
  await p.click(".bb-mic");
  await p.fill(".mic-hoja textarea", "primero");
  await p.locator(".mic-hoja textarea").blur();
  await dormir(200);
  await p.click(".mic-hoja .mic-enviar");
  await dormir(150);
  await p.fill(".mic-hoja textarea", "primero y algo más");
  await p.locator(".mic-hoja textarea").blur();
  await dormir(2000);
  out.queda = await p.inputValue(".mic-hoja textarea");
  await quitar(p, "**/api/sesiones");
  await p.route("**/api/sesiones", async (ruta) => { if (ruta.request().method() !== "POST") return ruta.continue(); await dormir(900); await ruta.fulfill({ status: 400, json: { error: "inválido" } }); });
  await p.locator(".mic-hoja textarea").blur();
  await dormir(200);
  await p.click(".mic-hoja .mic-enviar");
  await dormir(150);
  await p.click(".mic-hoja .mic-x");
  await dormir(1600);
  out.aviso = (await p.locator(".mic-linea").isVisible()) ? await p.locator(".mic-dice").textContent() : "";

  // Al final (dejan borradores y conversaciones propias), en un móvil limpio.
  await p.context().close();
  await entrar();
  // Nunca dos a la vez: con el chat grabando, el de la barra corta el otro (que además queda tapado).
  await inicio();
  await p.evaluate(async () => { const r = await window.SBN.api("/api/sesiones", { metodo: "POST", cuerpo: { texto: "otra", scope: "demo" } }); window.BandejaExt.abrirConversacion(r.session.id); });
  await p.click(".c-componer .voz-btn");
  await p.waitForSelector('.c-componer .voz-caja[data-voz="grabando"]');
  // Dentro de la conversación solo está el micrófono de su cuadro; el de la barra vuelve al salir.
  out.micBarraEnConversacion = await p.locator(".bb-mic").isVisible();
  await inicio();
  await p.click(".bb-mic");
  await p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" });
  await dormir(300);
  out.dosALaVez = await vivas();
  await p.click(".mic-hoja .mic-x");
  await dormir(500);
  out.trasCerrar = await vivas();

  // Crear un proyecto hablando: tapa la hoja (y su micro se suelta); cerrarla mientras pide el micro no deja nada grabando.
  await inicio();
  await p.click(".bb-mic");
  await p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" });
  await p.evaluate(() => window.SBPN.abrir());
  await dormir(700);
  out.bajoProyectoNuevo = await vivas();
  await p.evaluate(() => { window.__retraso = 500; });
  await p.click(".pn .voz-btn");
  await dormir(60);
  await p.click(".pn-cerrar");
  await dormir(1200);
  out.proyectoNuevoCerrado = await vivas();
  await p.evaluate(() => { window.__retraso = 0; });

  // Un proyecto quitado no sale en los chips, tampoco si el borrador era para él.
  await inicio();
  await p.evaluate(() => { window.__sinMicro = true; localStorage.removeItem("sb-micro"); });
  await p.click(".bb-mic");
  await p.locator(".mic-hoja .chip", { hasText: "Taller Ruiz" }).click();
  await p.fill(".mic-hoja textarea", "para el taller");
  await p.locator(".mic-hoja textarea").blur();
  await p.click(".mic-hoja .mic-x");
  await p.route("**/api/scopes", async (ruta) => { const r = await ruta.fetch(); await ruta.fulfill({ response: r, json: (await r.json()).filter((s) => s.id !== "taller") }); });
  await p.evaluate(() => window.SBN.proyectosCambiados());
  await dormir(500);
  await p.click(".bb-mic");
  out.quitado = { chips: await p.locator(".mic-hoja .chip").allTextContents(), pide: await p.locator(".mic-a").textContent(), marcados: await p.locator('.mic-hoja .chip[aria-checked="true"]').count() };
  await p.click(".mic-hoja .mic-x");
  await quitar(p, "**/api/scopes");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
