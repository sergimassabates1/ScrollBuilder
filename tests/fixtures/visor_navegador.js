// El visor como en el móvil, con dedos de verdad (CDP). Uso: node visor_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
const fs = require("fs");
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const p = await ctx.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  // Contexto nuevo: siempre hay que entrar. `fill` espera al formulario; `isVisible` no, y lo saltaba.
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => window.SBV && window.SBZ, null, { timeout: 10000 });
  await dormir(800);
  const cdp = await ctx.newCDPSession(p);
  const dedos = (type, puntos) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: puntos.map(([x, y], i) => ({ x, y, id: i })) });
  const arrastrar = async (de, a, pasos = 12, soltar = true) => {
    await dedos("touchStart", de);
    for (let k = 1; k <= pasos; k++) { await dedos("touchMove", de.map(([x, y], i) => [x + ((a[i][0] - x) * k) / pasos, y + ((a[i][1] - y) * k) / pasos])); await dormir(20); }
    if (soltar) await dedos("touchEnd", []);
  };
  const toque = async (x, y) => { await dedos("touchStart", [[x, y]]); await dedos("touchEnd", []); };
  // Dos imágenes dibujadas aquí: el visor pinta /api/visuales/<id>, que se responde con un SVG.
  await p.route(/\/api\/visuales\/(a{32}|b{32})$/, (route) => {
    const color = route.request().url().endsWith("a".repeat(32)) ? "#5e6ad2" : "#1baf7a";
    route.fulfill({ contentType: "image/svg+xml", body: `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="1600"><rect width="1200" height="1600" rx="40" fill="${color}"/><circle cx="600" cy="800" r="300" fill="#fff"/></svg>` });
  });
  const abrir = () => p.evaluate(() => {
    const lista = ["a", "b"].map((c, i) => ({ id: c.repeat(32), clase: "imagen", titulo: `Pantalla ${i + 1}`, origen: "captura" }));
    window.SBV.abrir(lista[0], { lista });
  });
  const estado = () => p.evaluate(() => {
    const el = document.querySelector(".vis-full");
    if (!el) return { abierto: false };
    const img = el.querySelector(".vis-diapo img");
    const m = /scale\(([\d.]+)\)/.exec(img.style.transform || "");
    return { abierto: true, cuenta: el.querySelector(".vis-cuenta").textContent, zoom: m ? Number(m[1]) : 1, limpio: el.classList.contains("limpio"), fondo: Number(el.querySelector(".vis-full-fondo").style.opacity || 1) };
  });
  const out = {};
  // Una captura del tamaño del móvil lo ocupa entero; los botones flotan encima, se van solos y vuelven al tocar.
  await p.route(/\/api\/visuales\/d{32}$/, (route) => route.fulfill({ contentType: "image/svg+xml", body: '<svg xmlns="http://www.w3.org/2000/svg" width="780" height="1688"><rect width="780" height="1688" fill="#fff"/><rect x="40" y="40" width="700" height="90" fill="#5e6ad2"/></svg>' }));
  await p.evaluate(() => window.SBV.abrir({ id: "d".repeat(32), clase: "imagen", titulo: "Pantalla del móvil", nota: "Fíjate en la cabecera", origen: "captura" }));
  await dormir(500);
  const flotan = () => p.evaluate(() => {
    const el = document.querySelector(".vis-full"), r = el.querySelector(".vis-diapo img").getBoundingClientRect();
    return { imagen: [r.x, r.y, r.width, r.height].map(Math.round), limpio: el.classList.contains("limpio"), opacidad: Number(getComputedStyle(el.querySelector(".vis-full-cab")).opacity), detalles: !el.querySelector(".vis-full-info").hidden };
  });
  out.alAbrir = await flotan();
  await p.screenshot({ path: `${carpeta}/visor-entero.png` });
  await dormir(2700);
  out.solos = await flotan();
  await p.screenshot({ path: `${carpeta}/visor-solo-imagen.png` });
  await toque(195, 420); await dormir(600);
  out.alTocar = await flotan();
  await p.tap(".vis-mas"); await dormir(200);
  out.detalles = { ...(await flotan()), texto: await p.locator(".vis-full-info").innerText() };
  await p.screenshot({ path: `${carpeta}/visor-detalles.png` });
  await toque(195, 700); await dormir(600);
  out.detallesFuera = await flotan(); // tocar fuera solo cierra los detalles
  await p.tap(".vis-mas"); await dormir(200);
  await p.goBack(); await dormir(400);
  out.atrasDetalles = await flotan(); // atrás, igual
  await p.tap(".vis-cerrar"); await dormir(300);
  out.cerradoConX = await p.evaluate(() => !document.querySelector(".vis-full"));

  await abrir();
  await dormir(500);
  await p.screenshot({ path: `${carpeta}/visor-abierto.png` });

  await arrastrar([[160, 420], [230, 420]], [[60, 420], [330, 420]]); // pellizco
  await dormir(300);
  out.pellizco = await estado();
  await p.screenshot({ path: `${carpeta}/visor-pellizco.png` });
  await arrastrar([[250, 400]], [[150, 420]]); // ampliada: el dedo mueve la imagen, no pasa ni cierra
  await dormir(300);
  out.moverAmpliada = await estado();
  await toque(195, 420); await dormir(80); await toque(195, 420); // doble toque: vuelve
  await dormir(400);
  out.dobleVuelve = await estado();
  await dormir(400);
  await toque(195, 420); await dormir(80); await toque(195, 420); // doble toque: amplía
  await dormir(400);
  out.dobleAmplia = await estado();
  await toque(195, 420); await dormir(80); await toque(195, 420);
  await dormir(500);


  await arrastrar([[320, 420]], [[80, 425]]); // a la siguiente
  await dormir(500);
  out.pasa = await estado();

  await arrastrar([[195, 420]], [[195, 370]]); // poco: vuelve a su sitio
  await dormir(400);
  out.vuelve = await estado();

  await arrastrar([[195, 500]], [[195, 300]], 12, false); // a medias: se ve lo de debajo
  out.aMedias = await estado();
  await p.screenshot({ path: `${carpeta}/visor-arrastrando.png` });
  await dedos("touchEnd", []);
  await dormir(600);
  out.arriba = await estado();

  await abrir(); await dormir(500);
  await arrastrar([[195, 300]], [[195, 560]]);
  await dormir(600);
  out.abajo = await estado();

  // Juntar y volver a abrir los dedos desde el tamaño de pantalla no da un salto de zoom.
  await abrir(); await dormir(500);
  await dedos("touchStart", [[95, 420], [295, 420]]);
  for (const x of [105, 110, 105, 100, 94]) { await dedos("touchMove", [[x, 420], [390 - x, 420]]); await dormir(30); }
  out.reabrir = await estado();
  await dedos("touchEnd", []);
  await dormir(500);
  await p.evaluate(() => window.SBV.cerrar(false));
  await dormir(400);

  // De una imagen con la barra escondida a un HTML: la barra vuelve (el HTML se queda los toques).
  await p.route(/\/api\/visuales\/c{32}$/, (route) => route.fulfill({ contentType: "text/html", body: "<h1>Maqueta</h1>" }));
  await p.evaluate(() => {
    const lista = [{ id: "a".repeat(32), clase: "imagen", titulo: "Pantalla" }, { id: "c".repeat(32), clase: "html", titulo: "Maqueta" }];
    window.SBV.abrir(lista[0], { lista });
  });
  await dormir(500);
  await toque(195, 420); await dormir(600); // esconde los botones
  out.unToque = await estado();
  await arrastrar([[320, 420]], [[80, 425]]); await dormir(600);
  out.html = await p.evaluate(() => ({ limpio: document.querySelector(".vis-full").classList.contains("limpio"), clase: document.querySelector(".vis-full-cuerpo").dataset.clase }));
  await p.click(".vis-cerrar");
  await dormir(400);
  // Deslizar y tocar mientras la tira aún se mueve: el toque pendiente no esconde la barra del HTML.
  await p.evaluate(() => {
    const lista = [{ id: "a".repeat(32), clase: "imagen", titulo: "Pantalla" }, { id: "c".repeat(32), clase: "html", titulo: "Maqueta" }];
    window.SBV.abrir(lista[0], { lista });
  });
  await dormir(500);
  await arrastrar([[320, 420]], [[80, 425]]);
  await dormir(60);
  await toque(195, 420);
  await dormir(800);
  out.tocarAlPasar = await p.evaluate(() => ({ limpio: document.querySelector(".vis-full").classList.contains("limpio"), clase: document.querySelector(".vis-full-cuerpo").dataset.clase }));
  await p.click(".vis-cerrar");
  await dormir(400);
  out.htmlCerrado = await p.evaluate(() => !document.querySelector(".vis-full"));

  // Tirar de un HTML lo cierra como a una imagen, pero solo desde su principio (hacia abajo) o su final (hacia arriba).
  const guiones = ["documento-gestos.js", "documento-tema.js"].map((n) => `<script>${fs.readFileSync(`${__dirname}/../../src/bandeja/web/${n}`, "utf8")}</script>`).join("");
  await p.route(/\/api\/visuales\/(e{32}|f{32})/, (route) => {
    const alto = route.request().url().includes("e".repeat(32)) ? 100 : 3000;
    route.fulfill({ contentType: "text/html", body: `<meta name="viewport" content="width=device-width,initial-scale=1"><div style="height:${alto}px;background:linear-gradient(#fff,#5e6ad2)">Maqueta</div>${guiones}` });
  });
  const abrirHtml = async (c) => {
    await p.evaluate((id) => window.SBV.abrir({ id, clase: "html", titulo: "Maqueta" }), c.repeat(32));
    await dormir(900);
  };
  const htmlAbierto = () => p.evaluate(() => !!document.querySelector(".vis-full"));
  const tirar = async (de, a) => { await arrastrar([[195, de]], [[195, a]]); await dormir(700); return htmlAbierto(); };
  await abrirHtml("e");
  out.tiron = { sinRecargar: await p.evaluate(() => getComputedStyle(document.documentElement).overscrollBehaviorY) };
  out.tiron.corto = await tirar(300, 340);
  await arrastrar([[195, 300]], [[195, 500]], 12, false); await dormir(100);
  out.tiron.fondo = await p.evaluate(() => Number(document.querySelector(".vis-full-fondo").style.opacity || 1));
  await p.screenshot({ path: `${carpeta}/visor-html-tirando.png` });
  await dedos("touchEnd", []); await dormir(700);
  out.tiron.abajo = await htmlAbierto();
  await abrirHtml("e");
  out.tiron.arriba = await tirar(500, 240);
  await abrirHtml("f"); // largo: el dedo lo recorre
  out.tiron.recorre = await tirar(600, 250);
  out.tiron.vuelve = await tirar(300, 420); // aún queda por subir
  await dormir(600);
  await tirar(250, 750); await dormir(600); // hasta el principio
  out.tiron.desdeElPrincipio = await tirar(300, 560);

  // En el ordenador: clic en la imagen amplía, clic fuera cierra, y el doble clic que la abre no la cierra.
  const pc = await (await b.newContext({ viewport: { width: 1280, height: 800 }, storageState: await ctx.storageState() })).newPage();
  pc.on("pageerror", (e) => errores.push(e.message));
  await pc.goto(base);
  await pc.waitForFunction(() => window.SBV && window.SBZ && document.documentElement.hasAttribute("data-sb-listo"), null, { timeout: 15000 });
  await pc.route(/\/api\/visuales\/d{32}$/, (route) => route.fulfill({ contentType: "image/svg+xml", body: '<svg xmlns="http://www.w3.org/2000/svg" width="780" height="1688"><rect width="780" height="1688" fill="#fff"/><rect x="40" y="40" width="700" height="90" fill="#5e6ad2"/></svg>' }));
  const enPc = (extra) => pc.evaluate((x) => {
    const v = { id: "d".repeat(32), clase: "imagen", titulo: "Pantalla del móvil", ...x };
    window.SBV.abrir(v, { lista: [v, { ...v }] });
  }, extra || {});
  const abiertoPc = () => pc.evaluate(() => !!document.querySelector(".vis-full"));
  await enPc();
  await pc.mouse.click(200, 400); await dormir(300);
  out.pcDobleClic = await abiertoPc();
  await dormir(300);
  await pc.screenshot({ path: `${carpeta}/visor-pc.png` });
  out.pcFotoSola = await pc.evaluate(() => document.querySelector(".vis-mas").hidden);
  await pc.mouse.click(640, 400); await dormir(400);
  out.pcZoom = await pc.evaluate(() => /scale\(2\.5\)/.test(document.querySelector(".vis-diapo img").style.transform));
  await pc.mouse.click(640, 400); await dormir(400);
  await dormir(2700);
  out.pcQuieto = await pc.evaluate(() => document.querySelector(".vis-full").classList.contains("limpio"));
  await pc.mouse.move(300, 300); await dormir(100);
  out.pcMueve = await pc.evaluate(() => document.querySelector(".vis-full").classList.contains("limpio"));
  // Un doble clic fuera: cierra, y el segundo clic no llega a lo de debajo.
  await pc.evaluate(() => { window.debajo = 0; document.addEventListener("click", (ev) => { if (!ev.target.closest(".vis-full")) window.debajo++; }, true); });
  await pc.mouse.click(200, 400); await dormir(200); await pc.mouse.click(200, 400); await dormir(500);
  out.pcFuera = await abiertoPc();
  out.pcDebajo = await pc.evaluate(() => window.debajo);
  out.pcHistorial = await pc.evaluate(() => (history.state && history.state.sbVisual) || null);
  await enPc({ origen: "captura" }); await dormir(500);
  await pc.keyboard.press("Tab"); await dormir(2800);
  out.pcTeclado = await pc.evaluate(() => document.querySelector(".vis-full").classList.contains("limpio"));
  await pc.click(".vis-mas");
  await pc.keyboard.press("Escape"); await dormir(100);
  out.pcEscapeDetalles = [await abiertoPc(), await pc.evaluate(() => document.querySelector(".vis-full-info").hidden)];
  await pc.keyboard.press("Escape"); await dormir(300);
  out.pcEscape = await abiertoPc();

  // Un voto que no se guarda abre los detalles, donde sale el aviso.
  await pc.evaluate(() => {
    const { h } = window.SBN;
    window.SBN.valorador = () => {
      const fallo = h("span", { class: "val-fallo" }, "No se guardó."), si = h("button", { class: "val-voto", type: "button" }, "+");
      fallo.hidden = true;
      si.addEventListener("click", () => setTimeout(() => { fallo.hidden = false; }, 50));
      return { sello: h("div", {}, si), lineas: h("div", {}, fallo), tira: h("div", { class: "val-tira", hidden: true }) };
    };
  });
  await enPc(); await dormir(500);
  await pc.click(".vis-votos .val-voto"); await dormir(300);
  out.pcVotoFalla = await pc.locator(".vis-full-info .val-fallo").isVisible();

  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})();
