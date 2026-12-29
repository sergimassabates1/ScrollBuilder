// El Feed como un hilo, en un navegador real: node feed_hilo_navegador.js <playwright> <url> <carpeta de capturas>
// Imprime en la última línea un JSON con lo medido. Datos inventados de test_web_feed_hilo_navegador.py.
const [, , PW, URL, OUT, IDIOMA] = process.argv; // el idioma lo pone la config del servidor, no el navegador
const { chromium } = require(PW);
const res = { errores: [], medidas: {} };

async function abrir(b, ancho, alto, tema) {
  const movil = ancho < 761;
  const ctx = await b.newContext({ viewport: { width: ancho, height: alto }, hasTouch: movil, isMobile: movil, deviceScaleFactor: 2, colorScheme: tema, serviceWorkers: "block" });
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
    hace: posts[0].querySelector(".cj-post-quien small").textContent,
    // cuánto más ancho es el hueco de la izquierda de la columna que el de la derecha
    descentrado: Math.round(Math.abs((caja(posts[0]).left - vista.left) - (vista.right - caja(posts[0]).right))),
    imagenes: posts.flatMap((p) => [...p.querySelectorAll(".cj-portada-abrir img")].map((img) => ({ ajuste: getComputedStyle(img).objectFit, carrusel: !!img.closest(".carr-pista") }))),
    parejas: posts.flatMap((p) => [...p.querySelectorAll(".cj-portadas.parejas .cj-portada")].map((f, i) => {
      const a = caja(f), o = caja(p.querySelectorAll(".cj-op")[i]), img = f.querySelector("img");
      return { desfase: Math.max(Math.abs(a.left - o.left), Math.abs(a.width - o.width)), suya: p.querySelectorAll(".cj-op b")[i].textContent === img.alt, alto: Math.round(a.height), vertical: img.naturalHeight > img.naturalWidth, ajuste: getComputedStyle(img).objectFit };
    })),
  };
};

// Lo que de verdad recibe el dedo en cada botón de la cabecera: cuántos px de alto y de ancho, por su centro, le llegan.
const toqueReal = (post) => post.evaluate((p) => [...p.querySelectorAll(".cj-post-cab button, .cj-post-cab a[href]")].filter((b) => b.offsetParent !== null && !b.closest(".cj-menu-l") && !b.disabled).map((b) => {
  const r = b.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  const suyo = (x, y) => { const e = document.elementFromPoint(x, y); return !!e && b.contains(e); };
  let alto = 0, ancho = 0;
  for (let d = -29.5; d < 30; d += 1) { if (suyo(cx, cy + d)) alto += 1; if (suyo(cx + d, cy)) ancho += 1; }
  return { b: b.className, alto, ancho };
}));

// Cuánto se aparta el centro de la hoja «Comentar» (y el del aviso de «Deshacer») del centro de la publicación.
async function hojaCentrada(p, post) {
  const centro = (l) => l.evaluate((e) => { const r = e.getBoundingClientRect(); return r.left + r.width / 2; });
  await post.locator(".cj-comentar").click();
  const c = await centro(post), hoja = await centro(p.locator(".cj-hoja"));
  await p.click(".cj-hoja-x");
  return Math.round(Math.abs(hoja - c));
}

(async () => {
  const b = await chromium.launch();
  const casos = IDIOMA === "en" ? [[375, 667, "light"], [1280, 800, "dark"]] : [[375, 667, "light"], [375, 667, "dark"], [1280, 800, "light"]];
  for (const [ancho, alto, tema] of casos) {
    const clave = `${ancho}-${IDIOMA}-${tema}`;
    const p = await abrir(b, ancho, alto, tema);
    res.medidas[clave] = await p.evaluate(medir);
    await p.screenshot({ path: `${OUT}/${clave}.png` });
    if (clave === "375-es-light") {
      const post = (texto) => p.locator(".cj-post:not(.sale)", { hasText: texto });
      // primera publicación, sin mover nada; miniatura y una pregunta de una consulta, con la cabecera a media pantalla
      res.toques = { primera: await toqueReal(p.locator(".cj-post").first()) };
      for (const [nombre, texto] of [["miniatura", "cartel"], ["parte", "¿De qué color va el toldo?"]]) {
        await post(texto).evaluate((e) => { e.scrollIntoView({ block: "start" }); document.querySelector("#content").scrollTop -= 120; });
        await p.waitForTimeout(400);
        res.toques[nombre] = await toqueReal(post(texto));
        await p.screenshot({ path: `${OUT}/${clave}-${nombre}.png` });
      }
      // el resto del hilo (textos largos, cuatro opciones), con la publicación arriba
      await post("catálogo").evaluate((e) => e.scrollIntoView({ block: "start" }));
      await p.waitForTimeout(400);
      await p.screenshot({ path: `${OUT}/${clave}-largo.png` });
      res.largo = await p.evaluate(medir);
      // comentar desde la publicación, y contestar y deshacer
      const marea = post("reservas");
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
    if (clave === "1280-es-light") {
      // a 1050 px, sola y con un panel al lado que le quita 336 px a la vista (como el de «Tus proyectos»)
      await p.setViewportSize({ width: 1050, height: 800 });
      const marea = p.locator(".cj-post", { hasText: "reservas" });
      res.hojaSola = await hojaCentrada(p, marea);
      await p.addStyleTag({ content: "#content .cj-vista{padding-right:336px}" });
      await p.waitForTimeout(300);
      res.hojaConPanel = await hojaCentrada(p, marea);
      await marea.locator(".cj-op").first().click();
      await p.locator(".cj-feed-aviso").waitFor();
      res.avisoConPanel = await p.evaluate(() => {
        const c = (s) => { const r = document.querySelector(s).getBoundingClientRect(); return r.left + r.width / 2; };
        return Math.round(Math.abs(c(".cj-feed-aviso") - c(".cj-feed")));
      });
      await p.locator(".cj-feed-aviso .cj-deshacer").click();
    }
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
