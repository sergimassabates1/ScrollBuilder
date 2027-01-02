// El panel del micrófono cuando algo se cruza: un borrador a la vista, la «X» mientras transcribe, una lista vieja que
// llega tarde, un dictado esperando al PC y una petición que se reanuda.
// Uso: node micro_revision_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const out = { errores: [] };
  const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(30000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".cj-post");
  await dormir(1000);
  let envios = [];
  p.on("request", (r) => { if (r.method() === "POST" && /\/api\/sesiones$/.test(r.url())) envios.push(r.postDataJSON().texto); });
  // Sin texto en vivo y con la transcripción lenta o caída a voluntad.
  let tarda = 0, caido = false;
  await p.route(/\/api\/voz\/(parcial|transcribir|final)/, async (r) => { if (caido) return r.abort(); await dormir(tarda); await r.continue().catch(() => null); });
  await p.evaluate(() => { window.SBN_VOZ_CONTINUA.posible = () => false; });
  const voz = (v) => p.waitForSelector(`.mic-hoja .voz-caja[data-voz="${v}"]`, { state: "attached" });
  const tocar = (s) => p.evaluate((q) => document.querySelector(q).click(), s);
  const abierta = () => p.evaluate(() => document.documentElement.classList.contains("mic-abierto"));
  const caja = () => p.evaluate(() => document.querySelector(".mic-hoja textarea").value);
  const escribir = (v) => p.evaluate((x) => { const t = document.querySelector(".mic-hoja textarea"); t.value = x; t.dispatchEvent(new Event("input", { bubbles: true })); }, v);
  const parar = async () => { await tocar(".mic-hoja .mic-onda"); await voz("reposo"); };

  // 1. Con un borrador guardado, abrir lo enseña y no se pone a grabar.
  await tocar(".bb-mic"); await voz("grabando"); await parar();
  await escribir("borrador de antes");
  await p.keyboard.press("Escape"); await dormir(300);
  await tocar(".bb-mic"); await dormir(1500);
  out.borrador = { voz: await p.getAttribute(".mic-hoja .voz-caja", "data-voz"), seVe: await p.locator(".mic-hoja textarea").isVisible(), texto: await caja() };
  await tocar(".mic-hoja .mic-cancelar"); await dormir(300);

  // 2. La «X» mientras transcribe, antes de enviar y justo después de enviar.
  out.equis = {};
  for (const caso of ["parado", "enviado"]) {
    tarda = 3000; envios = [];
    await tocar(".bb-mic"); await voz("grabando"); await dormir(1200);
    await tocar(caso === "parado" ? ".mic-hoja .mic-onda" : ".mic-hoja .mic-enviar");
    await voz("transcribiendo");
    await tocar(".mic-hoja .mic-cancelar"); await dormir(200);
    const cerrada = !(await abierta());
    await dormir(5000);
    tarda = 0;
    await tocar(".bb-mic"); await voz("grabando"); await parar(); await dormir(500);
    out.equis[caso] = { cerrada, envios: envios.length, queda: (await caja()).includes("borrador de antes") };
    out.equis[caso].pendiente = await p.locator(".mic-aparte .mic-ap, #pend-envio .pend-fila").count();
    await tocar(".mic-hoja .mic-cancelar"); await dormir(500);
  }

  // 3. Una lista de conversaciones pedida antes del envío llega después.
  const enviarTexto = async (texto) => {
    await tocar(".bb-mic"); await voz("grabando"); await parar(); await escribir(texto);
    await tocar(".mic-hoja .mic-enviar");
    await p.waitForSelector(".mic-hoja", { state: "hidden" });
  };
  await enviarTexto("la peticion vieja");
  let frena = 0, estado = "running";
  await p.route(/\/api\/sesiones$/, async (ruta) => {
    if (ruta.request().method() !== "GET") return ruta.continue();
    const r = await ruta.fetch(), docs = await r.json();
    docs.forEach((d) => { d.data.lastRun = { status: estado }; d.estado = { pregunta: false, enCola: false }; });
    const ms = frena; frena = 0; await dormir(ms);
    await ruta.fulfill({ response: r, json: docs }).catch(() => null);
  });
  const textos = () => p.locator(".sb-pet-t > span").allTextContents();
  await p.waitForFunction(() => /Trabajando/.test((document.querySelector(".sb-pet") || {}).textContent || ""));
  await tocar(".bb-mic"); await voz("grabando"); await parar(); await escribir("la peticion nueva");
  frena = 3000;
  await p.waitForRequest((r) => r.method() === "GET" && /\/api\/sesiones$/.test(r.url()));
  await dormir(300);
  await tocar(".mic-hoja .mic-enviar");
  await dormir(4000);
  out.lista = await textos();

  // 6. «No ha terminado» cambia cuando la conversación se reanuda, sin salir del Feed.
  const pone = (re) => p.waitForFunction((x) => new RegExp(x).test(document.querySelector(".sb-pet").textContent), re, { timeout: 25000 }).then(() => true, () => false);
  estado = "failed";
  const fallo = await pone("No ha terminado");
  await dormir(1000);
  estado = "running";
  out.reanudada = fallo && await pone("Trabajando");

  // 4. Con un dictado anterior esperando al PC, la «X» no lo espera ni cierra después el panel que se abra.
  await tocar(".bb-mic"); await voz("grabando"); caido = true; await dormir(1500);
  await tocar(".mic-hoja .mic-onda"); await voz("transcribiendo"); await voz("reposo"); // pasa a segundo plano
  await tocar(".mic-hoja .mic-pausa"); await voz("grabando"); await dormir(800);
  await tocar(".mic-hoja .mic-cancelar"); await dormir(1500);
  out.fondo = { cerrada: !(await abierta()) };
  if (!out.fondo.cerrada) await p.keyboard.press("Escape");
  await dormir(300);
  await tocar(".bb-mic"); await voz("grabando");
  caido = false;
  await p.evaluate(() => window.dispatchEvent(new Event("online")));
  await dormir(20000);
  out.fondo.sigueAbierta = await abierta();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
