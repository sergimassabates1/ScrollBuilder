// La foto con cuatro proyectos: node feed_objetivos_varios_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
// Datos ficticios. Al abrir la foto deja `varios-abierta.marca`: el test cierra entonces una tarea.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const fs = require("fs");

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2, colorScheme: "dark", serviceWorkers: "block" })).newPage();
  const res = { errores: [] };
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector(".cj-post .pz-metas", { timeout: 15000 });
  await p.evaluate(() => document.fonts.ready);
  await p.waitForTimeout(500);
  const cuenta = (sel) => p.$$eval(sel, (l) => l.filter((x) => x.offsetParent).length);
  res.lineas = await cuenta(".pz-linea");
  res.metas_plegada = await cuenta(".pz-meta");
  res.alto_foto = await p.$eval(".pz-metas", (x) => Math.round(x.getBoundingClientRect().height));
  await p.screenshot({ path: `${OUT}/varios-plegada.png` });
  res.opciones_a_la_vista = await p.$$eval(".cj-post .cj-op", (l) => {
    const barra = document.querySelector("#tabbar, .tabbar, nav.tabs");
    const suelo = barra && barra.getBoundingClientRect().top > 400 ? barra.getBoundingClientRect().top : innerHeight - 64;
    return l.length > 1 && l.every((x) => x.getBoundingClientRect().bottom <= suelo);
  });
  res.boton = await p.locator(".pz-metas .pz-mas").textContent();
  await p.locator(".pz-metas .pz-mas").click();
  res.tras_ver_mas = { lineas: await cuenta(".pz-linea"), metas: await cuenta(".pz-meta") };
  await p.locator(".pz-linea").first().click();
  res.metas_de_uno = await p.$$eval(".pz-meta-t", (l) => l.filter((x) => x.offsetParent).map((x) => x.textContent));
  await p.locator(".pz-metas .pz-mas").focus();
  const antes = await p.$eval(".pz-metas", (x) => x.textContent);
  await p.locator(".cj-post").first().screenshot({ path: `${OUT}/varios-abierta.png` });
  fs.writeFileSync(`${OUT}/varios-abierta.marca`, "1");
  await p.waitForFunction((t) => document.querySelector(".pz-metas").textContent !== t, antes, { timeout: 60000 });
  await p.waitForTimeout(300);
  res.tras_cambio = await p.evaluate(() => ({ abierta: document.querySelector(".pz-metas").classList.contains("abierta"), post: document.querySelector(".cj-post").classList.contains("abierto"), foco: document.activeElement === document.querySelector(".pz-metas .pz-mas") }));
  await p.evaluate(() => window.BandejaExt.abrirSesion("s1"));
  await p.waitForSelector(".turno .pq-post");
  await p.waitForTimeout(400);
  res.chat = await p.locator(".turno .pq-post .pz-metas").count();
  await p.screenshot({ path: `${OUT}/varios-chat.png` });
  await p.reload(); // la tarjeta se pinta antes de que lleguen los datos de la Bandeja
  await p.waitForSelector(".turno .pq-post .pz-metas", { timeout: 15000 });
  res.chat_recargado = await p.locator(".turno .pq-post .pz-metas").count();
  res.vencidos = await p.$$eval(".turno .pz-linea small", (l) => l.filter((x) => x.textContent.startsWith("Vencido")).length);
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
