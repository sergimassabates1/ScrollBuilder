// «‹», atrás del navegador y arrastrar desde el borde izquierdo (móvil, toques de verdad por CDP).
// Uso: node volver_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const cdp = await ctx.newCDPSession(p);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const out = {};
  const foto = (n) => p.screenshot({ path: `${carpeta}/volver-${n}.png` });
  const toque = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
  const deslizar = async (x0, x1, y = 420, amedias) => {
    await toque("touchStart", x0, y);
    for (let i = 1; i <= 8; i++) { await toque("touchMove", x0 + ((x1 - x0) * i) / 8, y); await dormir(30); }
    if (amedias) await amedias();
    await toque("touchEnd");
    await dormir(800);
  };
  const desdeElBorde = (amedias) => deslizar(6, 300, 420, amedias);
  const atras = async () => { await p.goBack(); await dormir(500); };
  const vista = () => p.evaluate(() => window.SBT.vista());
  const alto = () => p.evaluate(() => document.querySelector("#content").scrollTop);
  const bajar = async () => { await p.evaluate(() => (document.querySelector("#content").scrollTop = 500)); await dormir(300); return alto(); };
  const cuenta = (sel) => p.locator(sel).count();
  const limpio = () => p.evaluate(() => [...document.querySelectorAll("#content,.sheet,.c-hilo")].every((e) => !e.style.transform));

  // El Feed, a media altura.
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.waitForSelector(".cj-post");
  const donde = await bajar();
  const enSuSitio = async () => (await vista()) === "cartas" && Math.abs((await alto()) - donde) <= 2;
  out.feedBaja = donde > 200;
  out.feedSinFlecha = (await cuenta(".top .sb-volver")) === 0;

  // Una tarea desde el Feed: «‹», el borde y atrás.
  const abrirTarea = async () => { await p.evaluate(() => window.BandejaExt.abrirTarea("T-0")); await p.waitForSelector(".sheet"); await dormir(300); };
  await abrirTarea();
  await foto("tarea");
  const flecha = await p.locator(".sheet .sb-volver").boundingBox();
  out.flechaArribaIzquierda = flecha.x < 20 && flecha.y < 40 && flecha.width >= 44 && flecha.height >= 44;
  await p.locator(".sheet .sb-volver").tap();
  await dormir(500);
  out.tareaFlecha = (await cuenta(".sheet")) === 0 && (await enSuSitio());
  await abrirTarea();
  await desdeElBorde(async () => {
    out.sigueAlDedo = await p.evaluate(() => /translateX\(2\d\dpx\)/.test(document.querySelector(".sheet").style.transform));
    await foto("tarea-a-medias");
  });
  out.tareaBorde = (await cuenta(".sheet")) === 0 && (await enSuSitio()) && (await limpio());
  await abrirTarea();
  await deslizar(6, 60);
  out.cortoSeQueda = (await cuenta(".sheet")) === 1 && (await limpio());
  await atras();
  out.tareaAtras = (await cuenta(".sheet")) === 0 && (await enSuSitio());

  // De una tarea a otra: se vuelve de una en una.
  await abrirTarea();
  await p.locator('.sheet [data-open="T-99"]').tap();
  await p.waitForFunction(() => document.querySelector(".sh-top").textContent.includes("T-99"));
  await p.locator(".sheet .sb-volver").tap();
  await dormir(500);
  out.apiladas = await p.evaluate(() => (document.querySelector(".sh-top") || {}).textContent?.includes("T-0") === true);
  await atras();
  out.apiladasFuera = (await cuenta(".sheet")) === 0;

  // Una conversación abierta desde el Feed vuelve al Feed, no a la lista de conversaciones.
  const abrirChat = async () => { await p.evaluate(() => window.BandejaExt.abrirSesion("s1")); await p.waitForSelector(".chat.con-hilo .c-volver"); await dormir(400); };
  await abrirChat();
  await foto("conversacion");
  await p.locator(".c-volver").tap();
  await dormir(600);
  out.chatFlecha = await enSuSitio();
  await abrirChat();
  await desdeElBorde();
  out.chatBorde = await enSuSitio();
  await abrirChat();
  await deslizar(80, 340);
  out.chatEnMedio = await enSuSitio();
  await foto("feed-de-vuelta");

  // La carta abierta: el borde la cierra sin contestarla; deslizarla a la izquierda sigue descartándola.
  const antes = await cuenta(".cj-post");
  const abrirCarta = async () => {
    await p.evaluate(() => window.SBCARTAS.abrir(document.querySelector(".cj-post").dataset.key));
    await p.waitForSelector(".cj-juego .cj-carta");
    await dormir(600);
  };
  const pos = () => p.locator(".cj-pos").innerText();
  await abrirCarta();
  await foto("carta");
  await desdeElBorde();
  out.cartaBorde = (await cuenta(".cj-juego")) === 0 && (await cuenta(".cj-post")) === antes;
  await abrirCarta();
  const cuantas = await pos();
  const k = await p.locator(".cj-juego .cj-carta").first().boundingBox();
  await deslizar(300, 40, k.y + k.height - 110); // en el pie: en el cuerpo, que se desplaza por dentro, el navegador se queda el gesto
  out.izquierdaDescarta = (await cuenta(".cj-juego")) === 1 && (await pos()) !== cuantas;
  await p.locator(".cj-juego .cj-x").tap();
  await dormir(600);
  out.cartaFlecha = (await cuenta(".cj-juego")) === 0 && (await vista()) === "cartas";

  // Ajustes, desde arriba: «‹» vuelve.
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.waitForSelector(".top .sb-volver");
  await foto("ajustes");
  await p.locator(".top .sb-volver").tap();
  await dormir(500);
  out.ajustes = (await vista()) === "cartas";

  // El visor de imágenes.
  await p.evaluate(() => window.SBV.abrir({ id: "d".repeat(32), clase: "imagen", titulo: "Boceto de ejemplo" }));
  await p.waitForSelector(".vis-full");
  await desdeElBorde();
  out.visor = (await cuenta(".vis-full")) === 0 && (await vista()) === "cartas";

  // Proyectos: lista, portada y puerta, de una en una.
  await p.locator('.bbar [data-view="objetivos"], .bbar [data-view="proyectos"]').first().tap({ timeout: 2000 }).catch(() => null);
  await p.evaluate(() => window.SBT.setView("proyectos"));
  await p.locator(".pr-nombre").first().tap();
  await p.waitForSelector(".pr-puertas");
  await foto("proyecto");
  const puerta = async () => { await p.locator('[data-puerta="trabajo"]').tap(); await p.waitForSelector(".pr-cab h2"); await dormir(300); };
  const enLista = async () => (await cuenta(".pr-bloque")) > 0;
  const enPortada = async () => (await cuenta(".pr-puertas")) === 1;
  await puerta();
  await foto("puerta");
  await atras();
  out.puertaAtras = await enPortada();
  await puerta();
  await desdeElBorde();
  out.puertaBorde = await enPortada();
  await puerta();
  await p.locator(".pr-volver").tap();
  await dormir(500);
  out.puertaFlecha = await enPortada();
  await desdeElBorde();
  out.portadaBorde = await enLista();

  // «Proyecto nuevo», por encima de todo: atrás lo cierra.
  await p.evaluate(() => window.SBPN.abrir());
  await p.waitForSelector(".pn");
  await desdeElBorde();
  out.proyectoNuevo = (await cuenta(".pn")) === 0 && (await enLista());

  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
