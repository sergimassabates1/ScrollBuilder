// La barra sencilla y el micrófono. Uso: node barra_simple_navegador.js <playwright> <url> <carpeta> <es|en>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma] = [process.argv[3], process.argv[4], process.argv[5]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const entrar = async (opciones) => {
    const p = await (await b.newContext(opciones)).newPage();
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector(".cj-post", { timeout: 15000 });
    await dormir(800);
    return p;
  };
  const foto = (p, n) => p.screenshot({ path: `${carpeta}/${n}-${idioma}.png` });
  const p = await entrar({ viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true });
  const barra = () => p.$$eval(".bbar .bb-t", (l) => l.map((x) => x.textContent));
  const estado = async () => ({ barra: await barra(), mic: (await p.locator(".bb-mic").count()) > 0, oferta: await p.locator(".sb-oferta").count() });
  out.antes = await estado();
  const antes = await entrar({ viewport: { width: 1280, height: 800 } });
  out.oferta_pc = await antes.locator(".sb-oferta").textContent();
  await foto(antes, "1280-oferta");
  await foto(p, "375-oferta");
  out.icono = await p.locator(".sb-oferta-barra i svg").isVisible();
  await p.click(".sb-oferta .btn.pri");
  await p.waitForSelector(".bb-mic");
  await p.reload();
  await p.waitForSelector(".bb-mic");
  await p.waitForSelector(".cj-post");
  await dormir(800);
  out.probada = await estado();
  await foto(p, "375-feed");

  const vistas = await p.evaluate(() => window.SBN.vistasExt());
  const ids = vistas.filter((v) => !v.interna && v.id !== "objetivos-cartas" && v.id !== "objetivos") /* con «Proyectos», «Objetivos» no sale en «Más»: es lo mismo */.map((v) => v.id).concat(["chat", "directo", "todas", "ajustes"]);
  const faltan = async (nombre) => {
    const barraIds = await p.$$eval(".bbar [data-view]", (l) => l.map((x) => x.dataset.view));
    await p.click('.bbar [data-act="mas"]');
    await p.waitForSelector("#mas-host .mas-fila");
    await dormir(300);
    if (nombre) await foto(p, nombre);
    const mas = await p.$$eval("#mas-host .mas-fila[data-view]", (l) => l.map((x) => x.dataset.view));
    return ids.filter((i) => !barraIds.includes(i) && !mas.includes(i));
  };
  out.faltan_sencilla = await faltan("375-mas");
  await p.click('#mas-host [data-act="barradirecto"]');
  await p.waitForSelector('.bbar [data-view="directo"]');
  out.de_siempre = await barra();
  await p.click('#mas-host .mas-x');
  await dormir(400);
  out.faltan_de_siempre = await faltan();
  await p.click('#mas-host [data-act="barradirecto"]');
  await p.waitForSelector(".bb-mic", { state: "attached" });
  await p.click('#mas-host .mas-x');
  await dormir(600);

  const tapa = () => p.evaluate(() => {
    const c = document.querySelector("#content").getBoundingClientRect(), m = document.querySelector(".bb-mic").getBoundingClientRect();
    const l = document.querySelector(".mic-linea"), r = l && l.getClientRects().length ? l.getBoundingClientRect() : null;
    return c.bottom > m.top + 0.5 || !!(r && c.bottom > r.top + 0.5);
  });
  out.tapa = {};
  for (const [w, h] of [[390, 844], [375, 667]]) {
    await p.setViewportSize({ width: w, height: h });
    await dormir(500);
    out.tapa[`${w}x${h}`] = await tapa();
    await foto(p, `${w}-barra`);
  }
  await p.click(".bb-mic");
  await p.waitForSelector(".mic-hoja .chip");
  /* Con el teclado y sin voz (instalación nueva), «Enviar» es del tamaño del dedo y no toca «Activar». */
  await p.waitForSelector(".mic-sinvoz", { state: "visible" });
  out.enviar = [];
  for (const [w, h] of [[375, 667], [390, 844]]) {
    await p.setViewportSize({ width: w, height: h });
    await p.evaluate(() => document.documentElement.classList.add("teclado"));
    await dormir(200);
    out.enviar.push(await p.evaluate(() => {
      const e = document.querySelector(".mic-enviar").getBoundingClientRect(), a = document.querySelector(".mic-sinvoz .btn").getBoundingClientRect();
      return { alto: e.height, hueco: e.top - a.bottom };
    }));
    await foto(p, `${w}-teclado`);
    await p.evaluate(() => document.documentElement.classList.remove("teclado"));
  }
  await p.setViewportSize({ width: 375, height: 667 });
  const quien = () => p.locator(".mic-a").textContent();
  out.pides = [await quien()];
  out.chips = await p.locator(".mic-hoja .chip").allTextContents();
  await p.locator(".mic-hoja .chip", { hasText: "Guardería Sol" }).click();
  out.pides.push(await quien());
  await p.fill(".mic-hoja textarea", "Prepara el recibo de enero");
  await p.locator(".mic-hoja textarea").blur();
  await dormir(400);
  await foto(p, "375-microfono");
  await p.click(".bb-mic");
  await p.waitForSelector(".mic-linea", { state: "visible" });
  await dormir(500);
  out.tapa.con_linea = await tapa();
  await foto(p, "375-enviado");

  const hayPunto = () => p.locator('.bbar [data-view="proyectos"] .cnt-punto').count().then((n) => n > 0);
  out.punto = [await hayPunto()];
  await p.evaluate(() => { const f = window.SBN.insigniaVista; window.SBN.insigniaVista = (k) => (k === "proyectos" ? { punto: true, titulo: "1" } : f && f(k)); window.SBT.render(true); });
  out.punto.push(await hayPunto());

  const pc = await entrar({ viewport: { width: 1280, height: 800 } });
  await foto(pc, "1280-feed");
  out.pc = await pc.evaluate(() => {
    const filas = [...document.querySelectorAll(".side .nav .nav-i")];
    return { barra: filas.map((x) => x.querySelector(".nav-t").textContent), mic: !!document.querySelector(".bb-mic") && document.querySelector(".bb-mic").getClientRects().length > 0,
      nombres: filas.every((x) => x.querySelector(".nav-t").getBoundingClientRect().width > 20) };
  });
  await pc.click(".side .nav-mas");
  await pc.waitForSelector("#mas-host .mas-fila");
  await dormir(500);
  await foto(pc, "1280-mas");

  if (!vistas.some((v) => v.id === "reunion")) { /* sin la extensión en la config: su sitio lo ocupa Demos desde el principio */
    await b.close();
    return console.log(JSON.stringify(out));
  }
  await p.evaluate(async () => { await window.SBN.api("/api/plugins/de-serie", { metodo: "POST", cuerpo: { id: "reunion", activo: false } }); });
  await p.reload();
  await p.waitForSelector('.bbar [data-view="demo"]', { timeout: 10000 });
  out.quitada = await barra();

  /* El punto de «Proyectos», con la barra de siempre: redondo y en «Más», que es donde está. */
  await p.evaluate(async () => { await window.SBN.api("/api/barra", { metodo: "POST", cuerpo: { simple: false } }); });
  await p.reload();
  await p.waitForSelector('.bbar [data-view="chat"]', { timeout: 10000 });
  await dormir(500);
  await p.evaluate(() => { const f = window.SBN.insigniaVista; window.SBN.insigniaVista = (k) => (k === "proyectos" ? { punto: true, titulo: "1" } : f && f(k)); window.SBT.render(true); });
  const forma = (sel) => p.locator(sel).evaluateAll((n) => n.map((x) => [x.classList.contains("parado"), getComputedStyle(x).borderRadius]));
  out.punto_en_mas = await forma(".bbar .cnt-punto");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
