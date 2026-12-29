// Todas las salidas de la hoja del micrófono en cada estado, el micro con la app oculta y la voz que falla.
// Uso: node micro_salidas_navegador.js <playwright> <url> <carpeta> <estado|oculto|fallo> [voz|sinvoz]. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, estado, voz] = process.argv.slice(3);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const MOVIL = { width: 375, height: 667 };
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
  const out = { errores: [], filas: {} };
  const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", viewport: MOVIL, hasTouch: true, isMobile: true });
  await ctx.addInitScript(() => {
    window.__pistas = []; window.__pedidos = 0; window.__retraso = 0; window.__vis = "visible";
    Object.defineProperty(document, "visibilityState", { get: () => window.__vis });
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (o) => {
      window.__pedidos++;
      await new Promise((r) => setTimeout(r, window.__retraso));
      const f = await real(o); window.__pistas.push(...f.getTracks()); return f;
    };
  });
  const p = await ctx.newPage();
  p.setDefaultTimeout(20000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".cj-post");
  await dormir(600);

  let lento = { ruta: "", ms: 0 };
  await p.route(/\/api\/(voz\/config|sesiones)/, async (route) => {
    const r = route.request(), u = r.url();
    const toca = lento.ruta === "config" ? u.includes("voz/config") : lento.ruta === "envio" && r.method() === "POST" && u.includes("/api/sesiones");
    if (toca) await dormir(lento.ms);
    await route.continue().catch(() => null);
  });
  const limpia = async () => {
    lento = { ruta: "", ms: 0 };
    await p.setViewportSize(MOVIL);
    await p.goto(base + "#cartas");
    await p.reload();
    await p.waitForSelector(".bb-mic");
    await p.click('.bbar [data-view="cartas"]');
    await dormir(700);
  };
  const vivas = () => p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").length);
  const visibilidad = (v) => p.evaluate((x) => { window.__vis = x; document.dispatchEvent(new Event("visibilitychange")); }, v);
  const texto = () => p.evaluate(() => document.querySelector(".mic-hoja textarea").value);
  const linea = () => p.evaluate(() => (document.documentElement.classList.contains("mic-con-linea") ? document.querySelector(".mic-dice").textContent : ""));
  const grabando = () => p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]');
  const chip = (n) => p.locator(".mic-hoja .chip", { hasText: n }).click();

  if (estado === "oculto") {
    const probar = async (nombre, recordado, ruta, retraso) => {
      await limpia();
      await p.evaluate((v) => { const m = JSON.parse(localStorage.getItem("sb-micro") || "{}"); if (v === null) delete m.voz; else m.voz = v; localStorage.setItem("sb-micro", JSON.stringify(m)); }, recordado);
      lento = { ruta, ms: 2000 };
      await p.reload();
      await p.waitForSelector(".bb-mic");
      await p.evaluate((ms) => { window.__retraso = ms; }, retraso);
      await p.click(".bb-mic");
      await dormir(200);
      await visibilidad("hidden");
      await dormir(3500);
      out.filas[nombre] = { vivas: await vivas() };
      await visibilidad("visible");
    };
    await probar("recordaba-no", false, "config", 0);
    await probar("sin-saber", null, "config", 0);
    await probar("abriendo-el-micro", true, "", 1500);
  } else if (estado === "sin-pc") {
    let caido = false;
    await p.route(/\/api\/voz\/(parcial|transcribir)/, (route) => (caido ? route.abort() : route.continue()));
    const dictar = async (marca) => {
      await limpia();
      await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; }); /* sin socket: por HTTP, que es lo que se corta */
      await p.click(".bb-mic");
      await chip("Taller Ruiz");
      await grabando();
      await p.fill(".mic-hoja textarea", marca + " ");
      await p.locator(".mic-hoja textarea").blur();
      caido = true;
      await dormir(1200);
      await p.click(".bb-mic");
    };
    const aviso = () => p.evaluate(() => { const f = document.querySelector(".mic-fallo"); return f.hidden ? "" : f.textContent; });
    // Sin salir: avisa, y cuando el texto llega deja de decir que está por escribir.
    await dictar("se-queda");
    await p.waitForSelector(".mic-fallo:not([hidden])", { timeout: 40000 });
    out.filas.queda = { antes: await aviso() };
    caido = false;
    await p.waitForFunction(() => /ya está escrito/.test(document.querySelector(".mic-fallo").textContent), null, { timeout: 60000 });
    Object.assign(out.filas.queda, { despues: await aviso(), borrador: await texto() });
    // Saliendo con el PC sin contestar: sale una vez cuando vuelve.
    await dictar("se-va");
    await dormir(500);
    await p.click(".mic-hoja .mic-x");
    await dormir(12000);
    out.filas.va = { alSalir: await linea(), vivas: await vivas() };
    caido = false;
    await p.waitForFunction(() => /Claude|Enviado|Hecho/.test(document.querySelector(".mic-dice").textContent), null, { timeout: 60000 }).catch(() => null);
    await dormir(2000);
    Object.assign(out.filas.va, { linea: await linea(), borrador: await texto() });
  } else if (estado === "fallo") {
    await limpia();
    await p.click(".bb-mic");
    for (let i = 0; i < 2; i++) {
      if (i) await p.click(".mic-hoja .voz-btn");
      await grabando();
      await dormir(1200);
      await p.click(".mic-hoja .voz-btn");
      await p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]', { timeout: 40000 });
      await dormir(1500);
    }
    await p.waitForSelector(".mic-fallo:not([hidden])");
    out.hoja = await p.evaluate(() => {
      const libre = (n) => { const r = n.getBoundingClientRect(), x = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!x && (n === x || n.contains(x)); };
      const hoja = document.querySelector(".mic-hoja");
      return {
        tapados: [".mic-x", ".chip", "textarea", ".voz-btn", ".mic-fallo"].filter((s) => !libre(hoja.querySelector(s))),
        avisos: (document.body.innerText.match(/No se pudo transcribir/g) || []).length,
      };
    });
    await p.screenshot({ path: `${carpeta}/fallo-en-la-hoja.png` });
    await p.click(".mic-hoja .mic-x");
    await dormir(600);
    out.tira = await p.locator("#pend-envio .pend-txt").allTextContents();
    await p.screenshot({ path: `${carpeta}/fallo-al-cerrar.png` });
  } else {
    const salidas = {
      equis: () => p.click(".mic-hoja .mic-x"),
      escape: () => p.keyboard.press("Escape"),
      vista: () => p.click('.bbar [data-view="proyectos"]'),
      fondo: () => visibilidad("hidden"),
      giro: () => p.setViewportSize({ width: 844, height: 390 }),
    };
    for (const [nombre, salir] of Object.entries(estado === "reabrir" ? { equis: salidas.equis } : salidas)) {
      const marca = `${estado}-${nombre}`;
      await limpia();
      if (estado === "abriendo") {
        if (voz === "voz") await p.evaluate(() => { window.__retraso = 1500; });
        else { lento = { ruta: "config", ms: 1500 }; await p.reload(); await p.waitForSelector(".bb-mic"); }
      }
      await p.click(".bb-mic");
      await chip("Taller Ruiz");
      if (voz === "voz" && estado !== "abriendo") await grabando();
      const fila = {};
      if (voz !== "voz" && estado === "abriendo") fila.pista = await p.getAttribute(".mic-hoja textarea", "placeholder");
      await p.fill(".mic-hoja textarea", marca + " ");
      await p.locator(".mic-hoja textarea").blur(); /* con el teclado fuera se ve la barra */
      await dormir(1200 * (estado === "abriendo" ? 0.2 : 1));
      if (estado === "transcribiendo") await p.click(".mic-hoja .voz-btn");
      if (estado === "envia-dictando" || estado === "reabrir") await p.click(".bb-mic");
      if (estado === "enviando") {
        if (voz === "voz") {
          await p.click(".mic-hoja .voz-btn");
          await p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]');
        }
        lento = { ruta: "envio", ms: 2500 };
        await p.click(".bb-mic");
      }
      await dormir(300);
      await salir();
      await dormir(600);
      fila.vivas = await vivas();
      if (estado === "reabrir") {
        // Mientras el envío sigue por detrás se pide otra cosa a otro proyecto: no se mezclan.
        await p.click(".bb-mic");
        await chip("Guardería Sol");
        await grabando();
        await p.fill(".mic-hoja textarea", "lo-siguiente ");
        await p.locator(".mic-hoja textarea").blur();
        await dormir(600);
        await p.click(".mic-hoja .mic-x");
      }
      fila.alSalir = await linea();
      // Se puede cambiar de vista sin esperar a la transcripción.
      if (nombre !== "fondo") {
        await p.setViewportSize(MOVIL);
        await p.click('.bbar [data-view="cartas"]');
        await p.click('.bbar [data-view="proyectos"]');
        fila.navega = await p.waitForSelector(".pr", { state: "visible", timeout: 3000 }).then(() => true, () => false);
      }
      await dormir(estado === "abriendo" ? 1800 : 8000);
      fila.vivasDespues = await vivas();
      fila.borrador = await texto();
      fila.linea = await linea();
      if (nombre === "vista" && estado === "envia-dictando") await p.screenshot({ path: `${carpeta}/enviado-al-salir.png` });
      if (nombre === "equis" && estado === "grabando") await p.screenshot({ path: `${carpeta}/borrador-al-salir.png` });
      if (nombre === "fondo") {
        await visibilidad("visible");
        await p.click('.bbar [data-view="proyectos"]');
        fila.navega = await p.waitForSelector(".pr", { state: "visible", timeout: 3000 }).then(() => true, () => false);
      }
      out.filas[nombre] = fila;
    }
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
