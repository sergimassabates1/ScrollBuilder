// Salir del Feed sin perder el sitio: node feed_salida_navegador.js <playwright> <url> <carpeta de capturas> [roce]
// Imprime en la última línea un JSON con los desvíos en px. Datos ficticios de test_web_feed_salida_navegador.py.
const [, , PW, URL, OUT, CASO] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };
const POST = ".cj-post:not(.sale)";

(async () => {
  const b = await chromium.launch();
  // un dispositivo nuevo, con su sesión; `ms` es la ventana de «Deshacer» (larga: nada se envía)
  const abrir = async (opciones = {}, ms = 60000) => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block", colorScheme: "dark", ...opciones });
    const p = await ctx.newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.addInitScript((x) => { window.__sbDeshacerMs = x; }, ms);
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector(POST, { timeout: 15000 });
    await p.waitForTimeout(600);
    return p;
  };
  const top = (p, i) => p.locator(POST).nth(i).evaluate((e) => e.getBoundingClientRect().top);
  const barra = (p) => p.$eval(".cj.modo-feed .cj-cab", (e) => e.getBoundingClientRect().bottom);
  // baja hasta que el post `i` queda `dentro` px por encima de la barra
  const bajar = async (p, i, dentro = 0) => {
    const d = (await top(p, i)) - (await barra(p)) + dentro;
    await p.$eval("#content", (c, y) => { c.scrollTop += y; }, d);
    await p.waitForTimeout(300);
  };
  const contestar = (p, i) => p.locator(POST).nth(i).locator(".cj-resp .cj-op").first().click();
  const restos = (p) => p.locator(".cj-post.sale, .cj-implo").count();

  // lista larga, se contesta la antepenúltima y el scroll se mueve 1 px con lo de abajo aún subiendo
  if (CASO === "roce") {
    const p = await abrir();
    await bajar(p, 9);
    await bajar(p, 9); // los de encima se miden al pasar: a la segunda queda justo bajo la barra
    const antes = await top(p, 9);
    await p.evaluate(async () => {
      document.querySelectorAll(".cj-post")[9].querySelector(".cj-resp .cj-op").click();
      await new Promise((r) => setTimeout(r, 110));
      document.querySelector("#content").scrollTop -= 1;
    });
    await p.waitForTimeout(800);
    res.roce = (await top(p, 9)) - antes - 1;
    await b.close();
    console.log(JSON.stringify(res));
    return;
  }

  // con animación: la tercera acaba donde estaba la segunda; y «Deshacer» la devuelve
  let p = await abrir();
  await bajar(p, 1);
  let antes = await top(p, 1);
  await p.screenshot({ path: `${OUT}/salida-antes.png` });
  await contestar(p, 1);
  res.normal = { efecto: await restos(p) };
  await p.waitForTimeout(800);
  res.normal.siguiente = (await top(p, 1)) - antes;
  await p.screenshot({ path: `${OUT}/salida-final.png` });
  const alto = await p.locator(POST).nth(1).evaluate((e) => e.offsetHeight);
  await p.locator(".cj-feed-aviso .cj-deshacer").click();
  await p.waitForTimeout(600);
  res.deshecho = { carta: (await top(p, 1)) - antes, siguiente: (await top(p, 2)) - antes - alto };
  // «Deshacer» con la salida a medias: vuelve entera, una sola vez y sin restos
  const clave = await p.locator(POST).nth(1).getAttribute("data-key");
  await contestar(p, 1);
  await p.waitForTimeout(100);
  await p.locator(".cj-feed-aviso .cj-deshacer").click();
  await p.waitForTimeout(100);
  res.a_medias = { restos: await restos(p), desvio: Math.round((await top(p, 1)) - antes), copias: await p.locator(`.cj-post[data-key="${clave}"]`).count() };
  await p.context().close();

  // movimiento reducido: sin nada animado y en el mismo sitio
  p = await abrir({ reducedMotion: "reduce" });
  await bajar(p, 1);
  antes = await top(p, 1);
  await contestar(p, 1);
  res.quieto = { restos: await restos(p) };
  await p.waitForTimeout(400);
  res.quieto.siguiente = (await top(p, 1)) - antes;
  await p.context().close();

  // bajado dentro de la segunda: la tercera empieza bajo la barra; y otra respuesta seguida, con la primera aún saliendo
  p = await abrir();
  await bajar(p, 1, 120);
  await contestar(p, 1);
  await p.waitForTimeout(390); // lo que dura el bloqueo del doble toque
  await p.locator(POST).nth(1).locator(".cj-resp .cj-op").first().dispatchEvent("click");
  await p.waitForTimeout(800);
  res.dos = (await top(p, 1)) - (await barra(p));
  await p.context().close();
  p = await abrir();
  await bajar(p, 1, 120);
  await contestar(p, 1);
  await p.waitForTimeout(800);
  res.dentro = (await top(p, 1)) - (await barra(p));
  await p.context().close();

  // otro dispositivo aparta la primera mientras aquí se lee la segunda
  p = await abrir();
  await bajar(p, 1);
  antes = await top(p, 1);
  const otro = await abrir({}, 200);
  const primera = await otro.locator(POST).first().getAttribute("data-key");
  await otro.locator(POST).first().locator(".cj-menu-b").click();
  await otro.locator(POST).first().locator(".cj-bar-b", { hasText: "Más tarde" }).click();
  await otro.locator(".cj-hoja .cj-horas button").first().click();
  for (let n = 0; n < 40 && (await p.locator(`.cj-post[data-key="${primera}"]`).count()); n++) { // sin esperar al sondeo
    await p.waitForTimeout(250);
    await p.evaluate(() => window.BandejaExt.cargarBandeja());
  }
  await p.waitForTimeout(300);
  res.fuera = (await top(p, 0)) - antes;
  await otro.context().close();
  // hasta la última: sale el texto de vacío
  while (await p.locator(POST).count()) {
    await contestar(p, 0);
    res.ultima = await restos(p); // también la última sale con su efecto
    await p.waitForTimeout(500);
  }
  res.vacio = await p.locator(".cj-feed-vacio").count();
  await p.screenshot({ path: `${OUT}/salida-vacio.png` });
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
