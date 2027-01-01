// El icono de arriba a la izquierda: clic al Feed; Ctrl+clic, el Feed en otra pestaña.
// Uso: node logo_feed_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  // El Chromium completo: el recortado de serie se atasca 1 de cada 4 veces al abrir la pestaña del Ctrl+clic.
  const b = await chromium.launch({ channel: "chromium" });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  ctx.on("page", (n) => n.on("pageerror", (e) => errores.push(e.message)));
  p.on("pageerror", (e) => errores.push(e.message));
  // Solo en esta pestaña: la del Ctrl+clic comparte localStorage, y nace en about:blank, donde leerlo da error.
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const out = {};
  const vista = (q) => q.evaluate(() => window.SBT.vista());
  const irAChat = () => p.evaluate(() => window.SBT.setView("chat"));

  await irAChat();
  await p.click(".side .ws-logo");
  out.clicAlFeed = (await vista(p)) === "cartas";
  await p.screenshot({ path: `${carpeta}/logo-feed.png` });

  await irAChat();
  const [n] = await Promise.all([ctx.waitForEvent("page"), p.click(".side .ws-logo", { modifiers: ["Control"] })]);
  await n.waitForSelector("html[data-sb-listo]", { state: "attached" });
  out.otraPestanaEnElFeed = (await vista(n)) === "cartas";
  out.estaSigueDondeEstaba = (await vista(p)) === "chat";

  await p.focus(".side .ws-logo");
  await p.keyboard.press("Enter");
  out.tecladoAlFeed = (await vista(p)) === "cartas";

  console.log(JSON.stringify({ ...out, errores }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
