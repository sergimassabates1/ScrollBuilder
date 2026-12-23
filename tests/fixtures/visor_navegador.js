// El visor como en el móvil, con dedos de verdad (CDP). Uso: node visor_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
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

  await toque(195, 420); // un toque: solo la imagen
  await dormir(600);
  out.unToque = await estado();
  await toque(195, 420);
  await dormir(600);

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
  await toque(195, 420); await dormir(600);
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

  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})();
