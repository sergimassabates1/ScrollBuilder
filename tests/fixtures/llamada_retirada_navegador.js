// Retirar el sí (o borrar la clave) desde otra pestaña: en plena llamada, o con el micro aún sin dar.
// Uso: node llamada_retirada_navegador.js <playwright> <url> <carpeta> <modelo> <cuándo> <cómo>.
// cuándo: en-llamada | micro-pendiente | sin-respuesta. cómo: si | clave | sin-respuesta (el PC no
// contesta) | pausa (la página se para y la primera pregunta al volver no llega; no se retira nada)
// | suspendido (el navegador para el audio en plena llamada; no se retira nada) | colgado (igual, y
// además `resume()` no contesta hasta que se suspende otra vez).
// Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, modelo, cuando, como] = process.argv.slice(3);
const integracion = modelo === "openrouter" ? "openrouter-voz" : modelo;

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const contexto = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const google = { conexiones: 0, mensajes: [] }; // Google de mentira: lo que la página le manda
  await contexto.routeWebSocket(/generativelanguage/, (ws) => {
    google.conexiones++;
    ws.onMessage((m) => {
      if (String(m).includes('"setup"')) ws.send(JSON.stringify({ setupComplete: {} }));
      else google.mensajes.push(Date.now());
    });
  });
  // El micro no se concede hasta que la prueba lo suelta.
  if (cuando !== "en-llamada") await contexto.addInitScript(() => {
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    const permiso = new Promise((ok) => { window.darMicro = ok; });
    navigator.mediaDevices.getUserMedia = async (c) => { window.micPedido = true; await permiso; return real(c); };
  });
  const p = await contexto.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(String(e)));
  // Un salto del reloj de la página hace de pausa: el sí sale caducado al volver.
  if (como === "pausa") await contexto.addInitScript(() => { const real = Date.now.bind(Date); window.salto = 0; Date.now = () => real() + window.salto; });
  // Para poder pararle el audio a la llamada como lo haría el navegador.
  if (como === "suspendido" || como === "colgado") await contexto.addInitScript(() => { const A = window.AudioContext; window.audios = []; window.AudioContext = class extends A { constructor(...a) { super(...a); window.audios.push(this); } }; });
  const entrar = async (pagina) => {
    await pagina.goto(base);
    await pagina.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
    if (await pagina.$("#login:not([hidden])")) {
      await pagina.fill('input[name="usuario"]', "ana");
      await pagina.fill('input[name="password"]', "una-contraseña-larga");
      await pagina.click("#form-login button[type=submit]");
    }
    await pagina.waitForSelector("html[data-sb-listo]");
    await pagina.waitForFunction(() => window.BandejaExt && window.SBT);
  };
  const integrar = (pagina, metodo, cuerpo) => pagina.evaluate(([id, m, c]) => window.BandejaExt.api(`/api/integraciones/${id}`, { metodo: m, ...(c ? { cuerpo: c } : {}) }), [integracion, metodo, cuerpo]);
  await entrar(p);
  await integrar(p, "POST", { clave: "clave-de-prueba-4321", consentimiento: true });
  await p.evaluate((m) => localStorage.setItem("sb.llamada.modelo", m), modelo);
  const otra = await contexto.newPage();
  await entrar(otra);
  await p.bringToFront();
  await p.waitForFunction(() => window.SBLLAMADA && window.SBLLLIVE && window.SBLLLIVE.llamar);
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.click(".cj-vista .ll-llamar");

  if (cuando === "en-llamada") {
    await p.waitForSelector('.ll-panel.ll-live[data-estado="escuchando"]');
    await p.waitForTimeout(2500); // la llamada dura más que la caducidad: sigue si el sí sigue
  } else await p.waitForFunction(() => window.micPedido);
  if (como === "pausa") {
    let preguntas = 0, alPreguntar = 0, alContestar = 0, contestada;
    const reintento = new Promise((ok) => { contestada = ok; });
    await contexto.route("**/api/llamada/live/permiso*", async (r) => {
      preguntas++;
      if (preguntas === 1) return r.abort();
      if (preguntas === 2) {
        alPreguntar = google.mensajes.length;
        await new Promise((ok) => setTimeout(ok, 1500));
        alContestar = google.mensajes.length;
        await r.continue();
        return contestada();
      }
      return r.continue();
    });
    await p.evaluate(() => { window.salto = 10000; });
    await Promise.race([reintento, p.waitForSelector(".ll-aviso-t", { state: "visible", timeout: 20000 })]);
    await p.waitForTimeout(2000);
    const aviso = await p.locator(".ll-aviso-t").isVisible() ? await p.locator(".ll-aviso-t").innerText() : "";
    const despues = google.mensajes.length - alContestar;
    await p.screenshot({ path: `${carpeta}/corte-${modelo}-pausa.png` });
    await b.close();
    console.log(JSON.stringify({ aviso, errores, preguntas, sinEnviar: alContestar - alPreguntar, despues }));
    return;
  }
  if (como === "suspendido" || como === "colgado") {
    await p.evaluate((colgado) => Promise.all(window.audios.map((c) => {
      const parado = c.suspend();
      if (colgado) {
        c.resume = () => new Promise(() => {});
        c.suspend = () => { delete c.resume; delete c.suspend; return c.suspend(); };
      }
      return parado;
    })), como === "colgado");
    await p.waitForTimeout(2500);
    const parado = google.mensajes.length;
    await p.waitForTimeout(2000);
    const despues = google.mensajes.length - parado;
    await b.close();
    console.log(JSON.stringify({ errores, despues }));
    return;
  }
  const antes = google.mensajes.length;
  if (cuando === "sin-respuesta" || como === "sin-respuesta") await contexto.route("**/api/llamada/live/permiso*", (r) => r.abort());
  else if (como === "si") await integrar(otra, "POST", { consentimiento: false });
  else await integrar(otra, "DELETE");
  const retirado = Date.now();
  if (cuando !== "en-llamada") await p.evaluate(() => window.darMicro());
  await p.waitForSelector('.ll-aviso-t', { state: "visible", timeout: 20000 });
  const colgadaMs = Date.now() - retirado;
  const aviso = await p.locator(".ll-aviso-t").innerText();
  await p.screenshot({ path: `${carpeta}/corte-${modelo}-${cuando}-${como}.png` });
  await p.waitForTimeout(2000); // nada más sale después
  const ultimo = google.mensajes.length ? google.mensajes[google.mensajes.length - 1] : null;
  await b.close();
  console.log(JSON.stringify({ aviso, errores, retirado, colgadaMs, antes, conexiones: google.conexiones, ultimoMs: ultimo === null ? null : ultimo - retirado }));
})().catch((e) => { console.error(e); process.exit(1); });
