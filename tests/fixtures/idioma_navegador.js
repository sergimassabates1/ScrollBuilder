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
        // `.pl pre`: las instrucciones de un plugin, que escribe su autor (la de leyes cita las españolas). Llegan
        // cuando llegan: si lo hacían antes de desplegar la ficha, se leían y la prueba fallaba a ratos.
        if (t && visible(n.parentElement) && !n.parentElement.closest("script,style,.pl pre")) out.add(t);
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
  // La bienvenida de una instalación nueva: se lee y se cierra.
  if (await p.locator(".bv").count()) {
    await leer("bienvenida");
    await p.evaluate(() => document.querySelectorAll(".bv").forEach((e) => e.remove()));
  }
  // Las de siempre y todas las que añadan las extensiones de serie (plugins, demos, reuniones…).
  const otras = await p.evaluate(() => [...document.querySelectorAll("[data-view]")].map((e) => e.dataset.view));
  // Las de las extensiones no llevan `data-view` hasta que se abren: se nombran.
  const extension = ["plugins", "integraciones", "consumo", "autonomia", "reunion", "demo", "llamadas-afinar"];
  const todas = [...new Set(["cartas", "chat", "directo", "objetivos", "reportes", "ajustes", ...extension, ...otras])];
  for (const v of todas) {
    await p.evaluate((id) => window.SBT.setView(id), v);
    await leer(v);
    // Lo plegado también se lee.
    if (await p.evaluate(() => [...document.querySelectorAll("details:not([open])")].map((d) => (d.open = true)).length)) await leer(`${v}-abierto`);
    // Una conversación abierta: la cabecera y la caja de escribir.
    const fila = p.locator(".c-ses-abrir, .c-ses button").first();
    if (v === "chat" && datos === "datos" && (await fila.count())) { await fila.click(); await leer("conversacion"); }
  }
  // La ficha de cada tarea (la que espera respuesta, la pendiente y la que está en marcha).
  for (const id of datos === "datos" ? ["T-1", "T-2", "T-3"] : []) {
    await p.evaluate(() => window.SBT.setView("tablero"));
    await p.evaluate((t) => window.SBT.openTaskSheet(t), id);
    await leer(`ficha-${id}`);
    if (await p.evaluate(() => [...document.querySelectorAll("details:not([open])")].map((d) => (d.open = true)).length)) await leer(`ficha-${id}-abierta`);
    await p.keyboard.press("Escape");
  }
  // Plugins: lo que se ofrece, cada ficha abierta, instalar los incluidos y «Crear uno».
  const plugins = async () => {
    await p.evaluate(() => { document.querySelectorAll(".bv").forEach((e) => e.remove()); window.SBT.setView("plugins"); });
    await p.waitForTimeout(800);
  };
  for (const tab of ["descubrir", "instalados"]) {
    await plugins();
    const boton = p.locator(`[data-foco="tab-${tab}"]`);
    if (!(await boton.count())) continue;
    await boton.evaluate((e) => e.click());
    if (tab === "descubrir") await p.waitForSelector(".pl-recom");
    await leer(`plugins-${tab}`);
    const fichas = await p.locator(".pl-txt").count();
    for (let i = 0; i < fichas; i++) {
      await plugins();
      await p.locator(`[data-foco="tab-${tab}"]`).evaluate((e) => e.click());
      await p.locator(".pl-txt").nth(i).evaluate((e) => e.click());
      await p.evaluate(() => document.querySelectorAll(".pl details:not([open])").forEach((d) => (d.open = true)));
      await leer(`plugins-${tab}-ficha-${i}`);
    }
  }
  await plugins();
  const crear = p.locator(".pl-crear");
  if (await crear.count()) { await crear.first().evaluate((e) => e.click()); await leer("crear-plugin"); }
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.evaluate(() => window.SBT.abrirMas());
  await leer("mas");
  const lang = await p.evaluate(() => document.documentElement.lang);
  console.log(JSON.stringify({ vistas, errores, lang, recorridas: todas }));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
