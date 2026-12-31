// Adjuntar y ver imágenes en el cuadro de la conversación, en un navegador real. Uso: node
// adjuntos_visor_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
// PC y un móvil Android (por su user agent): el «+», la miniatura y el visor a pantalla completa con
// zoom (rueda en PC, doble toque en el móvil). `captura-de-prueba.png` la deja el test en la carpeta.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const UA_ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36";

(async () => {
  const foto = `${carpeta}/captura-de-prueba.png`;
  const b = await chromium.launch();
  const out = {};
  for (const [nombre, opciones] of [
    ["pc", { viewport: { width: 1280, height: 900 } }],
    ["movil", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2, userAgent: UA_ANDROID }],
  ]) {
    const ctx = await b.newContext(opciones);
    const p = await ctx.newPage();
    const errores = [];
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click('#form-login button[type=submit]');
    await p.locator("#form-login").waitFor({ state: "hidden" });
    const form = p.locator(".c-form");
    // La vista la recuerda la sesión del navegador: se deja en el chat y «Nueva» abre el cuadro.
    await p.evaluate(() => sessionStorage.setItem("sb-vista", "chat"));
    await p.reload();
    await p.waitForSelector("html[data-sb-listo]", { timeout: 15000 });
    if (!(await form.isVisible())) await p.getByRole("button", { name: "Nueva", exact: true }).first().click();
    await form.waitFor({ timeout: 10000 });
    const r = (out[nombre] = {});

    // El «+»: en Android, menú con «Galería» y «Archivo»; en PC, el selector directo.
    if (nombre === "movil") {
      await form.locator("button.c-mas").click();
      r.menu = await form.locator(".c-mas-menu button").allTextContents();
      await p.screenshot({ path: `${carpeta}/adjuntar-menu-${nombre}.png` });
      const [galeria] = await Promise.all([p.waitForEvent("filechooser"), form.getByRole("button", { name: "Galería" }).click()]);
      r.accept = await galeria.element().getAttribute("accept");
      r.menuCerrado = await form.locator(".c-mas-menu").isHidden();
      await galeria.setFiles(foto);
    } else {
      r.menu = await form.locator(".c-mas-menu").count();
      const [selector] = await Promise.all([p.waitForEvent("filechooser"), form.locator("button.c-mas").click()]);
      r.accept = await selector.element().getAttribute("accept");
      await selector.setFiles(foto);
    }

    await form.locator(".c-adj-item:not(.subiendo) img").waitFor({ timeout: 10000 });
    await p.screenshot({ path: `${carpeta}/adjuntar-chip-${nombre}.png` });
    const verEnGrande = async (donde) => {
      await donde.click();
      const img = p.locator(".vis-full .vis-diapo[data-p='0'] img");
      await img.waitFor({ timeout: 5000 });
      await dormir(400);
      const caja = await img.boundingBox();
      const [cx, cy] = [caja.x + caja.width / 2, caja.y + caja.height / 2];
      const antes = caja.width;
      if (nombre === "pc") { await p.mouse.move(cx, cy); await p.mouse.wheel(0, -400); }
      else { await p.touchscreen.tap(cx, cy); await dormir(80); await p.touchscreen.tap(cx, cy); }
      await dormir(500);
      const zoom = (await img.boundingBox()).width > antes * 1.2;
      await p.screenshot({ path: `${carpeta}/adjuntar-visor-${nombre}.png` });
      await p.keyboard.press("Escape");
      await p.locator(".vis-full").waitFor({ state: "detached" });
      return { zoom, sigue: await form.isVisible() };
    };
    r.chip = await verEnGrande(form.locator(".c-adj-ver img"));

    // Ya enviado, la miniatura del hilo abre el mismo visor (y no otra pestaña).
    await form.locator("textarea").fill("Mira la captura");
    await form.locator("button.c-enviar").click();
    const enviada = p.locator(".t-adj-img img").first();
    await enviada.waitFor({ timeout: 10000 });
    r.hilo = await verEnGrande(enviada);
    r.pestanas = ctx.pages().length;
    // En PC, un PDF soltado encima de la conversación (no del cuadro) queda adjunto y se envía.
    if (nombre === "pc") {
      const soltado = await p.evaluateHandle(() => {
        const dt = new DataTransfer();
        dt.items.add(new File(["%PDF-1.4 de prueba"], "informe-de-prueba.pdf", { type: "application/pdf" }));
        return dt;
      });
      const hilo = p.locator(".c-turnos");
      await hilo.dispatchEvent("dragover", { dataTransfer: soltado });
      r.marcado = await p.locator(".c-hilo.soltar").count();
      await hilo.dispatchEvent("drop", { dataTransfer: soltado });
      r.desmarcado = await p.locator(".c-hilo.soltar").count();
      const chip = form.locator(".c-adj-item:not(.subiendo)");
      await chip.waitFor({ timeout: 10000 });
      r.pdf = [await chip.locator(".c-adj-ico.pdf").textContent(), await chip.locator(".c-adj-n").textContent()];
      await p.screenshot({ path: `${carpeta}/adjuntar-pdf-chip.png` });
      await form.locator("textarea").fill("Mira el informe");
      await form.locator("button.c-enviar").click();
      const enviado = p.locator(".t-adj .c-adj-item");
      await enviado.waitFor({ timeout: 10000 });
      r.pdfEnviado = await enviado.locator(".c-adj-ico.pdf").textContent();
      await p.screenshot({ path: `${carpeta}/adjuntar-pdf-enviado.png` });
    }
    r.errores = errores;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
