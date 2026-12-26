// Instalación limpia: el proyecto de la config y uno añadido por la web salen en las vistas.
// Uso: node fichas_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1200, height: 900 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => window.SBT && SBT.tarea("T-1"), null, { timeout: 15000 });
  const alta = await p.evaluate(async () => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const r = await fetch("/api/proyectos", { method: "POST", headers: { "x-csrf": csrf, "content-type": "application/json" }, body: JSON.stringify({ ruta: "~/web", nombre: "Mi web" }) });
    return r.status;
  });
  const ver = (v) => p.evaluate((v) => SBT.setView(v), v);
  const textos = (sel) => p.locator(sel).allInnerTexts();
  const out = { alta };
  await ver("empresas");
  await p.waitForFunction(() => document.querySelectorAll(".scard h2").length === 2, null, { timeout: 15000 });
  out.proyectos = await textos(".scard h2");
  await p.screenshot({ path: `${carpeta}/fichas-proyectos.png` });
  await p.locator('.scard [data-act="goscope"][data-id="mi-web"]').first().click();
  await p.waitForSelector(".ehead");
  out.titulo = await p.locator(".top h1").innerText();
  out.etiquetas = await textos(".ehead .pill");
  await p.locator('[data-act="emptab"][data-id="crono"]').click();
  out.cronograma = await textos(".tl-row.proj");
  await ver("todas");
  out.filtros = await textos('.filters [data-act="fscope"]');
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
