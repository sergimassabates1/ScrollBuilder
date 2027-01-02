// El panel del micro del Feed en dos bordes: dictando se abre una conversación, y dictando caduca la sesión.
// Uso: node micro_bordes_navegador.js <playwright> <url> <carpeta> <ancho>x<alto> <conversación>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, tam, conversacion] = process.argv.slice(3);
const [width, height] = tam.split("x").map(Number), movil = width < 760;
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const out = { errores: [] };
  const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", viewport: { width, height }, ...(movil ? { hasTouch: true, isMobile: true } : {}) });
  await ctx.addInitScript(() => {
    window.__pistas = [];
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (o) => { const f = await real(o); window.__pistas.push(...f.getTracks()); return f; };
  });
  const p = await ctx.newPage();
  p.setDefaultTimeout(20000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  const entrar = async () => {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("[data-micro]:visible");
  };
  const dictar = async () => {
    await p.click("[data-micro]:visible");
    await p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]', { state: "attached" });
    await p.waitForTimeout(1200);
  };
  const vivas = () => p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").length);
  const foto = (n) => p.screenshot({ path: `${carpeta}/micro-bordes-${n}-${width}.png` });
  // Los botones del cuadro del chat que no reciben el toque en su centro, y si el panel se sale de la pantalla.
  const mirar = () => p.evaluate(() => {
    const todos = [...document.querySelectorAll(".c-componer button, .c-componer textarea")].filter((n) => n.getClientRects().length && !n.closest("details:not([open])"));
    const tapados = todos.filter((n) => { const r = n.getBoundingClientRect(), x = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!x && !!x.closest(".mic-hoja"); });
    const m = document.querySelector(".mic-hoja").getBoundingClientRect(), n = (x) => x.getAttribute("aria-label") || x.textContent.trim();
    return { botones: todos.length, tapados: tapados.map(n), dentro: m.height > 0 && m.top >= 0 && m.left >= 0 && m.right <= innerWidth && m.bottom <= innerHeight };
  });
  await p.goto(base);
  await entrar();
  await p.waitForTimeout(600);

  await dictar();
  await p.evaluate((id) => window.BandejaExt.abrirSesion(id), conversacion);
  await p.waitForSelector(".c-componer textarea:visible");
  await p.waitForTimeout(500);
  out.chat = { ...(await mirar()), vivas: await vivas() };
  await foto("chat");
  // Con un mensaje largo el cuadro crece: el panel sube con él.
  await p.fill(".c-componer textarea", "una línea\n".repeat(6));
  await p.waitForTimeout(500);
  out.largo = { ...(await mirar()), vivas: await vivas() };
  await foto("chat-largo");
  await p.fill(".c-componer textarea", "");
  await p.keyboard.press("Escape");
  await p.evaluate(() => window.BandejaExt.irA("cartas"));
  await p.waitForSelector("[data-micro]:visible");
  await p.waitForTimeout(800);

  const caducar = async (texto) => {
    await dictar();
    await p.evaluate((v) => { const t = document.querySelector(".mic-hoja textarea"); t.value = v; t.dispatchEvent(new Event("input", { bubbles: true })); }, texto);
    await ctx.clearCookies();
    await p.evaluate(() => window.SBN.api("/api/sesiones").catch(() => null));
    await p.waitForSelector("#login:visible");
  };
  const hallar = async () => {
    await p.waitForTimeout(1500);
    await p.click("[data-micro]:visible");
    await p.waitForSelector(".mic-hoja:visible");
    await p.waitForTimeout(400);
    return { borrador: await p.evaluate(() => document.querySelector(".mic-hoja textarea").value), aparte: await p.locator(".mic-ap:visible").allInnerTexts() };
  };
  await caducar("antes-de-caducar");
  await p.waitForTimeout(500);
  out.fuera = {
    vivas: await vivas(), abierto: await p.evaluate(() => document.documentElement.classList.contains("mic-abierto")),
    panel: await p.locator(".mic-hoja:visible, .mic-linea:visible").count(),
  };
  await foto("entrada");
  await entrar();
  out.vuelve = await hallar();
  await foto("vuelve");
  // Lo recuperado se tira; otra vez, pero en la entrada se espera a que acabe la transcripción y se recarga la página.
  await p.click(".mic-hoja .mic-cancelar");
  await p.waitForTimeout(600);
  await caducar("antes-de-recargar");
  await p.waitForTimeout(4000);
  await p.reload();
  await p.waitForSelector("#login:visible");
  await entrar();
  out.recarga = await hallar();
  // Ya recuperado, su apunte no se queda en el dispositivo para salir otra vez.
  await p.keyboard.press("Escape");
  out.apuntado = await p.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("sb-micro-escrito") && localStorage.getItem(k).includes("antes-de-")).length);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
