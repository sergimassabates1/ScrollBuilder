// Recorre las pantallas traducidas y devuelve todo lo que se lee en cada una (ADR-045).
// Uso: node idioma_navegador.js <playwright> <url> <carpeta> <ancho> <idioma>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho, idioma, datos] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const vistas = {};
  const leer = async (nombre) => {
    await p.waitForTimeout(700);
    vistas[nombre] = await p.evaluate(() => {
      const out = new Set();
      const visible = (el) => el && el.checkVisibility && el.checkVisibility({ visibilityProperty: true });
      const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const t = n.textContent.trim();
        if (t && visible(n.parentElement) && !n.parentElement.closest("script,style")) out.add(t);
      }
      for (const el of document.querySelectorAll("[aria-label],[title],[placeholder]")) {
        if (!visible(el)) continue;
        for (const a of ["aria-label", "title", "placeholder"]) if (el.getAttribute(a)) out.add(el.getAttribute(a));
      }
      return [...out];
    });
    await p.screenshot({ path: `${carpeta}/${idioma}-${ancho}-${datos === "vacio" ? "vacio-" : ""}${nombre}.png` });
  };

  await p.goto(base);
  await p.waitForSelector("#form-login");
  await leer("entrada");
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForTimeout(1200);
  for (const v of ["cartas", "chat", "directo", "objetivos", "reportes", "ajustes"]) {
    await p.evaluate((id) => window.SBT.setView(id), v);
    await leer(v);
    // Una conversación abierta: la cabecera y la caja de escribir.
    const fila = p.locator(".c-ses-abrir, .c-ses button").first();
    if (v === "chat" && datos === "datos" && (await fila.count())) { await fila.click(); await leer("conversacion"); }
  }
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.evaluate(() => window.SBT.abrirMas());
  await leer("mas");
  const lang = await p.evaluate(() => document.documentElement.lang);
  console.log(JSON.stringify({ vistas, errores, lang }));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
