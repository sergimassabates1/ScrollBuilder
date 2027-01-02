// Todas las salidas de la hoja del micrófono en cada estado, el micro con la app oculta y la voz que falla.
// Uso: node micro_salidas_navegador.js <playwright> <url> <carpeta> <estado|pronto|oculto|fallo|sin-pc|rechazo|quitado> [voz|sinvoz] [<ancho>x<alto>]. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, estado, voz, tam] = process.argv.slice(3);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const [width, height] = (tam || "375x667").split("x").map(Number);
const MOVIL = { width, height };
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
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
  const grabando = () => p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" });
  /* Tocar la onda para de grabar y deja el texto; el foco se suelta para que vuelva la barra. */
  const onda = async () => { await p.click(".mic-hoja .mic-onda"); await p.locator(".mic-hoja textarea").blur(); };
  const escape = () => p.keyboard.press("Escape");
  /* Grabando no hay cuadro a la vista (se ve la onda): el texto se pone como lo pondría el dictado. */
  const escribe = (v) => p.evaluate((x) => { const t = document.querySelector(".mic-hoja textarea"); t.value = x; t.dispatchEvent(new Event("input", { bubbles: true })); }, v);
  const chip = (n) => p.locator(".mic-hoja .chip", { hasText: n }).click();

  if (estado === "pronto") {
    // La hoja se abre antes de que lleguen los proyectos: aparecen solos al llegar. El cuadro quieto y vacío toma el
    // de la pantalla; el que ya tiene un dictado o texto se queda sin proyecto hasta que se toca un chip.
    // Sin la copia guardada en el móvil (la de la primera entrada): así los proyectos solo pueden venir del PC.
    await p.addInitScript(() => {
      Object.defineProperty(window, "indexedDB", { value: undefined });
      if (localStorage.getItem("prueba-sin-micro")) navigator.mediaDevices.getUserMedia = async () => { throw new DOMException("no", "NotAllowedError"); };
    });
    const elegido = () => p.locator('.mic-hoja .chip[aria-checked="true"]').allTextContents();
    for (const ruta of ["scopes", "datos"]) for (const modo of ["quieto", "escrito", "dictando"]) {
      await limpia();
      await p.evaluate((si) => { if (si) localStorage.setItem("prueba-sin-micro", "1"); else localStorage.removeItem("prueba-sin-micro"); }, modo !== "dictando");
      let soltar;
      const puerta = new Promise((r) => { soltar = r; });
      const re = new RegExp(`/api/${ruta}(\\?|$)`);
      await p.route(re, async (route) => { await puerta; await route.continue().catch(() => null); });
      await p.reload();
      const abierta = await p.click(".bb-mic", { timeout: 5000 }).then(() => true, () => false);
      if (abierta && modo === "dictando") await grabando();
      if (abierta && modo === "escrito") await escribe("antes-de-llegar");
      await dormir(500);
      const chips = () => p.locator(".mic-hoja .chip").allTextContents();
      const antes = abierta ? await chips() : null;
      soltar();
      await p.waitForSelector(".bb-mic", { state: "attached" });
      if (!abierta) await p.click(".bb-mic");
      await p.locator(".mic-hoja .chip", { hasText: "Taller Ruiz" }).waitFor({ timeout: 8000 }).catch(() => null);
      const fila = { antes, despues: await chips(), elegido: await elegido(), texto: await texto() };
      await chip("Taller Ruiz");
      out.filas[`${ruta}-${modo}`] = { ...fila, tocado: await elegido() };
      await quitar(p, re);
      await escape();
    }
  } else if (estado === "oculto") {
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
    // Se sale y se vuelve antes de que el PC conteste: no se pone a grabar sola.
    await limpia();
    await p.evaluate(() => localStorage.setItem("sb-micro", JSON.stringify({ voz: false })));
    lento = { ruta: "config", ms: 2000 };
    await p.reload();
    await p.waitForSelector(".bb-mic");
    await p.click(".bb-mic");
    await dormir(200);
    await visibilidad("hidden");
    await dormir(200);
    await visibilidad("visible");
    await dormir(3500);
    out.filas.vuelve = { vivas: await vivas(), pedidos: await p.evaluate(() => window.__pedidos) };
  } else if (estado === "rechazo" || estado === "quitado") {
    // El PC rechaza un envío: su texto nunca se mezcla con otro borrador ni con otro mensaje.
    /* «quitado» no finge nada: rechaza el servidor de verdad. */
    if (estado === "rechazo") await p.route(/\/api\/sesiones/, async (route) => {
      const r = route.request();
      if (r.method() !== "POST" || !(r.postData() || "").includes("rechaza")) return route.fallback();
      await dormir(2500);
      await route.fulfill({ status: 400, contentType: "application/json", body: '{"error":"no"}' });
    });
    const filas = () => p.evaluate(() => [...document.querySelectorAll(".mic-ap")].filter((n) => n.getClientRects().length).map((n) => n.textContent));
    const caja = () => p.locator(".mic-hoja textarea");
    const escribir = (x) => escribe(x);
    const parar = async () => {
      await grabando();
      await onda();
      await p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]', { state: "attached" });
    };
    const abrirParado = async (proyecto) => { await p.click(".bb-mic"); await chip(proyecto); await parar(); };
    const cerrarHoja = escape; // cierra sin tirar el borrador; la X lo tira
    const enviar = async (x) => { await escribir(x); await dormir(700); await p.click(".mic-hoja .mic-enviar"); await dormir(200); };
    const desdeCero = async () => {
      await limpia();
      await p.evaluate(async () => { for (const it of window.SBN.apartados.lista()) await window.SBN.apartados.quitar(it.id); });
    };
    if (estado === "quitado") {
      await desdeCero();
      await p.click(".bb-mic");
      await chip("Taller Ruiz");
      await grabando();
      await escribir("rechazado-D1 ");
      await dormir(1200);
      await p.click(".mic-hoja .mic-enviar");
      await dormir(200);
      await cerrarHoja();
      await p.evaluate(async () => { await window.SBN.api("/api/proyectos/taller", { metodo: "DELETE" }); await window.SBN.proyectosCambiados(); });
      await p.click(".bb-mic");
      await chip("Guardería Sol");
      await grabando();
      await escribir("bueno-D2 ");
      await dormir(1200);
      await p.click(".mic-hoja .mic-enviar");
      await p.waitForSelector(".mic-hoja .mic-ap", { timeout: 40000 }).catch(() => null);
      await p.screenshot({ path: `${carpeta}/rechazado-aparte-${width}.png` });
      await dormir(9000);
      await p.click(".bb-mic");
      await parar().catch(() => null);
      await escribir("");
      out.filas.aparte = await filas();
      await p.click(".mic-hoja .mic-ap .btn");
      await dormir(600);
      out.filas.recuperado = await caja().inputValue();
      await chip("Guardería Sol");
      await dormir(700);
      await p.click(".mic-hoja .mic-enviar");
      await dormir(3000);
    } else {
      // Cuadro vacío y quieto: vuelve a él, con su proyecto.
      await desdeCero();
      await abrirParado("Taller Ruiz");
      await enviar("rechaza-vacio");
      await cerrarHoja();
      await dormir(3500);
      out.filas.vacio = { linea: await linea(), borrador: await texto(), filas: (await filas()).length };
      // Con otro texto: se queda aparte y «Recuperar» espera a que el cuadro esté libre.
      await desdeCero();
      await abrirParado("Taller Ruiz");
      await enviar("rechaza-contexto");
      await cerrarHoja();
      await abrirParado("Guardería Sol");
      await escribir("otro borrador");
      await dormir(3500);
      const conTexto = { borrador: await texto(), filas: await filas() };
      await p.click(".mic-hoja .mic-ap .btn");
      await dormir(400);
      conTexto.esperando = { borrador: await texto(), parado: await p.locator(".mic-hoja .mic-ap .btn").isDisabled() };
      await escribir("");
      await dormir(400);
      conTexto.despues = { borrador: await texto(), filas: (await filas()).length };
      await cerrarHoja();
      conTexto.linea = await linea();
      out.filas.texto = conTexto;
      // Dictando.
      await desdeCero();
      await abrirParado("Taller Ruiz");
      await enviar("rechaza-dictando");
      await cerrarHoja();
      await p.click(".bb-mic");
      await grabando();
      await dormir(3500);
      out.filas.dictando = { borrador: await texto(), filas: await filas() };
      await cerrarHoja();
      // Enviando otra cosa: le llega sola.
      await desdeCero();
      await abrirParado("Taller Ruiz");
      await enviar("rechaza-enviando");
      await cerrarHoja();
      await abrirParado("Guardería Sol");
      await enviar("segundo");
      await dormir(4500);
      await p.click(".bb-mic").catch(() => null);
      out.filas.enviando = { filas: await filas(), borrador: await texto() };
      // Dos seguidos: dos filas; se descarta una y la otra sigue tras recargar.
      await desdeCero();
      await abrirParado("Taller Ruiz");
      await enviar("rechaza-uno");
      await cerrarHoja();
      await abrirParado("Taller Ruiz");
      await enviar("rechaza-dos");
      await cerrarHoja();
      await abrirParado("Guardería Sol");
      await escribir("ocupado");
      await dormir(6500);
      const dos = { filas: await filas(), borrador: await texto() };
      await p.screenshot({ path: `${carpeta}/dos-rechazados-${width}.png` });
      await p.locator(".mic-hoja .mic-ap .mic-x").first().click();
      await dormir(400);
      dos.trasDescartar = (await filas()).length;
      await p.reload();
      await p.waitForSelector(".bb-mic");
      await dormir(1500);
      dos.trasRecargar = await filas();
      await p.screenshot({ path: `${carpeta}/rechazado-tras-recargar-${width}.png` });
      out.filas.dos = dos;
    }
  } else if (estado === "sin-pc") {
    let caido = false;
    await p.route(/\/api\/voz\/(parcial|transcribir)/, (route) => (caido ? route.abort() : route.continue()));
    const dictar = async (marca) => {
      await limpia();
      await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; }); /* sin socket: por HTTP, que es lo que se corta */
      await p.click(".bb-mic");
      await chip("Taller Ruiz");
      await grabando();
      await escribe(marca + " ");
      await p.locator(".mic-hoja textarea").blur();
      caido = true;
      await dormir(1200);
      await p.click(".mic-hoja .mic-enviar");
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
    await escape();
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
      if (i) await p.click(".mic-hoja .mic-pausa");
      await grabando();
      await dormir(1200);
      await onda();
      await p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]', { state: "attached", timeout: 40000 });
      await dormir(1500);
    }
    await p.waitForSelector(".mic-fallo:not([hidden])");
    out.hoja = await p.evaluate(() => {
      const libre = (n) => { const r = n.getBoundingClientRect(), x = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!x && (n === x || n.contains(x)); };
      const hoja = document.querySelector(".mic-hoja");
      return {
        tapados: [".mic-x", ".chip", "textarea", ".mic-pausa", ".mic-fallo"].filter((s) => !libre(hoja.querySelector(s))),
        avisos: (document.body.innerText.match(/No se pudo transcribir/g) || []).length,
      };
    });
    await p.screenshot({ path: `${carpeta}/fallo-en-la-hoja.png` });
    await escape();
    await dormir(600);
    out.tira = await p.locator("#pend-envio .pend-txt").allTextContents();
    await p.screenshot({ path: `${carpeta}/fallo-al-cerrar.png` });
  } else {
    const salidas = {
      mas: () => p.click('.bbar [data-act="mas"]'),
      escape: () => p.keyboard.press("Escape"),
      vista: () => p.click('.bbar [data-view="directo"]'),
      fondo: () => visibilidad("hidden"),
      giro: () => p.setViewportSize({ width: 1280, height: 800 }), /* pasa a la vista de ordenador; tumbar un móvil ya no lo hace (test_web_giro) */
    };
    for (const [nombre, salir] of Object.entries(estado === "reabrir" ? { escape } : salidas)) {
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
      await escribe(marca + " ");
      await p.locator(".mic-hoja textarea").blur(); /* con el teclado fuera se ve la barra */
      await dormir(1200 * (estado === "abriendo" ? 0.2 : 1));
      if (estado === "transcribiendo") await onda();
      if (estado === "envia-dictando" || estado === "reabrir") await p.click(".mic-hoja .mic-enviar");
      if (estado === "enviando") {
        if (voz === "voz") {
          await onda();
          await p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]', { state: "attached" });
        }
        lento = { ruta: "envio", ms: 2500 };
        await p.click(".mic-hoja .mic-enviar");
      }
      await dormir(300);
      await salir();
      await dormir(600);
      if (await p.locator(".mas-hoja").count()) await p.click(".mas-x");
      fila.vivas = await vivas();
      /* Grabando, cambiar de vista o de pestaña deja el micro grabando: se anota y se cierra. */
      if (estado === "grabando" && (nombre === "vista" || nombre === "fondo")) {
        if (nombre === "fondo") await visibilidad("visible");
        fila.sigue = fila.vivas;
        if (nombre === "vista") fila.cambia = await p.locator('.bbar [data-view="directo"].on').count();
        await escape();
        await dormir(600);
        fila.vivas = await vivas();
      }
      if (estado === "reabrir") {
        // Mientras el envío sigue por detrás se pide otra cosa a otro proyecto: no se mezclan.
        await p.click(".bb-mic");
        await chip("Guardería Sol");
        await grabando();
        await escribe("lo-siguiente ");
        await p.locator(".mic-hoja textarea").blur();
        await dormir(600);
        await escape();
      }
      fila.alSalir = await linea();
      // Se puede cambiar de vista sin esperar a la transcripción.
      if (nombre !== "fondo") {
        await p.setViewportSize(MOVIL);
        await p.click('.bbar [data-view="cartas"]');
        await p.click('.bbar [data-view="directo"]');
        fila.navega = await p.waitForSelector('.bbar [data-view="directo"].on', { timeout: 3000 }).then(() => true, () => false);
      }
      await dormir(estado === "abriendo" ? 1800 : 8000);
      /* Lo siguiente vuelve entero a la hoja cuando su dictado tiene texto. */
      if (estado === "reabrir") await p.waitForFunction(() => document.querySelector(".mic-hoja textarea").value, null, { timeout: 60000 }).catch(() => null);
      fila.vivasDespues = await vivas();
      fila.borrador = await texto();
      fila.linea = await linea();
      if (nombre === "vista" && estado === "envia-dictando") await p.screenshot({ path: `${carpeta}/enviado-al-salir.png` });
      if (nombre === "escape" && estado === "grabando") await p.screenshot({ path: `${carpeta}/borrador-al-salir.png` });
      if (nombre === "fondo") {
        await visibilidad("visible");
        await p.click('.bbar [data-view="directo"]');
        fila.navega = await p.waitForSelector('.bbar [data-view="directo"].on', { timeout: 3000 }).then(() => true, () => false);
      }
      out.filas[nombre] = fila;
    }
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
