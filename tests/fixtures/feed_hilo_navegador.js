// El Feed como un hilo, en un navegador real: node feed_hilo_navegador.js <playwright> <url> <carpeta de capturas>
// Imprime en la última línea un JSON con lo medido. Datos inventados de test_web_feed_hilo_navegador.py.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], medidas: {} };

async function abrir(b, ancho, alto, idioma, tema) {
  const movil = ancho < 761;
  const ctx = await b.newContext({ viewport: { width: ancho, height: alto }, hasTouch: movil, isMobile: movil, deviceScaleFactor: 2, locale: idioma, colorScheme: tema, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  p.on("console", (m) => { if (m.type() === "error" && !/401/.test(m.text())) res.errores.push(m.text()); });
  await p.addInitScript(() => { window.__sbDeshacerMs = 8000; });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector(".cj-vista .cj-post", { timeout: 20000 });
  await p.evaluate(() => document.fonts.ready);
  await p.waitForFunction(() => [...document.querySelectorAll(".cj-vista img")].every((i) => i.complete), null, { timeout: 15000 }).catch(() => null);
  await p.waitForTimeout(400);
  return p;
}

const medir = () => {
  const posts = [...document.querySelectorAll(".cj-vista .cj-post")];
  const caja = (e) => e.getBoundingClientRect();
  const barra = document.querySelector(".bbar");
  const suelo = barra && barra.offsetParent !== null ? caja(barra).top : innerHeight;
  const vista = caja(document.querySelector(".cj-vista"));
  return {
    n: posts.length,
    // las respuestas de cada publicación acaban por encima de la barra
    respuestasALaVista: posts.map((p) => { const r = p.querySelector(".cj-op, .cj-r") && [...p.querySelectorAll(".cj-op, .cj-r:not(.cj-hoja *)")]; return !!r && r.every((x) => caja(x).bottom <= suelo + 0.5); }),
    // dónde empieza cada bloque, contado desde el borde de su publicación
    inicios: [...new Set(posts.flatMap((p) => [...p.querySelectorAll(".cj-post-quien b, .cj-post-titulo, .cj-post-texto, .cj-op:first-child, .cj-portadas")]
      .filter((x) => x.offsetParent !== null && !x.closest(".cj-post-fila > .cj-portadas, .carr")).map((x) => Math.round(caja(x).left - caja(p).left))))],
    logo: posts.map((p) => { const l = p.querySelector(".cj-marca"); return [Math.round(caja(l).left - caja(p).left), Math.round(caja(l).width)]; }),
    deLadoALado: posts.map((p) => [Math.round(caja(p).left - vista.left), Math.round(vista.right - caja(p).right)]),
    cortado: posts.flatMap((p) => [...p.querySelectorAll(".cj-post-titulo, .cj-op, .cj-op b, .cj-r, .cj-post-quien b")]
      .filter((x) => x.offsetParent !== null && (x.scrollWidth > x.clientWidth + 1 || caja(x).right > caja(p).right + 0.5)).map((x) => `${p.dataset.key} ${x.className}`)),
    desborde: document.documentElement.scrollWidth - innerWidth,
    toques: posts.flatMap((p) => [...p.querySelectorAll("button, a[href]")].filter((x) => x.offsetParent !== null && !x.closest(".cj-menu-l, .cj-post-texto")).map((x) => {
      const c = caja(x), mas = getComputedStyle(x, "::after"), extra = mas.content !== "none" && mas.position === "absolute" ? -2 * parseFloat(mas.top || 0) : 0;
      return [x.className || x.tagName, Math.round(c.height + extra)];
    }).filter(([, h]) => h < 44)),
    margenDerecho: Math.round(innerWidth - Math.max(...posts.map((p) => caja(p).right))),
  };
};

(async () => {
  const b = await chromium.launch();
  for (const [ancho, alto, idioma, tema] of [[375, 667, "es-ES", "light"], [375, 667, "es-ES", "dark"], [375, 667, "en-US", "light"], [1280, 800, "es-ES", "light"], [1280, 800, "en-US", "dark"]]) {
    const clave = `${ancho}-${idioma.slice(0, 2)}-${tema}`;
    const p = await abrir(b, ancho, alto, idioma, tema);
    res.medidas[clave] = await p.evaluate(medir);
    await p.screenshot({ path: `${OUT}/${clave}.png` });
    if (clave === "375-es-light") {
      // el resto del hilo (textos largos, cuatro opciones), con la publicación arriba
      await p.locator(".cj-post", { hasText: "catálogo" }).evaluate((e) => e.scrollIntoView({ block: "start" }));
      await p.waitForTimeout(400);
      await p.screenshot({ path: `${OUT}/${clave}-largo.png` });
      res.largo = await p.evaluate(medir);
      // comentar desde la publicación, y contestar y deshacer
      const marea = p.locator(".cj-post:not(.sale)", { hasText: "reservas" });
      await marea.scrollIntoViewIfNeeded();
      await marea.locator(".cj-comentar").click();
      res.hoja = await p.locator(".cj-hoja .c-form textarea").count();
      await p.click(".cj-hoja-x");
      await marea.locator(".cj-op").first().click();
      await marea.waitFor({ state: "detached" });
      res.contestada = true;
      await p.locator(".cj-feed-aviso .cj-deshacer").click();
      await marea.waitFor();
      res.deshecha = await marea.count();
    }
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
