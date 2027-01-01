// Comentar objetivos: node feed_objetivos_comentar_navegador.js <playwright> <url> <carpeta>. Última línea: JSON. Datos ficticios.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2, colorScheme: "dark", serviceWorkers: "block" })).newPage();
  const res = { errores: [], mensajes: [] };
  p.on("pageerror", (e) => res.errores.push(e.message));
  p.on("request", (r) => { if (r.method() === "POST" && /\/mensaje/.test(r.url())) res.mensajes.push(r.postDataJSON()); });
  await p.addInitScript(() => { window.__sbDeshacerMs = 700; });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector(".cj-post .pz-metas", { timeout: 15000 });
  await p.evaluate(() => document.fonts.ready);
  const post = p.locator('.cj-post:has(.pz-metas)').first();
  const fila = (raiz, t) => raiz.locator(".pz-meta", { hasText: t });
  await post.locator(".pz-mas[data-mas=metas]").click();
  await post.screenshot({ path: `${OUT}/comentar-1-plegados.png` });
  // ¿Alguna tarjeta se mete en la siguiente? Cada una a la vista: fuera de la pantalla no está pintada y mide su hueco
  // estimado. Se vuelve donde se estaba.
  const solapan = () => p.evaluate(async () => {
    const pinta = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
    const posts = [...document.querySelectorAll(".cj-post")];
    let marco = posts[0].parentElement;
    while (marco && marco.scrollHeight <= marco.clientHeight + 1) marco = marco.parentElement;
    const donde = marco ? marco.scrollTop : 0;
    let alguna = false;
    for (const x of posts) { x.scrollIntoView({ block: "start" }); await pinta(); alguna = alguna || x.scrollHeight > x.clientHeight + 1; }
    if (marco) marco.scrollTop = donde;
    await pinta();
    return alguna;
  });
  res.solapa_abierta = await solapan();
  const ventas = fila(post, "Primeras ventas");
  await ventas.locator(".pz-meta-b").click();
  res.detalle = await ventas.locator(".pz-tabla").innerText();
  res.pie_vacio = await post.locator(".pz-notas-pie").isVisible();
  await post.screenshot({ path: `${OUT}/comentar-2-desplegado.png` });
  await ventas.locator(".pz-nota").fill("Mejor 5 ventas\nque 10");
  // mientras se escribe llega un dato nuevo: el cuadro sigue siendo el mismo, con su foco
  await ventas.locator(".pz-nota").evaluate((x) => { x.dataset.mismo = "1"; });
  await p.evaluate(() => window.SBN.recargarBandeja());
  res.foco = await p.evaluate(() => document.activeElement.dataset.mismo === "1");
  await ventas.locator(".pz-meta-b").click();
  res.comentado = await ventas.locator(".pz-comentado").isVisible();
  res.boton = await post.locator(".pz-enviar").textContent();
  await post.screenshot({ path: `${OUT}/comentar-3-comentado.png` });
  res.desborda = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  await p.emulateMedia({ colorScheme: "light" });
  await post.screenshot({ path: `${OUT}/comentar-4-claro.png` });
  await p.emulateMedia({ colorScheme: "dark" });
  const espera = () => p.waitForResponse((r) => /\/mensaje/.test(r.url()), { timeout: 20000 });
  let r;
  await p.waitForTimeout(500);
  // nada de la tarjeta queda debajo de la siguiente
  res.solapa = await solapan();
  r = espera();
  await post.locator(".cj-op").first().click({ timeout: 6000 });
  await p.waitForTimeout(600);
  await p.screenshot({ path: `${OUT}/comentar-6-tras.png` });
  await r; // el Feed deja unos segundos para deshacer
  // un aviso: apartarlo no tira lo comentado, y «Comentar» lo lleva junto
  const nota = p.locator('.cj-post[data-tipo="demostracion"]').first();
  await fila(nota, "Publicar la web").locator(".pz-meta-b").click();
  await fila(nota, "Publicar la web").locator(".pz-nota").fill("Del aviso");
  await nota.locator(".cj-menu-b").click();
  await nota.locator('[data-resp="nomeimporta"], .cj-menu-l .cj-bar-b:has-text("Descartar")').locator("visible=true").first().click();
  await p.waitForTimeout(600);
  res.aviso_sigue = await nota.isVisible();
  await nota.locator(".cj-comentar").click();
  await p.locator(".cj-hoja .cj-ta").fill("En general, bien");
  r = espera();
  await p.locator(".cj-hoja .c-enviar").click();
  await r;
  for (const [sid, k] of [["s2", 1], ["s3", 2]]) {
    await p.evaluate((s) => window.BandejaExt.abrirSesion(s), sid);
    const q = p.locator(".turno .pq-post").first();
    await q.locator(".pz-metas").waitFor();
    await fila(q, "Publicar la web").locator(".pz-meta-b").click();
    await fila(q, "Publicar la web").locator(".pz-nota").fill(`Comentario ${k}`);
    if (k === 1) await q.screenshot({ path: `${OUT}/comentar-5-chat.png` });
    r = espera();
    if (k === 1) await q.locator(".pz-enviar").click();
    else { await q.locator(".pq-op").first().click(); await q.locator(".pq-acts .btn.pri").click(); }
    await r;
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
