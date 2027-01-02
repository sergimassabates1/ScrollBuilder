// «Todas» por áreas y la ficha: filtrar, leer «Área · tipo» y cambiar el área de una tarea de un agente.
// Uso: node areas_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const foto = async (n) => { await p.waitForTimeout(300); await p.screenshot({ path: `${carpeta}/areas-${n}-${ancho}.png` }); };
  const out = {};

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  // El filtro elegido es de un proyecto recién cerrado, que aún sale en la copia guardada: se olvida al llegar la lista
  // real, o la Bandeja saldría vacía.
  await p.evaluate(async () => {
    localStorage.setItem("sb.scope", "cerrado");
    const cache = SBN_CACHE.crear({ almacen: SBN_CACHE.almacenIDB(indexedDB) });
    const lista = (await cache.leer("/api/scopes")) || [];
    await cache.guardar("/api/scopes", [...lista, { id: "cerrado", name: "Cerrado", pendientes: 0, modelo: "" }]);
  });
  await p.reload();
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.waitForFunction(() => localStorage.getItem("sb.scope") === null);
  out.filtro = await p.evaluate(() => localStorage.getItem("sb.scope"));
  await p.evaluate(() => SBT.setView("todas"));
  await p.waitForSelector(".ar-res");
  // Sin pintar, `innerText` junta las cifras con el nombre («Tech2»): se leen cuando todas las filas están a la vista.
  out.resumen = await (await p.waitForFunction(() => { const f = [...document.querySelectorAll(".ar-fila")]; return f.length && f.every((e) => e.checkVisibility()) && f.map((e) => e.innerText); })).jsonValue();
  out.sub = await p.locator('.row[data-open="D-1"] .tt-sub').textContent();
  await foto("todas");
  await p.locator(".ar-chips .chip", { hasText: "Tech" }).click();
  out.filtradas = await p.locator("#content .row[data-open]").count();
  await p.locator('.row[data-open="D-1"] .tt').click();
  const area = p.locator('.sheet [role="group"][aria-label="Área"]');
  await area.getByRole("button", { name: "Legal" }).click();
  await area.locator('button.on', { hasText: "Legal" }).waitFor();
  await foto("ficha");
  await p.locator('.sheet [data-act="close"]').click();
  await p.locator(".ar-chips .chip", { hasText: "Todas" }).click();
  await p.locator('.row[data-open="D-1"] .tt-sub', { hasText: "Legal" }).waitFor();
  await p.locator('.row[data-open="D-3"] .tt').click();
  out.zona = await p.locator('.sheet [role="group"][aria-label="Área"]').count();
  out.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  await p.locator('.sheet [data-act="close"]').click();
  await p.evaluate(() => SBT.setView("directo"));
  await p.waitForSelector(".dx-seat", { state: "attached" });
  out.directo = await p.locator(".dx-seat .dx-wn b").allTextContents();
  await p.evaluate(() => document.querySelectorAll("#content details").forEach((d) => { d.open = true; }));
  await foto("directo");
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
