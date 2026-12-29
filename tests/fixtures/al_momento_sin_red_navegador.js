// «Proyectos» cuando la respuesta no llega a salir: node al_momento_sin_red_navegador.js <playwright> <url> <capturas> <ancho> <alto>.
// Última línea: JSON. Datos inventados.
const [, , PW, URL, OUT, ANCHO, ALTO] = process.argv;
const { chromium } = require(PW);
const DESHACER = 6000;
const CON_MARGEN = DESHACER + 6000; // lo que dura «Deshacer» y lo que tarda en saberse que el envío no salió

(async () => {
  const b = await chromium.launch();
  const res = { errores: [], tiempos: {}, fallos: [], pendientes: [] };
  const movil = Number(ANCHO) < 1000;
  const contexto = async () => {
    const c = await b.newContext({ viewport: { width: Number(ANCHO), height: Number(ALTO) }, isMobile: movil, hasTouch: movil, serviceWorkers: "block" });
    await c.addInitScript((ms) => { window.__sbDeshacerMs = ms; window.__fetch = window.fetch; }, DESHACER);
    return c;
  };
  const abrir = async (c, acceder) => {
    const p = await c.newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    if (acceder) {
      await p.fill("input[name=usuario]", "ana");
      await p.fill("input[name=password]", "una-contraseña-larga");
      await p.click("button[type=submit]");
    }
    await p.waitForSelector("html[data-sb-listo]", { timeout: 20000 });
    return p;
  };
  const irA = (p, vista) => p.evaluate((v) => window.BandejaExt.irA(v), vista);
  const enProyectos = async (c) => { const p = await abrir(c); await irA(p, "proyectos"); await p.waitForSelector(".pr-bloque"); return p; };
  const dice = (p, id = "olivar") => p.evaluate((s) => document.querySelector(`.pr-bloque[data-proyecto="${s}"]`).textContent, id);
  const parado = (t) => t.includes("Parado hasta que contestes");
  const pendientes = (p) => p.evaluate(async () => (await window.__fetch("/api/proyectos-estado").then((r) => r.json())).proyectos.find((x) => x.id === "olivar").esperan.length);
  const mide = async (nombre, p, quiere, tope) => {
    const t0 = Date.now();
    while (parado(await dice(p)) !== quiere && Date.now() - t0 < tope) await p.waitForTimeout(100);
    res.tiempos[nombre] = Date.now() - t0;
    if (parado(await dice(p)) !== quiere) res.fallos.push(nombre);
  };
  const cortar = (p) => p.evaluate(() => { window.fetch = () => Promise.reject(new TypeError("sin red")); });
  const volver = (p) => p.evaluate(() => { window.fetch = window.__fetch; window.dispatchEvent(new Event("online")); });
  const contestar = (p) => p.locator('.cj-post[data-key^="c:"]:not(.sale) .cj-op').first().click();

  // --- contestar, perder la red y cerrar la página ---
  let c = await contexto();
  let feed = await abrir(c, true);
  await irA(feed, "cartas");
  let otra = await enProyectos(c);
  await feed.bringToFront();
  await contestar(feed);
  await mide("contestada", otra, false, 2000);
  await cortar(feed);
  await feed.goto("about:blank");
  await mide("cerrada sin red", otra, true, 2000);
  res.pendientes.push(await pendientes(otra));
  await c.close();

  // --- contestar y quedarse sin red antes de que salga; después vuelve ---
  c = await contexto();
  feed = await abrir(c, true);
  await irA(feed, "cartas");
  otra = await enProyectos(c);
  await feed.bringToFront();
  await contestar(feed);
  await cortar(feed);
  await irA(feed, "proyectos");
  await mide("sin red, esta pestaña", feed, true, CON_MARGEN);
  await mide("sin red, la otra", otra, true, 2000);
  res.pendientes.push(await pendientes(otra));
  await feed.screenshot({ path: `${OUT}/sin-red-${ANCHO}.png` });
  await volver(feed);
  await mide("vuelve la red, esta pestaña", feed, false, 15000);
  await mide("vuelve la red, la otra", otra, false, 15000);
  res.pendientes.push(await pendientes(otra));

  // --- lo que dice otra pestaña, contra el servidor ---
  const claves = (id) => otra.evaluate(async (s) => (await window.BandejaExt.api("/api/proyectos-estado")).proyectos.find((x) => x.id === s).esperan.map((e) => e.clave), id);
  const fantasma = (lista) => feed.evaluate((l) => new BroadcastChannel("sb-feed").postMessage({ de: "fantasma", pend: Object.fromEntries(l.map((k) => [k, "resuelta"])) }), lista);
  const diez = await claves("marea");
  await fantasma(diez);
  await otra.waitForTimeout(500);
  res.diez_contestadas = diez.length === 10 && parado(await dice(otra, "marea"));
  await fantasma(await claves("nido"));
  await otra.waitForTimeout(500);
  if (parado(await dice(otra, "nido"))) res.fallos.push("la otra pestaña no hace caso");
  // Desaparece sin despedirse: pasado lo que dura «Deshacer», manda el servidor.
  const t0 = Date.now();
  while (!parado(await dice(otra, "nido")) && Date.now() - t0 < CON_MARGEN) await otra.waitForTimeout(100);
  res.tiempos["sin despedirse"] = Date.now() - t0;
  if (!parado(await dice(otra, "nido"))) res.fallos.push("sin despedirse");

  console.log(JSON.stringify(res));
  await b.close();
})();
