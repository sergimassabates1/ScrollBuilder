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

  // Con dos pestañas: la primera contesta en el Feed y la segunda mira «Proyectos».
  const dos = async () => {
    const c = await contexto();
    const feed = await abrir(c, true);
    await irA(feed, "cartas");
    const otra = await enProyectos(c);
    await feed.bringToFront();
    return { c, feed, otra };
  };

  // --- contestar, perder la red (las dos), cerrar la que contestó y volver la red a los 20 s ---
  let { c, feed, otra } = await dos();
  await contestar(feed);
  await cortar(feed);
  await cortar(otra);
  await feed.goto("about:blank");
  res.nunca_avanza = true;
  const vigila = async (ms) => {
    for (const fin = Date.now() + ms; Date.now() < fin; await otra.waitForTimeout(200)) if (!parado(await dice(otra))) res.nunca_avanza = false;
  };
  await vigila(20000);
  await volver(otra);
  await vigila(8000);
  res.pendientes.push(await pendientes(otra));
  await c.close();

  // --- contestar y quedarse sin red antes de que salga; vuelve, pero «Proyectos» aún no se puede leer ---
  ({ c, feed, otra } = await dos());
  await contestar(feed);
  await cortar(feed);
  await cortar(otra);
  await irA(feed, "proyectos");
  await mide("sin red, la que contesta", feed, true, CON_MARGEN);
  if (!parado(await dice(otra))) res.fallos.push("sin red, la otra");
  res.pendientes.push(await pendientes(otra));
  await feed.screenshot({ path: `${OUT}/sin-red-${ANCHO}.png` });
  await feed.evaluate(() => {
    window.fetch = (ruta, o) => (String(ruta).includes("/api/proyectos-estado") ? Promise.reject(new TypeError("sin red")) : window.__fetch(ruta, o));
    window.dispatchEvent(new Event("online"));
  });
  for (const fin = Date.now() + 20000; (await pendientes(otra)) && Date.now() < fin; ) await otra.waitForTimeout(200);
  res.pendientes.push(await pendientes(otra));
  await feed.waitForTimeout(1500);
  if (!parado(await dice(feed))) res.fallos.push("enviada sin poder leerlo"); // sin confirmarlo, no se da por hecho
  await volver(feed);
  await volver(otra);
  await mide("al poder leer, la que contesta", feed, false, 2000);
  await mide("al salir, la otra", otra, false, 15000);

  // --- más esperas que las que viajan en la lista ---
  res.diez_contestadas = await otra.evaluate(async () => {
    const marea = async () => (await window.BandejaExt.api("/api/proyectos-estado")).proyectos.find((x) => x.id === "marea");
    const diez = (await marea()).esperan.map((e) => e.clave);
    window.dispatchEvent(new CustomEvent("sb:feed-pendientes", { detail: Object.fromEntries(diez.map((k) => [k, "resuelta"])) }));
    return diez.length === 10 && document.querySelector('.pr-bloque[data-proyecto="marea"]').textContent.includes("Parado hasta que contestes");
  });

  console.log(JSON.stringify(res));
  await b.close();
})();
