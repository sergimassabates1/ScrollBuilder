// Tocar un aviso del Feed con la app cerrada (`/?abrir=mazo:`) y con ella abierta, con red de móvil: cada petición a la API
// tarda RED ms. node aviso_abre_feed_navegador.js <playwright> <url> <capturas> <ancho>. Última línea: JSON.
const [, , PW, URL_, OUT, ANCHO] = process.argv;
const { chromium } = require(PW);
const { quitar } = require("./rutas");
const ancho = +ANCHO, RED = 1500;
const base = URL_.replace(/\/$/, "");
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const res = { errores: [], sinCsrf: [], red: RED };

// La señal que se ve: dónde está, si lleva caja y si pisa alguna publicación.
const mirar = () => {
  const ns = [...document.querySelectorAll(".al-dia, .cargador, .loading:not(.local)")].filter((n) => n.checkVisibility());
  if (!ns.length) return null;
  const e = getComputedStyle(ns[0]), r = ns[0].getBoundingClientRect(), cab = document.querySelector(".cj-cab");
  return { texto: ns[0].textContent, cuantas: ns.length, enLaBarra: cab.contains(ns[0]), caja: e.borderTopWidth !== "0px" || e.boxShadow !== "none",
    bajoLaBarra: r.bottom > cab.getBoundingClientRect().bottom + 0.5, cabe: cab.scrollWidth <= cab.clientWidth + 1 };
};

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: ancho, height: ancho < 500 ? 844 : 800 }, colorScheme: ancho < 500 ? "dark" : "light" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  p.on("response", (r) => { if (r.status() === 403) res.sinCsrf.push(r.url().replace(base, "")); });
  // Sin servicio de push de verdad: la suscripción no contesta nunca, y no puede frenar el Feed.
  // Y sin permiso de avisos, que Chromium sin pantalla no concede: los puestos se apuntan en el navegador.
  await p.addInitScript(() => {
    PushManager.prototype.getSubscription = () => new Promise(() => null);
    const leer = () => JSON.parse(localStorage.getItem("avisos") || "[]"), dejar = (l) => localStorage.setItem("avisos", JSON.stringify(l));
    ServiceWorkerRegistration.prototype.showNotification = async (_t, o) => dejar([...leer().filter((x) => x.tag !== o.tag), { tag: o.tag, data: o.data }]);
    ServiceWorkerRegistration.prototype.getNotifications = async () => leer().map((x) => ({ ...x, close: () => dejar(leer().filter((y) => y.tag !== x.tag)) }));
  });
  const post = (t) => p.locator(".cj-post", { hasText: t });
  const avisos = () => p.evaluate(async () => (await (await navigator.serviceWorker.ready).getNotifications()).map((n) => n.tag).sort());
  const poner = () => p.evaluate(async () => {
    const reg = await navigator.serviceWorker.ready;
    for (const [tag, mazo] of [["sb-feed", ""], ["bandeja-mazo", "t:X@1"], ["otra", null]]) await reg.showNotification(tag, { tag, data: { mazo } });
  });
  const nueva = () => ctx.request.get(`${base}/api/prueba/nueva`);
  await p.goto(base);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await post("Informe").first().waitFor();
  await dormir(800); // que se guarde la copia
  await p.evaluate(() => navigator.serviceWorker.ready.then(() => null));

  // App cerrada: hay una publicación nueva y el aviso la anuncia.
  await nueva();
  await poner();
  res.avisosAntes = await avisos();
  await p.route("**/api/**", async (r) => { await dormir(RED); await r.continue().catch(() => null); });
  let t0 = Date.now();
  await p.goto(`${base}/?abrir=mazo:`, { waitUntil: "commit" });
  await post("Informe").first().waitFor();
  res.feedMs = Date.now() - t0;
  res.senal = await p.evaluate(mirar);
  await p.screenshot({ path: `${OUT}/aviso-feed-actualizando-${ancho}.png` });
  await post("Nueva 1").waitFor();
  res.nuevaMs = Date.now() - t0;
  await p.waitForFunction(() => !document.documentElement.hasAttribute("data-al-dia"));
  await dormir(RED + 600); // el envío de lo visto
  res.trasCargar = await p.evaluate(mirar);
  res.titulo = await p.title();
  res.avisosDespues = await avisos();
  await p.screenshot({ path: `${OUT}/aviso-feed-listo-${ancho}.png` });

  // App abierta en otra vista: sw.js la enfoca y le manda el mensaje.
  await p.evaluate(() => SBT.setView("chat"));
  await nueva();
  await poner();
  t0 = Date.now();
  await p.evaluate(() => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data: { tipo: "abrir", mazo: "" } })));
  await post("Informe").first().waitFor();
  res.abiertaMs = Date.now() - t0;
  res.abiertaSenal = await p.evaluate(mirar);
  await post("Nueva 2").waitFor();
  await p.waitForFunction(() => !document.documentElement.hasAttribute("data-al-dia"));
  res.abiertaAvisos = await avisos();

  // La sesión caducó: con la copia pintada, la entrada sale igual y no queda nada de lo de antes.
  await quitar(p, "**/api/**");

  // La sesión no llega a la primera (un corte): lo que se envía no sale sin su CSRF, la pide otra vez y llega.
  let cortes = 0;
  await p.route("**/api/yo*", (r) => (cortes++ ? r.continue() : r.abort()));
  await nueva();
  const enviado = p.waitForResponse((r) => r.url().endsWith("/api/feed/visto") && r.ok());
  await p.goto(`${base}/?abrir=mazo:`);
  await post("Nueva 3").waitFor();
  await p.evaluate(() => BandejaExt.api("/api/feed/visto", { metodo: "POST", cuerpo: { claves: [] } }).catch(() => null));
  res.trasCorte = await enviado.then(() => true, () => false);
  await quitar(p, "**/api/yo*");
  // Adjuntar algo antes de que llegue la sesión: espera a tenerla.
  await p.route("**/api/yo*", async (r) => { await dormir(RED); await r.continue().catch(() => null); });
  const subido = p.waitForResponse((r) => r.url().includes("/api/adjuntos?"));
  await p.goto(`${base}/?abrir=mazo:`, { waitUntil: "commit" });
  await post("Informe").first().waitFor();
  await p.evaluate(() => SBT.setView("chat"));
  await p.getByRole("button", { name: "Nueva conversación" }).first().click();
  await p.locator('.c-componer input[type="file"]').first().setInputFiles({ name: "nota.txt", mimeType: "text/plain", buffer: Buffer.from("hola") });
  res.adjunto = await subido.then((r) => r.ok(), () => null);
  await quitar(p, "**/api/yo*");
  await ctx.clearCookies();
  await p.goto(`${base}/?abrir=mazo:`);
  await p.locator("#form-login").waitFor();
  await dormir(500);
  res.caducada = await p.evaluate(() => ({ raiz: document.querySelector("#root").checkVisibility(), yo: localStorage.getItem("sb.yo"), titulo: document.title }));
  // Al volver a entrar, la señal no se queda puesta.
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await post("Informe").first().waitFor();
  await dormir(1500);
  res.trasEntrar = await p.evaluate(mirar);

  // Con el Feed ya abierto: lo que llega fuera de la pantalla es nuevo hasta que la inercia lo trae, aunque el gesto acabara antes.
  await p.setViewportSize({ width: ancho, height: 420 });
  await dormir(10000); // lo que llega nada más abrir se da por visto
  await nueva();
  await p.evaluate(() => BandejaExt.cargarBandeja());
  await post("Nueva 4").waitFor();
  await p.mouse.move(60, 200);
  await dormir(1300);
  res.sinLlegar = await p.title();
  await post("Nueva 4").evaluate((n) => n.scrollIntoView());
  await p.waitForFunction(() => !document.title.startsWith("("), null, { timeout: 4000 }).catch(() => null);
  res.alLlegar = await p.title();
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
