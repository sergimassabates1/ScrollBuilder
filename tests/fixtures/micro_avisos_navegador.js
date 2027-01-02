// La hoja del micrófono sin conexión, con una llamada, al quitar un proyecto y al descartar o recargar (SB-668).
// Uso: node micro_avisos_navegador.js <playwright> <url> <carpeta> <caso[@1280]>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, pedido] = process.argv.slice(3);
const [caso, ancho] = pedido.split("@");
// En el móvil, el botón de la barra; en el ordenador, el que hay encima de «Tus proyectos».
const BOTON = ancho ? ".pr-mic" : ".bb-mic";
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const out = { errores: [] };
  const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", ...(ancho ? { viewport: { width: Number(ancho), height: 800 } } : { viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true }) });
  const pestana = async () => {
    const nueva = await ctx.newPage();
    nueva.setDefaultTimeout(20000);
    nueva.on("pageerror", (e) => out.errores.push(e.message));
    return nueva;
  };
  let p = await pestana();
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(BOTON);
  await p.waitForSelector(".cj-post");
  await dormir(600);

  const caja = () => p.locator(".mic-hoja textarea");
  const chip = (n) => p.locator(".mic-hoja .chip", { hasText: n }).click();
  const escribir = async (x) => { await caja().fill(x); await caja().blur(); };
  const grabando = () => p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" });
  const enReposo = () => p.waitForSelector('.mic-hoja .voz-caja[data-voz="reposo"]', { state: "attached", timeout: 40000 });
  // Tocar la onda para de grabar y deja el texto a la vista.
  const parar = async () => { await grabando(); await p.click(".mic-hoja .mic-onda"); await enReposo(); await caja().blur(); };
  // Grabando no hay cuadro a la vista: el texto se pone como lo pondría el dictado.
  const dictado = (v) => p.evaluate((x) => { const t = document.querySelector(".mic-hoja textarea"); t.value = x; t.dispatchEvent(new Event("input", { bubbles: true })); }, v);
  const cerrar = () => p.keyboard.press("Escape");
  const enviar = async () => { await dormir(700); await p.click(".mic-hoja .mic-enviar"); };
  const texto = (sel) => p.evaluate((s) => [...document.querySelectorAll(s)].filter((n) => n.getClientRects().length).map((n) => n.textContent), sel);
  // Lo que se ve de verdad en el centro de cada cosa: lo que no es ella ni suyo, la tapa.
  const tapados = (sels) => p.evaluate((lista) => lista.filter((s) => {
    const n = document.querySelector(s);
    if (!n || !n.getClientRects().length) return true;
    const r = n.getBoundingClientRect(), x = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return !x || !(x === n || n.contains(x));
  }), sels);
  const DE_LA_HOJA = [".mic-hoja .chip", ".mic-hoja .mic-cancelar", ".mic-hoja .mic-enviar"];
  const quitarTaller = () => p.evaluate(async () => { await window.SBN.api("/api/proyectos/taller", { metodo: "DELETE" }); await window.SBN.proyectosCambiados(); });
  const sinVoz = () => p.route(/\/api\/voz\/config/, (route) => route.fulfill({ json: { lista: false } }));

  if (caso === "sin-red") {
    await sinVoz();
    await p.reload();
    await p.waitForSelector(BOTON);
    await dormir(600);
    await ctx.setOffline(true);
    out.tapados = [];
    for (const x of ["primero", "segundo"]) {
      await p.click(BOTON);
      await chip("Taller Ruiz");
      await escribir(x);
      await enviar();
      await dormir(1500);
      out.tapados.push(...(await tapados(DE_LA_HOJA)));
      await dormir(10500);
      await p.click(BOTON);
      await dormir(400);
      await caja().blur();
      await dormir(200);
      out.tapados.push(...(await tapados([...DE_LA_HOJA, ".mic-hoja textarea"])));
      await p.screenshot({ path: `${carpeta}/sin-red-${x}${ancho || ""}.png` });
      await cerrar();
      await dormir(400);
    }
    await p.screenshot({ path: `${carpeta}/sin-red-tira${ancho || ""}.png` });
    out.tira = await texto("#pend-envio .pend-txt");
    await ctx.setOffline(false);
    await dormir(20000);
    out.queda = await texto("#pend-envio .pend-txt");
    await p.screenshot({ path: `${carpeta}/sin-red-vuelve${ancho || ""}.png` });
  } else if (caso === "recarga-tras-enviar") {
    // El cuadro que ya envió una vez se reutiliza: lo tecleado en él tampoco se pierde.
    await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
    await p.click(BOTON);
    await chip("Taller Ruiz");
    await parar();
    await escribir("el enviado");
    await enviar();
    await dormir(3000);
    await p.route(/\/api\/voz\/(parcial|transcribir)/, (route) => route.abort());
    await p.click(BOTON);
    await grabando();
    await dictado("tecleado despues");
    await dormir(1200);
    await cerrar();
    await dormir(1000);
    await p.reload();
    await p.waitForSelector(BOTON);
    await dormir(1500);
    await p.click(BOTON);
    await dormir(800);
    out.filas = await texto(".mic-hoja .mic-ap");
  } else if (caso === "llamada") {
    // La pastilla de una llamada en marcha: la clase y el panel que pone llamada-live.js.
    await p.evaluate(() => {
      document.body.classList.add("ll-con-pastilla");
      const n = document.createElement("div");
      n.className = "ll-panel ll-live"; n.dataset.modo = "flotante";
      n.innerHTML = '<div class="ll-cab">En llamada</div>';
      n.style.position = "fixed";
      document.body.append(n);
    });
    await dormir(300);
    await p.click(BOTON);
    await grabando();
    await dormir(1500);
    out.tapados = await tapados([...DE_LA_HOJA, ".mic-hoja .mic-onda", ".mic-hoja .mic-pausa"]);
    await p.screenshot({ path: `${carpeta}/llamada-hoja${ancho || ""}.png` });
    await p.click(".mic-hoja .mic-onda");
    await enReposo();
    await caja().focus();
    await dormir(400);
    out.conTeclado = await tapados([".mic-hoja textarea", ".mic-hoja .mic-enviar"]);
    await caja().blur();
  } else if (caso === "quitado") {
    await sinVoz();
    await p.reload();
    await p.waitForSelector(BOTON);
    await dormir(600);
    await p.click(BOTON);
    await chip("Taller Ruiz");
    await escribir("presupuesto del tejado");
    await cerrar();
    await quitarTaller();
    await p.click(BOTON);
    await dormir(500);
    const ver = async () => ({ nota: await texto(".mic-nota"), quien: await texto(".mic-a"), marcados: await texto('.mic-hoja .chip[aria-checked="true"]'), borrador: await caja().inputValue() });
    out.abre = await ver();
    await p.screenshot({ path: `${carpeta}/proyecto-quitado${ancho || ""}.png` });
    await enviar();
    await dormir(800);
    out.sinElegir = await ver();
    await chip("Guardería Sol");
    out.elegido = await ver();
    await enviar();
    await dormir(3000);
  } else if (caso === "transcribiendo") {
    let ms = 14000;
    await p.route(/\/api\/voz\/(parcial|transcribir)/, async (route) => { if (/fin=1|transcribir/.test(route.request().url())) await dormir(ms); await route.continue().catch(() => null); });
    await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
    await p.click(BOTON);
    await grabando();
    await dormir(1200);
    await p.click(".mic-hoja .mic-enviar");
    await dormir(6000);
    out.espera = { nota: await texto(".mic-nota"), soloLectura: await caja().evaluate((t) => t.readOnly) };
    await p.screenshot({ path: `${carpeta}/transcribiendo.png` });
    await dormir(14000);
    out.despues = { nota: await texto(".mic-nota") };
  } else if (caso === "descartar") {
    // Un texto que el PC rechazó y quedó aparte: descartarlo se puede deshacer.
    await p.evaluate(() => window.SBN.apartados.poner({ texto: "el que rechazan", a: "taller", nombre: "Taller Ruiz" }));
    await dormir(600);
    await p.click(BOTON);
    await dormir(600);
    out.antes = await texto(".mic-hoja .mic-ap");
    await p.locator(".mic-hoja .mic-ap .mic-x").first().click();
    await dormir(400);
    out.descartado = { filas: await texto(".mic-hoja .mic-ap"), quitado: await texto(".mic-hoja .mic-quitado") };
    await p.screenshot({ path: `${carpeta}/descartado-deshacer.png` });
    await p.click(".mic-hoja .mic-quitado .btn");
    await dormir(600);
    out.deshecho = await texto(".mic-hoja .mic-ap");
  } else if (caso === "quitado-recuperar") {
    // Lo apartado de un proyecto que ya no está se recupera sin proyecto, no en el que se está viendo.
    // Sin voz: abrir la hoja no se pone a grabar, y «Recuperar» no tiene que esperar al cuadro.
    await sinVoz();
    await p.reload();
    await p.waitForSelector(".bb-mic");
    await dormir(600);
    await p.evaluate(() => window.SBN.apartados.poner({ texto: "presupuesto del tejado", a: "taller", nombre: "Taller Ruiz" }));
    await quitarTaller();
    await p.click(".bb-mic");
    await p.locator(".mic-hoja .mic-ap button", { hasText: "Recuperar" }).click();
    await dormir(600);
    out.recuperado = { nota: await texto(".mic-nota"), marcados: await texto('.mic-hoja .chip[aria-checked="true"]'), borrador: await caja().inputValue() };
    await enviar();
    await dormir(1500);
  } else if (caso === "vivo") {
    // Dictar en vivo en el cuadro cuyo mensaje anterior aún está saliendo.
    await p.route(/\/api\/sesiones/, async (route) => { if (route.request().method() === "POST") await dormir(5000); await route.continue().catch(() => null); });
    await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
    await p.click(BOTON);
    await parar();
    await escribir("primero");
    await enviar();
    await dormir(500);
    await p.click(".mic-hoja .mic-pausa");
    await grabando();
    await dormir(9000);
    await p.click(".mic-hoja .mic-onda");
    await enReposo();
    await dormir(2500);
    out.borrador = await caja().inputValue();
  } else if (caso === "recarga" || caso === "recarga-en-chat") {
    // Un dictado apartado que espera al PC, con algo tecleado: al recargar, lo tecleado sigue.
    await p.route(/\/api\/voz\/(parcial|transcribir)/, (route) => route.abort());
    await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
    await p.click(BOTON);
    await chip("Taller Ruiz");
    await grabando();
    await dictado("tecleado a mano");
    await dormir(1200);
    await cerrar();
    await dormir(1000);
    if (caso === "recarga-en-chat") {
      // En el ordenador y fuera del Feed no hay micrófono: lo apuntado espera a que lo haya.
      await p.setViewportSize({ width: 1280, height: 800 });
      await p.evaluate(() => window.SBT.setView("chat"));
      await dormir(1000);
      await p.reload();
      await dormir(4000);
      await p.setViewportSize({ width: 375, height: 667 });
      await p.evaluate(() => window.SBT.setView("cartas"));
    } else await p.reload();
    await p.waitForSelector(BOTON);
    await dormir(1500);
    await p.click(BOTON);
    await dormir(800);
    out.filas = await texto(".mic-hoja .mic-ap");
    await p.screenshot({ path: `${carpeta}/tras-recargar.png` });
  } else if (caso === "dos-pestanas") {
    // Lo tecleado en un dictado que espera al PC es de su pestaña mientras siga abierta; al cerrarla, pasa a la que quede.
    await ctx.route(/\/api\/voz\/(parcial|transcribir)/, (route) => route.abort());
    const primera = p, temprana = await pestana(); // ya abierta antes de que se teclee nada
    const entrar = async (n) => { p = n; await p.goto(base); await p.waitForSelector(BOTON); await dormir(1500); };
    const ofrecidos = async (n) => {
      p = n;
      await p.click(BOTON);
      await dormir(800);
      const filas = (await texto(".mic-hoja .mic-ap")).filter((t) => t.includes("tecleado a mano"));
      await cerrar();
      await dormir(400);
      return filas;
    };
    await entrar(temprana);
    p = primera;
    await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
    await p.click(BOTON);
    await chip("Taller Ruiz");
    await grabando();
    await dictado("tecleado a mano");
    await dormir(1200);
    await cerrar();
    await dormir(800);
    const tardia = await pestana(); // abierta después
    await entrar(tardia);
    out.viva = { temprana: await ofrecidos(temprana), tardia: await ofrecidos(tardia) };
    await primera.close();
    await dormir(1500);
    out.cerrada = { temprana: await ofrecidos(temprana), tardia: await ofrecidos(tardia) };
    await temprana.close();
    await tardia.close();
    const otra = await pestana();
    await entrar(otra);
    out.despues = await ofrecidos(otra);
    await p.screenshot({ path: `${carpeta}/dos-pestanas.png` });
  } else if (caso === "audio-descartado") {
    await p.route(/\/api\/voz\/(parcial|transcribir)/, (route) => route.abort());
    await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
    await p.click(BOTON);
    await chip("Taller Ruiz");
    await grabando();
    await dormir(1200);
    await p.click(".mic-hoja .mic-enviar");
    await cerrar();
    await p.locator("#pend-envio .btn", { hasText: "Descartar" }).first().click({ timeout: 40000 });
    await p.waitForFunction(() => /descartado/.test((document.querySelector(".mic-dice") || {}).textContent || ""), null, { timeout: 30000 }).catch(() => null);
    out.linea = await texto(".mic-dice");
    await p.screenshot({ path: `${carpeta}/audio-descartado.png` });
  } else if (caso === "recuperado") {
    // Se recupera un texto, se envía sin red y la app se recarga: no se vuelve a ofrecer.
    await sinVoz();
    await p.reload();
    await p.waitForSelector(BOTON);
    await p.evaluate(() => window.SBN.apartados.poner({ texto: "recuperame", a: "taller", nombre: "Taller Ruiz" }));
    await dormir(600);
    await p.click(BOTON);
    await p.click(".mic-hoja .mic-ap .btn");
    await dormir(600);
    await p.route(/\/api\/sesiones/, (route) => (route.request().method() === "POST" ? route.abort() : route.continue()));
    await enviar();
    await dormir(1500);
    await p.reload();
    await p.waitForSelector(BOTON);
    await dormir(1500);
    await p.click(BOTON);
    await dormir(800);
    out.filas = await texto(".mic-hoja .mic-ap");
    out.tira = await p.locator("#pend-envio .pend-txt").allTextContents();
  } else if (caso === "mas") {
    // Lo que flota no tapa la hoja de «Más», con la barra de siempre; y el punto se va al contestar.
    const punto = () => p.evaluate(() => { const n = document.querySelector(".bb-mas .cnt-punto, .bb-mas .bb-cnt"); return n ? n.title : ""; });
    out.puntoAntes = await punto();
    await p.locator(".cj-post button", { hasText: "Sí" }).first().click();
    await dormir(600);
    await p.click(".bb-mas");
    await dormir(600);
    out.sobreMas = await p.evaluate(() => {
      const n = [...document.querySelectorAll(".cj-feed-aviso")].find((x) => x.closest(".cj"));
      if (!n) return "sin aviso";
      n.hidden = false; n.textContent = "Un aviso del Feed";
      const r = n.getBoundingClientRect(), x = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return n.contains(x) ? "tapa" : "debajo";
    });
    await p.screenshot({ path: `${carpeta}/mas-sin-deshacer-encima.png` });
    await p.click(".mas-x");
    await dormir(12000);
    out.puntoDespues = await punto();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
