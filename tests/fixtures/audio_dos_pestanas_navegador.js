// Dos pestañas y un dictado en la primera: la segunda no lo ofrece mientras la primera viva, y sí al cerrarla. Uso:
// node audio_dos_pestanas_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
// Micro de mentira de Chromium; el PC «caído» (route) es solo el de la primera pestaña.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const errores = [], out = {};
  const esperar = async (fn, ms = 20000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await dormir(150); } return false; };
  const tira = async (p) => (await p.locator(".pend-fila").allInnerTexts()).join(" | ");

  // Cada caso, en su contexto (su IndexedDB). `dictar` deja en la primera pestaña un dictado en ese estado.
  const caso = async (nombre, dictar) => {
    const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, permissions: ["microphone"] });
    const abrirPagina = async (sinVivo) => {
      const p = await ctx.newPage();
      if (sinVivo) await p.routeWebSocket(/api\/voz\/ws/, (ws) => ws.close()); // solo vale puesto antes de cargar
      p.on("pageerror", (e) => errores.push(e.message));
      await p.goto(base);
      await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
      if (await p.$("#login:not([hidden])")) {
        await p.fill('input[name="usuario"]', "ana");
        await p.fill('input[name="password"]', "una-contraseña-larga");
        await p.click('#form-login button[type=submit]');
      }
      await p.waitForSelector("html[data-sb-listo]");
      return p;
    };
    const a = await abrirPagina(nombre !== "grabando");
    await a.click('[data-view="chat"]');
    await a.mouse.move(300, 450);
    await a.locator(".c-ses", { hasText: "Conversación A" }).first().click();
    await a.waitForSelector(".c-componer textarea");
    await dictar(a);
    const otra = await abrirPagina();
    await dormir(1500); // lo recuperado se pinta nada más entrar
    const r = { conLaPrimeraViva: await tira(otra) };
    await otra.screenshot({ path: `${carpeta}/audio-${nombre}-viva.png` });
    r.enLaPrimera = await tira(a);
    await a.close();
    await esperar(async () => (await tira(otra)).includes("Dictado"), 8000);
    r.alCerrarla = await tira(otra);
    await otra.screenshot({ path: `${carpeta}/audio-${nombre}-cerrada.png` });
    const boton = otra.locator(".pend-fila button", { hasText: /Transcribir|Reenviar/ }).first();
    if (await boton.count()) await boton.click();
    await esperar(async () => (await tira(otra)).includes("Dictado recuperado"), 15000);
    r.trasTranscribir = await tira(otra);
    out[nombre] = r;
    await ctx.close();
  };
  const micro = (p) => p.click(".c-componer .voz-btn");

  await caso("grabando", async (a) => { await micro(a); await dormir(1500); });
  await caso("esperando", async (a) => {
    await a.route("**/api/voz/**", (route) => route.abort());
    await micro(a); await dormir(1500); await micro(a);
    await esperar(async () => (await tira(a)).includes("guardado"));
  });
  await caso("fallido", async (a) => {
    await a.route("**/api/voz/**", (route) => route.fulfill({ status: 500, contentType: "application/json", body: '{"error":"fallo del oído"}' }));
    await micro(a); await dormir(1500); await micro(a);
    await esperar(async () => (await tira(a)).includes("no se pudo"));
  });

  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
