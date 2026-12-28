// Una conversación con DOS tarjetas sin contestar (dos llamadas a `preguntar` del mismo run). Se contestan con UN
// mensaje de grupo (`respondeA` con la lista) y, al recargar el chat, las dos salen «Respondida».
// Uso: node pendientes_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, modo] = [process.argv[3], process.argv[4], process.argv[5]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const entrar = async () => {
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click('#form-login button[type=submit]');
    await p.waitForSelector('[data-pregunta="q2"]', { timeout: 10000 });
  };
  const estados = () => p.locator(".con-hilo .pq-estado").allTextContents();
  const abrirChat = async () => {
    await p.evaluate(() => window.BandejaExt.abrirSesion("s-dos"));
    await p.waitForSelector(".con-hilo .pq-estado", { state: "attached", timeout: 10000 }); // en una pendiente el estado no se ve
    await dormir(500);
  };
  const out = {};
  await entrar();
  // la Bandeja alternativa de una extensión recibe `responderGrupo` (lo que usa el Mazo)
  await p.evaluate(() => window.BandejaExt.bandeja({ nombre: "prueba", pintar: (donde, ctx) => { window.__ctx = ctx; } }));
  await p.waitForFunction(() => !!window.__ctx, null, { timeout: 5000 });
  out.enBandeja = await p.locator("[data-pregunta]").evaluateAll((l) => l.map((e) => e.dataset.pregunta));
  await abrirChat();
  out.antes = await estados();
  await p.screenshot({ path: `${carpeta}/pendientes-chat-antes.png` });
  await p.evaluate(async (modo) => {
    const its = window.__ctx.b.preguntas_chat.filter((x) => x.session === "s-dos");
    if (modo === "una") { await window.__ctx.responderChat(its[0], "Respuestas del usuario:\n- Color: Azul", [{ header: "Color", elegidas: ["Azul"], otra: "", nota: "" }]); return; }
    await window.__ctx.responderGrupo(its, "Respuestas del usuario:\n- Color: Azul\n- Tamaño: Grande", [
      { header: "Color", elegidas: ["Azul"], otra: "", nota: "" },
      { header: "Tamaño", elegidas: ["Grande"], otra: "", nota: "" },
    ]);
  }, modo);
  await dormir(500);
  out.trasEnviar = await estados();
  await p.reload();
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  await dormir(1000);
  await abrirChat();
  out.trasRecargar = await estados();
  await p.screenshot({ path: `${carpeta}/pendientes-chat-recargado${modo || ""}.png` });
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
