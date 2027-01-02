// El PC no contesta (reinicio, sin Internet) y no se pierde nada. Uso: node sin_perdida_navegador.js
// <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON. Se cortan las peticiones desde el navegador
// (route.abort = el fetch falla, como cuando el túnel no ve al PC) y se mira qué queda en la pantalla y en el móvil
// (IndexedDB). Micro de mentira de Chromium; el servidor tiene un oído de mentira.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

let caido = false;
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, permissions: ["microphone"] });
  const errores = [];
  const abrirPagina = async () => {
    const p = await ctx.newPage();
    await p.routeWebSocket(/api\/voz\/ws/, (ws) => (caido ? ws.close() : ws.connectToServer()));
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    // La segunda página ya entra logada: se espera a lo que salga (formulario o la app). `isVisible` no espera.
    await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
    if (await p.$("#login:not([hidden])")) {
      await p.fill('input[name="usuario"]', "ana");
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click('#form-login button[type=submit]');
    }
    await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
    return p;
  };
  const abrirChat = async (p) => {
    await p.click('[data-view="chat"]');
    await p.mouse.move(300, 450);
    await p.locator(".c-ses", { hasText: "Conversación A" }).first().click();
    await p.waitForSelector(".c-componer textarea", { timeout: 10000 });
    await dormir(300);
  };
  // El reinicio del PC sale con el cargador, en el centro; el resto de avisos, en la barra de arriba.
  const aviso = async (p) => (await p.locator("#aviso:visible, #cargador:visible").allInnerTexts()).join(" ");
  const guardados = (p) => p.evaluate(() => new Promise((res) => {
    const q = indexedDB.open("sb-envios");
    q.onerror = () => res({ error: true });
    q.onsuccess = () => {
      const db = q.result;
      const t = db.transaction(["items", "trozos"]);
      const a = t.objectStore("items").count(), c = t.objectStore("trozos").count();
      t.oncomplete = () => { res({ items: a.result, trozos: c.result }); db.close(); };
    };
  }));
  const esperar = async (fn, ms = 20000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await dormir(150); } return false; };
  const out = {};

  // --- A. un mensaje mientras el núcleo se reinicia: dos intentos fallan y el tercero entra ---
  let p = await abrirPagina();
  await abrirChat(p);
  let abortados = 0;
  await p.route("**/api/sesiones/*/mensajes", (route) => {
    if (route.request().method() === "POST" && abortados < 2) { abortados++; return route.abort(); }
    return route.continue();
  });
  await p.fill(".c-componer textarea", "mensaje durante el reinicio");
  await p.press(".c-componer textarea", "Enter");
  await esperar(async () => (await aviso(p)).includes("reiniciando"), 5000);
  out.avisoReinicio = await aviso(p);
  await esperar(async () => (await p.locator(".c-turnos").innerText()).includes("mensaje durante el reinicio"), 15000);
  out.turnosA = await p.locator(".c-turnos").innerText();
  out.cuadroA = await p.inputValue(".c-componer textarea");
  await esperar(async () => (await aviso(p)) === "", 8000);
  out.avisoTrasVolver = await aviso(p);
  out.abortadosA = abortados;
  out.guardadosA = await guardados(p);
  await quitar(p, "**/api/sesiones/*/mensajes");

  // --- B. el PC no contesta y se cierra la página: al reabrir se recupera y se reenvía ---
  await p.route("**/api/sesiones/*/mensajes", (route) => (route.request().method() === "POST" ? route.abort() : route.continue()));
  await p.fill(".c-componer textarea", "mensaje que se queda en el móvil");
  await p.press(".c-componer textarea", "Enter");
  await dormir(1500);
  out.guardadosB = await guardados(p); // guardado en el móvil antes de que el PC lo confirme
  await p.close();
  p = await abrirPagina();
  await p.waitForSelector(".pend-fila", { timeout: 10000 });
  out.filaB = await p.locator(".pend-fila").first().innerText();
  await p.screenshot({ path: `${carpeta}/sin-perdida-recuperado.png` });
  await p.locator(".pend-fila button", { hasText: "Reenviar" }).first().click();
  await esperar(async () => (await guardados(p)).items === 0, 8000);
  out.guardadosTrasReenviar = await guardados(p);

  // --- C. un /parcial falla en plena grabación: el texto en vivo vuelve solo, sin esperar a parar ---
  await abrirChat(p);
  let parciales = 0;
  caido = true; await p.route("**/api/voz/parcial*", (route) => {
    if (parciales < 1) { parciales++; return route.abort(); }
    return route.continue();
  });
  await p.click(".c-componer .voz-btn");
  await esperar(async () => (await p.inputValue(".c-componer textarea")).includes("hola"), 6000);
  out.vivoC = await p.inputValue(".c-componer textarea"); // antes de parar: el en vivo se recuperó tras el fallo
  await p.click(".c-componer .voz-btn");
  out.textoC = null;
  await esperar(async () => (await p.inputValue(".c-componer textarea")).includes("hola equipo"), 25000);
  out.textoC = await p.inputValue(".c-componer textarea");
  await esperar(async () => (await p.locator(".c-componer .voz-caja").getAttribute("data-voz")) === "reposo", 10000);
  out.estadoC = await p.locator(".c-componer .voz-caja").getAttribute("data-voz");
  out.parcialesAbortadosC = parciales;
  await esperar(async () => (await guardados(p)).items === 0, 5000);
  out.guardadosC = await guardados(p);
  caido = false; await quitar(p, "**/api/voz/parcial*");
  await p.fill(".c-componer textarea", "");

  // --- D. el PC deja de contestar al parar: pasados 10 s el micro queda libre y el dictado, guardado ---
  caido = true; await p.route("**/api/voz/**", (route) => route.abort());
  await p.click(".c-componer .voz-btn");
  await dormir(2000);
  await p.click(".c-componer .voz-btn");
  await esperar(async () => (await p.locator(".c-componer .voz-caja").getAttribute("data-voz")) === "reposo", 25000);
  out.estadoD = await p.locator(".c-componer .voz-caja").getAttribute("data-voz");
  await esperar(async () => (await p.locator(".pend-fila").count()) > 0, 5000);
  out.filaD = (await p.locator(".pend-fila").count()) ? await p.locator(".pend-fila").first().innerText() : "";
  out.guardadosD = await guardados(p);
  out.cuadroD = await p.inputValue(".c-componer textarea");
  await p.screenshot({ path: `${carpeta}/sin-perdida-dictado-guardado.png` });
  caido = false; await quitar(p, "**/api/voz/**"); // vuelve el PC
  await esperar(async () => (await p.inputValue(".c-componer textarea")).includes("hola equipo"), 40000);
  out.textoD = await p.inputValue(".c-componer textarea");
  await esperar(async () => (await p.locator(".pend-fila").count()) === 0, 5000);
  out.filasTrasD = await p.locator(".pend-fila").count();
  await esperar(async () => (await guardados(p)).items === 0, 5000);
  out.guardadosTrasD = await guardados(p);

  // --- E. un dictado que sigue sin transcribir al cerrar la página se ofrece al volver ---
  await p.fill(".c-componer textarea", "");
  caido = true; await p.route("**/api/voz/**", (route) => route.abort());
  await p.click(".c-componer .voz-btn");
  await dormir(1500);
  await p.click(".c-componer .voz-btn");
  await dormir(1500);
  out.guardadosE = await guardados(p);
  await p.close();
  p = await abrirPagina();
  await p.waitForSelector(".pend-fila", { timeout: 10000 });
  out.filaE = await p.locator(".pend-fila").first().innerText();
  await p.locator(".pend-fila button", { hasText: "Transcribir" }).first().click();
  await esperar(async () => (await p.locator(".pend-fila").first().innerText().catch(() => "")).includes("Dictado recuperado"), 25000);
  out.filaETrasTranscribir = await p.locator(".pend-fila").first().innerText();
  out.guardadosTrasE = await guardados(p);

  // en el móvil, al cerrarse el teclado vuelve la barra de abajo y el cuadro sube: la tira sube con él
  await abrirChat(p);
  await p.setViewportSize({ width: 390, height: 844 });
  await dormir(500);
  await p.focus(".c-componer textarea");
  await dormir(500);
  await p.fill(".c-componer textarea", "una\ndos\ntres"); // el cuadro crece: la tira se recoloca con el teclado abierto
  await dormir(500);
  await p.locator(".c-componer textarea").blur();
  await dormir(500);
  out.pisaSinTeclado = await p.evaluate(() => document.querySelector("#pend-envio").getBoundingClientRect().bottom > document.querySelector(".c-componer textarea").getBoundingClientRect().top);
  await p.screenshot({ path: `${carpeta}/sin-perdida-sin-teclado.png` });
  await p.setViewportSize({ width: 1280, height: 900 });

  // --- F. un dictado «fallido» (el PC rechaza la transcripción) y luego «Reenviar»: el texto sale, el audio no se pierde ---
  await p.close();
  p = await abrirPagina();
  await abrirChat(p);
  caido = true; await p.route("**/api/voz/**", (route) => route.fulfill({ status: 500, contentType: "application/json", body: '{"error":"fallo del oído"}' }));
  await p.click(".c-componer .voz-btn");
  await dormir(1500);
  await p.click(".c-componer .voz-btn");
  await esperar(async () => (await p.locator(".pend-fila").count()) > 0 && (await p.locator(".pend-fila").first().innerText()).includes("no se pudo"), 20000);
  out.filaF = (await p.locator(".pend-fila").count()) ? await p.locator(".pend-fila").first().innerText() : "";
  out.guardadosF = await guardados(p);
  caido = false; await quitar(p, "**/api/voz/**"); // el oído vuelve
  await p.locator(".pend-fila button", { hasText: "Reenviar" }).first().click();
  await esperar(async () => (await p.locator(".pend-fila").count()) > 0 && (await p.locator(".pend-fila").first().innerText()).includes("Dictado recuperado"), 20000);
  out.filaFTrasReenviar = (await p.locator(".pend-fila").count()) ? await p.locator(".pend-fila").first().innerText() : "";
  out.guardadosTrasF = await guardados(p);

  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
