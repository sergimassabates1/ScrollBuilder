// Los botones reales del Feed que abren una conversación, lo escrito a medias y recargar (móvil).
// Uso: node volver_feed_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas.js");
const base = process.argv[3];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const cdp = await ctx.newCDPSession(p);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.addInitScript(() => { if (location.protocol.startsWith("http")) localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  const listo = () => p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await listo();
  const out = {};
  const toque = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
  const gesto = async () => {
    await toque("touchStart", 6, 420);
    for (let i = 1; i <= 8; i++) { await toque("touchMove", 6 + 37 * i, 420); await dormir(30); }
    await toque("touchEnd");
    await dormir(800);
  };
  const atras = async () => { await p.goBack(); await dormir(600); };
  const cuenta = (sel) => p.locator(sel).count();
  const vista = () => p.evaluate(() => window.SBT && window.SBT.vista());
  const enElFeed = async () => p.url().startsWith(base) && (await vista()) === "cartas" && (await cuenta(".chat.con-hilo")) === 0;
  const post = (texto) => p.locator(".cj-post", { hasText: texto }).first();
  // Cada botón, con la página recién abierta en el Feed: detrás no hay ninguna entrada de la app.
  const desdeCero = async () => {
    await p.goto("about:blank");
    await p.goto(base);
    await listo();
    await p.evaluate(() => window.SBT.setView("cartas", { reemplazar: true }));
    await p.waitForSelector(".cj-post");
    await dormir(400);
  };
  const enChat = () => p.waitForSelector(".chat.con-hilo .c-componer");
  const vuelve = async () => { await dormir(400); await atras(); return enElFeed(); };

  for (const [clave, texto] of [["menuSinConversacion", "¿Pregunta 0?"], ["menuConConversacion", "¿Pregunta 1?"], ["menuConsulta", "¿Abro ya las reservas?"]]) {
    await desdeCero();
    await post(texto).locator(".cj-menu-post .cj-menu-b").tap();
    await post(texto).locator(".cj-ir-conv").tap();
    await enChat();
    out[clave] = await vuelve();
  }
  const carta = async (texto) => {
    await p.evaluate((k) => window.SBCARTAS.abrir(k), await post(texto).getAttribute("data-key"));
    await p.waitForSelector(".cj-juego .cj-carta");
    await dormir(600);
  };
  for (const [clave, texto] of [["cartaSinConversacion", "¿Pregunta 0?"], ["cartaConConversacion", "¿Pregunta 1?"]]) {
    await desdeCero();
    await carta(texto);
    await p.locator(".cj-juego .cj-conv").tap();
    await enChat();
    out[clave] = await vuelve();
  }
  // Lo que ofrece una extensión (`BandejaExt.hablarDe`), pulsado desde el Feed.
  await desdeCero();
  await p.evaluate(() => window.BandejaExt.hablarDe({ campo: "cosa", id: "c1", scope: "p0", titulo: "Cosa" }));
  await enChat();
  out.extension = await vuelve();

  // «Comentar» a medias en una carta: el gesto no la cierra, y atrás del sistema no tira lo escrito.
  await desdeCero();
  await carta("¿Pregunta 0?");
  await p.locator(".cj-juego .cj-comentar").tap();
  await p.locator(".cj-hoja textarea").fill("a medio escribir");
  await gesto();
  out.gestoNoTiraComentario = (await cuenta(".cj-hoja")) === 1 && (await p.locator(".cj-hoja textarea").inputValue()) === "a medio escribir";
  await atras();
  out.atrasCierraCarta = (await cuenta(".cj-juego")) === 0;
  await carta("¿Pregunta 0?");
  await p.locator(".cj-juego .cj-comentar").tap();
  out.comentarioSigue = (await p.locator(".cj-hoja textarea").inputValue()) === "a medio escribir";

  // La descripción a medias de una ficha.
  await desdeCero();
  const ficha = async () => { await p.evaluate(() => window.BandejaExt.abrirTarea("T-9")); await p.waitForSelector(".sheet"); };
  await ficha();
  await p.locator('.sheet [data-act="tdesc"]').tap();
  await p.fill("#ed-desc", "Nueva, a medias");
  await gesto();
  out.gestoNoTiraDescripcion = (await cuenta("#ed-desc")) === 1;
  await atras();
  out.atrasCierraFicha = (await cuenta(".sheet")) === 0;
  await ficha();
  out.descripcionSigue = (await p.locator("#ed-desc").inputValue()) === "Nueva, a medias";
  await p.locator('.sheet [data-act="tdescno"]').tap();
  await gesto();
  out.sinNadaAMediasCierra = (await cuenta(".sheet")) === 0;

  // La hoja «Conectar una red»: atrás y el gesto la cierran.
  if (!(await p.evaluate(() => !!window.SBRedes))) await p.addScriptTag({ url: "/ext/integraciones/redes.js" });
  const red = async () => { await p.evaluate(() => { window.SBRedes.conectar("x"); }); await p.waitForSelector(".rd-hoja"); await dormir(300); };
  await red();
  await atras();
  out.redAtras = (await cuenta(".rd-hoja")) === 0 && (await enElFeed());
  await red();
  await gesto();
  out.redGesto = (await cuenta(".rd-hoja")) === 0 && (await enElFeed());

  // Desde «Publicar», «Conectar» y «Conectar otra vez» cambian de hoja: la nueva se queda, y atrás la cierra.
  const json = (status, body) => (r) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  const publicar = () => p.evaluate(() => { window.SBRedes.publicar("x", { red: "x", cuenta: "1", texto: "Hola", ref: "r" }, ""); });
  const pasaAConectar = async (boton) => {
    await dormir(300);
    await p.locator(".rd-hoja").getByRole("button", { name: boton, exact: true }).tap();
    await dormir(900); // un atrás tardío llegaría en este rato
    const sigue = (await cuenta(".rd-hoja")) === 1 && (await cuenta('.rd-hoja[aria-label="Conectar una red"]')) === 1;
    await atras();
    return sigue && (await cuenta(".rd-hoja")) === 0 && (await enElFeed());
  };
  await p.route("**/api/plugins/x/redes/preparar**", json(409, { error: "reconectar", detail: "Ha caducado." }));
  await publicar();
  out.publicarConectar = await pasaAConectar("Conectar");
  await quitar(p, "**/api/plugins/x/redes/preparar**");
  await p.route("**/api/plugins/x/redes/preparar**", json(200, { nombre: "X", usuario: "@ejemplo", texto: "Hola", avisos: [], huella: "h" }));
  await p.route("**/api/plugins/x/redes/publicar**", json(200, { id: "e", estado: "fallido", error: "reconectar", motivo: "Ha caducado." }));
  await publicar();
  await p.locator(".rd-hoja").getByRole("button", { name: "Publicar ahora" }).and(p.locator(":enabled")).tap();
  out.publicarConectarOtraVez = await pasaAConectar("Conectar otra vez");

  // Soltar una capa y abrir otra al momento: el atrás pendiente no se lleva la nueva.
  out.capaTrasSoltar = await p.evaluate(async () => {
    let cerrada = false;
    window.SBVolver.capa(() => {}).soltar();
    const c = window.SBVolver.capa(() => { cerrada = true; });
    await new Promise((ok) => setTimeout(ok, 800));
    const bien = !cerrada && !!history.state.sbCapa;
    await c.soltar();
    return bien;
  });

  // Recargar dentro de un proyecto: se vuelve a la puerta, y de ahí de una en una.
  await p.evaluate(() => window.SBT.setView("proyectos"));
  await p.locator(".pr-nombre").first().tap();
  await p.locator('[data-puerta="trabajo"]').tap();
  await p.waitForSelector(".pr-cab h2");
  await dormir(400);
  await p.reload();
  await listo();
  await p.waitForSelector(".pr-cab h2");
  await dormir(600);
  await atras();
  out.recargaPortada = (await cuenta(".pr-puertas")) === 1;
  await atras();
  out.recargaLista = (await cuenta(".pr-bloque")) > 0;
  await atras();
  out.recargaFeed = await enElFeed();

  // «Proyecto nuevo» recargado: un solo atrás lo cierra, y el siguiente ya va a lo de antes.
  await p.evaluate(() => window.SBT.setView("proyectos"));
  await p.evaluate(() => window.SBPN.abrir());
  await p.waitForSelector(".pn");
  await p.reload();
  await listo();
  await p.waitForSelector(".pn");
  await dormir(600);
  await atras();
  out.nuevoCierra = (await cuenta(".pn")) === 0 && (await vista()) === "proyectos";
  await atras();
  out.nuevoSinEntradaSobrante = await enElFeed();

  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
