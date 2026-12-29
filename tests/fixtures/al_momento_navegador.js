// «Proyectos» al contestar y los nombres y colores en aperturas limpias: node al_momento_navegador.js <playwright> <url> <capturas>.
// Última línea: JSON. Datos inventados.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const DESHACER = 20000; // más que el plazo que se mide: nada de lo que cambie antes es por haberse enviado

(async () => {
  const b = await chromium.launch();
  const res = { errores: [], tiempos: {}, fallos: [], aperturas: [] };
  const contexto = async (opciones) => {
    const c = await b.newContext({ ...opciones, serviceWorkers: "block" });
    await c.addInitScript((ms) => { window.__sbDeshacerMs = ms; }, DESHACER);
    return c;
  };
  const acceder = async (p) => {
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { timeout: 20000 });
  };
  const parado = "Parado hasta que contestes";
  // Lo que dice cada sitio del primer proyecto, y lo que cree el servidor.
  const lee = (p) => p.evaluate(async () => {
    const linea = document.querySelector('.pr-lado .pr-linea[data-proyecto="olivar"]');
    const bloque = document.querySelector('.pr-bloque[data-proyecto="olivar"]');
    const s = await window.BandejaExt.api("/api/proyectos-estado");
    return {
      lado: linea ? (linea.querySelector(".pr-est") || {}).textContent || "" : null,
      bloque: bloque ? bloque.textContent : null,
      // En el menú, el suyo o el del grupo que lo recoge («Más»).
      punto: !!document.querySelector('.cnt-punto[title="Hay un proyecto parado"], .cnt-punto[title$="Proyectos"]'),
      aviso: !!window.SBN.insigniaVista("proyectos"),
      servidor: s.proyectos.find((x) => x.id === "olivar").esperan.length,
    };
  });
  const mide = async (nombre, p, listo) => {
    const t0 = Date.now();
    let v = await lee(p);
    while (!listo(v) && Date.now() - t0 < 2000) { await p.waitForTimeout(50); v = await lee(p); }
    res.tiempos[nombre] = Date.now() - t0;
    if (!listo(v)) res.fallos.push({ nombre, ...v });
    return v;
  };
  const irA = (p, vista) => p.evaluate((v) => window.BandejaExt.irA(v), vista);
  const contestar = async (p) => {
    await p.waitForTimeout(500); // recién devuelta, la publicación aún no admite otro toque
    await p.locator('.cj-post[data-key^="c:"]:not(.sale) .cj-op').first().click();
  };
  const deshacer = (p) => p.locator(".cj-deshacer:visible").first().click();

  // --- ordenador, con otra pestaña abierta en «Proyectos» ---
  const cpc = await contexto({ viewport: { width: 1280, height: 800 } });
  const pc = await cpc.newPage();
  await acceder(pc);
  const otra = await cpc.newPage();
  await otra.goto(URL);
  await otra.waitForSelector("html[data-sb-listo]");
  await irA(otra, "proyectos");
  await otra.waitForSelector(".pr-bloque");
  await pc.bringToFront();
  await pc.waitForSelector(".pr-lado .pr-linea .pr-est.parado");
  res.antes = await lee(pc);
  await contestar(pc);
  await mide("1280 Tus proyectos", pc, (v) => v.lado !== "Parado" && !v.punto && !v.aviso);
  res.sin_enviar = (await lee(pc)).servidor;
  res.otra_sin_enviar = (await lee(otra)).bloque.includes(parado); // las demás pestañas, lo que diga el servidor
  await pc.waitForTimeout(700); // que la publicación contestada termine de salir
  await pc.screenshot({ path: `${OUT}/al-momento-1280-feed.png` });
  await deshacer(pc);
  await mide("1280 deshacer Tus proyectos", pc, (v) => v.lado === "Parado" && v.punto);
  await contestar(pc);
  await irA(pc, "proyectos");
  await mide("1280 Proyectos", pc, (v) => v.bloque !== null && !v.bloque.includes(parado) && !v.punto);
  await pc.screenshot({ path: `${OUT}/al-momento-1280-proyectos.png` });
  await irA(pc, "cartas");
  await deshacer(pc);
  await irA(pc, "proyectos");
  await mide("1280 deshacer Proyectos", pc, (v) => v.bloque !== null && v.bloque.includes(parado) && v.punto);
  await cpc.close();

  // --- móvil ---
  const cm = await contexto({ viewport: { width: 375, height: 667 }, isMobile: true, hasTouch: true });
  const m = await cm.newPage();
  await acceder(m);
  await contestar(m);
  await irA(m, "proyectos");
  await m.waitForSelector(".pr-bloque");
  await mide("375 Proyectos", m, (v) => !v.bloque.includes(parado) && !v.aviso);
  res.sin_enviar_movil = (await lee(m)).servidor;
  await m.screenshot({ path: `${OUT}/al-momento-375-proyectos.png` });
  await irA(m, "cartas");
  await deshacer(m);
  await irA(m, "proyectos");
  await mide("375 deshacer Proyectos", m, (v) => v.bloque.includes(parado) && v.aviso);
  await cm.close();

  // --- 20 aperturas limpias: los proyectos y el tablero llegan antes o después de las cartas ---
  const RETRASOS = [0, 150, 600, 1500];
  for (let i = 0; i < 20; i++) {
    const c = await contexto({ viewport: { width: 1280, height: 800 } });
    const p = await c.newPage();
    const tarde = (ruta, ms) => p.route((u) => u.pathname === ruta, async (r) => { await new Promise((ok) => setTimeout(ok, ms)); await r.continue().catch(() => null); });
    await tarde("/api/scopes", RETRASOS[i % 4]);
    await tarde("/api/datos", RETRASOS[Math.floor(i / 4) % 4]);
    await acceder(p);
    await p.waitForSelector(".cj-post");
    await p.waitForSelector(".pr-lado .pr-linea");
    await p.waitForTimeout(1900); // lo que llegó el último ya se ha pintado
    // Buscar y leer en el mismo paso: entre uno y otro, un repintado dejaría el nodo fuera de la página y sin estilos.
    const pinta = (sel) => p.evaluate((q) => { const s = getComputedStyle(document.querySelector(q)); return `${s.backgroundColor} ${s.color}`; }, sel);
    const imagen = (sel) => p.evaluate((q) => { const i = document.querySelector(q); return i && i.complete && i.naturalWidth ? i.getAttribute("src") : null; }, sel);
    const vista = {
      feed: await p.$$eval(".cj-post-quien b", (l) => [...new Set(l.map((x) => x.textContent))].sort()),
      lado: await p.$$eval(".pr-linea b", (l) => l.map((x) => x.textContent).sort()),
      colorFeed: await pinta('.cj-post .cj-marca[data-scope="olivar"]'),
      colorLado: await pinta('.pr-linea[data-proyecto="olivar"] .pr-sello'),
      // «Nido» nació con logo propio: la misma imagen en el Feed y en «Proyectos».
      logoFeed: await imagen('.cj-post .cj-marca[data-scope="nido"] img'),
      logoLado: await imagen('.pr-linea[data-proyecto="nido"] img.pr-sello'),
    };
    await irA(p, "proyectos");
    await p.waitForSelector(".pr-bloque");
    vista.colorProyectos = await pinta('.pr-bloque[data-proyecto="olivar"] .pr-sello');
    vista.logoProyectos = await imagen('.pr-bloque[data-proyecto="nido"] img.pr-sello');
    // Y en la publicación dentro de su conversación.
    if (i < 2) {
      for (const [sid, clave] of [["s-nido", "chatNido"], ["s-olivar", "chatOlivar"]]) {
        await p.evaluate((s) => window.BandejaExt.abrirSesion(s), sid);
        const av = `.pq-post[aria-label="Pregunta con opciones"] .pq-post-av${sid === "s-nido" ? " img" : ".inicial"}`;
        await p.waitForSelector(av, { timeout: 5000 }).catch(() => null);
        vista[clave] = sid === "s-nido" ? await imagen(av) : await p.evaluate((q) => { const e = document.querySelector(q); if (!e) return null; const s = getComputedStyle(e); return `${s.backgroundColor} ${s.color}`; }, av);
        if (i === 0) await p.screenshot({ path: `${OUT}/al-momento-1280-chat-${sid}.png` });
      }
    }
    if (i === 3) await p.screenshot({ path: `${OUT}/al-momento-1280-color.png` });
    res.aperturas.push(vista);
    await c.close();
  }

  console.log(JSON.stringify(res));
  await b.close();
})();
