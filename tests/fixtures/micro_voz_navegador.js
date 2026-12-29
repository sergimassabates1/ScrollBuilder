// El micrófono con y sin voz activada, y lo que la barra no debe tapar ni bloquear.
// Uso: node micro_voz_navegador.js <playwright> <url> <carpeta> <sin|con> <ancho>x<alto> <es|en>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, modo, tam, idioma] = process.argv.slice(3);
const [width, height] = tam.split("x").map(Number);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] });
  const out = { errores: [] };
  const entrar = async (opciones) => {
    const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", ...opciones });
    await ctx.addInitScript(() => {
      window.__pistas = []; window.__pedidos = 0;
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async (o) => { window.__pedidos++; const f = await real(o); window.__pistas.push(...f.getTracks()); return f; };
    });
    const p = await ctx.newPage();
    p.setDefaultTimeout(20000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector(".cj-post");
    await dormir(800);
    return p;
  };
  const p = await entrar({ viewport: { width, height }, hasTouch: true, isMobile: true });
  const foto = (n) => p.screenshot({ path: `${carpeta}/${n}-${modo}-${width}-${idioma}.png` });
  const vista = (sel) => p.waitForSelector(sel, { state: "visible", timeout: 4000 }).then(() => true, () => false);
  const irAFeed = async () => { await p.click('.bbar [data-view="cartas"]'); await p.waitForSelector(".cj-post"); };
  const abierta = () => p.locator(".mic-hoja").isVisible();
  const hoja = () => p.evaluate(() => {
    const caja = (s) => document.querySelector(s).getBoundingClientRect();
    const h = caja(".mic-hoja"), x = caja(".mic-hoja .mic-x"), t = caja(".mic-hoja textarea");
    const reloj = document.querySelector(".mic-hoja .voz-reloj");
    const r = reloj && reloj.getClientRects().length ? reloj.getBoundingClientRect() : null;
    return {
      dentro: h.top >= 0 && h.bottom <= innerHeight + 0.5 && x.top >= 0 && x.bottom <= innerHeight,
      chips: Math.min(...[...document.querySelectorAll(".mic-hoja .chip")].map((c) => c.getBoundingClientRect().height)),
      equis: [...document.querySelectorAll(".mic-hoja button")].filter((n) => n.getClientRects().length && n.textContent.trim() === "×").length,
      tapado: !!r && r.top < t.bottom - 0.5 && r.bottom > t.top + 0.5 && r.left < t.right && r.right > t.left,
    };
  });

  // Por encima de lo que #content deja libre (28 px) no se pinta nada de la barra: ni botón ni muesca.
  out.invade = await p.evaluate(() => {
    const libre = document.querySelector("#content").getBoundingClientRect().bottom;
    const c = document.querySelector(".bb-hueco").getBoundingClientRect();
    let n = 0;
    for (let y = libre - 20; y < libre - 0.5; y += 1) for (let x = c.left + 1; x < c.right; x += 2) if (document.elementFromPoint(x, y)?.closest(".bbar")) n++;
    return n;
  });

  if (modo === "con") {
    const salidas = {
      cerrar: async () => { await p.click(".mic-hoja .mic-x"); await p.click('.bbar [data-view="proyectos"]'); },
      escape: async () => { await p.keyboard.press("Escape"); await p.click('.bbar [data-view="proyectos"]'); },
      directo: () => p.click('.bbar [data-view="proyectos"]'),
    };
    out.salidas = {};
    for (const [nombre, salir] of Object.entries(salidas)) {
      await p.click(".bb-mic");
      await p.waitForSelector('.mic-hoja .voz-caja[data-voz="grabando"]');
      await dormir(1200);
      if (nombre === "cerrar") { out.hoja = await hoja(); await foto("hoja"); }
      await salir();
      out.salidas[nombre] = await vista(".pr");
      await irAFeed();
      await dormir(300);
    }
    out.vivas = await p.evaluate(() => window.__pistas.filter((t) => t.readyState === "live").length);
    // Lo dictado llega después, por detrás, al cuadro de la hoja.
    await dormir(9000);
    await p.click(".bb-mic");
    await dormir(400);
    out.escrito = await p.inputValue(".mic-hoja textarea");
  } else {
    // Sin voz: se abre para escribir, sin grabar ni preguntar.
    await p.click(".bb-mic");
    await dormir(1200);
    out.sin = await p.evaluate(() => ({
      pedidos: window.__pedidos, pregunta: !!document.querySelector(".vz-hoja"), foco: document.activeElement.tagName,
      linea: document.querySelector(".mic-sinvoz").textContent, voz: [...document.querySelectorAll(".mic-hoja .voz-ctl")].some((n) => n.getClientRects().length),
    }));
    await p.locator(".mic-hoja textarea").blur();
    await dormir(300);
    out.hoja = await hoja();
    await foto("hoja");
    await p.click(".mic-hoja .mic-x");
    await p.click('.bbar [data-view="proyectos"]');
    out.navega = await vista(".pr");
    // Con un proyecto abierto en «Proyectos», se le pide a él.
    await p.locator(".pr-nombre", { hasText: "Taller Ruiz" }).click();
    await p.waitForSelector(".pr-bloque.solo");
    await p.click(".bb-mic");
    out.pide = await p.locator(".mic-a").textContent();
    await foto("detalle");
    // Activar la voz lleva a Ajustes y el borrador se queda.
    await p.fill(".mic-hoja textarea", "un borrador");
    await p.click(".mic-sinvoz .btn");
    out.activar = { ajustes: await vista("#content .vz-aj, #content [data-aj], #content .aj"), hoja: await abierta() };
    await dormir(800);
    out.activar.voz = await p.evaluate(() => /Voz|Voice/.test(document.querySelector("#content").textContent));
    await foto("ajustes");
    await p.click(".bb-mic");
    out.borrador = await p.inputValue(".mic-hoja textarea");
    await p.fill(".mic-hoja textarea", "Sin voz también se envía");
    await p.locator(".mic-hoja textarea").blur();
    await dormir(700);
    await p.click(".bb-mic");
    await dormir(1500);
    out.pregunto = await p.locator(".vz-hoja").count();

    // Contestar en el Feed: «Deshacer» no pisa el botón.
    await irAFeed();
    await p.locator(".cj-post .cj-op, .cj-post .cj-r").first().click();
    await p.waitForSelector(".cj-feed-aviso:not([hidden])");
    await dormir(700);
    out.avisoTapa = await p.evaluate(() => {
      const a = document.querySelector(".cj-feed-aviso").getBoundingClientRect(), m = document.querySelector(".bb-mic").getBoundingClientRect();
      return Math.max(0, Math.round(Math.min(a.bottom, m.bottom) - Math.max(a.top, m.top)));
    });
    await foto("deshacer");

    // «Más»: sin «Objetivos», el interruptor bajo lo de cada día y su punto redondo.
    await p.evaluate(() => { const f = window.SBN.insigniaVista; window.SBN.insigniaVista = (k) => (k === "plugins" ? { punto: true, titulo: "1" } : f && f(k)); window.SBT.render(true); });
    out.punto = await p.$eval(".bbar .bb-mas .cnt-punto", (x) => { const s = getComputedStyle(x); return [s.borderRadius, s.borderTopWidth]; });
    await p.click('.bbar [data-act="mas"]');
    await p.waitForSelector("#mas-host .mas-fila");
    await dormir(500);
    out.mas = await p.evaluate(() => {
      const filas = [...document.querySelectorAll("#mas-host .mas-fila .mf-t")].map((n) => n.textContent);
      const sw = document.querySelector("#mas-host .mas-sw");
      return { filas, antes: sw.previousElementSibling ? sw.previousElementSibling.querySelectorAll(".mas-fila").length : 0, ve: sw.getBoundingClientRect().bottom <= innerHeight };
    });
    await foto("mas");
  }

  // Contraste (mínimo 4,5:1), en claro y en oscuro.
  const contraste = (pagina, sel) => pagina.$eval(sel, (n) => {
    const c = document.createElement("canvas").getContext("2d");
    const rgb = (color) => { c.clearRect(0, 0, 1, 1); c.fillStyle = color; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data]; };
    let f = n, fondo = [0, 0, 0, 0];
    while (f && fondo[3] < 255) { fondo = rgb(getComputedStyle(f).backgroundColor); f = f.parentElement; }
    const luz = (v) => v.slice(0, 3).map((x) => x / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4)).reduce((t, x, i) => t + x * [0.2126, 0.7152, 0.0722][i], 0);
    const [a, z] = [luz(rgb(getComputedStyle(n).color)), luz(fondo)].sort((x, y) => y - x);
    return Math.round(((a + 0.05) / (z + 0.05)) * 100) / 100;
  });
  if (modo === "sin") {
    out.contraste = {};
    for (const tema of ["light", "dark"]) {
      const movil = await entrar({ viewport: { width, height }, hasTouch: true, isMobile: true, colorScheme: tema });
      const pc = await entrar({ viewport: { width: 1280, height: 800 }, colorScheme: tema });
      out.contraste[`movil-activo-${tema}`] = await contraste(movil, ".bbar .bb-i.on .bb-t");
      out.contraste[`pc-mas-${tema}`] = await contraste(pc, ".side .nav-mas .nav-t");
      if (tema === "light") await pc.screenshot({ path: `${carpeta}/lateral-${idioma}.png` });
    }
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
