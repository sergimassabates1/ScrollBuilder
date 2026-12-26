// «Que la haga Claude» en un proyecto añadido por la web: node proyecto_web_quien_navegador.js <playwright> <url> <carpeta> <repo>.
// Última línea: JSON. Datos ficticios de test_web_proyecto_web_quien_navegador.py.
const [, , PW, URL, , REPO] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { timeout: 15000 });
  res.proyecto = await p.evaluate((ruta) => window.SBN.api("/api/proyectos", { metodo: "POST", cuerpo: { ruta } }), REPO);
  const ficha = async (id) => {
    await p.goto(URL);
    await p.waitForFunction((x) => window.SBT && window.SBT.tarea(x), id, { timeout: 15000 });
    await p.evaluate((x) => window.SBT.openTaskSheet(x), id);
    await p.waitForSelector("#sh-title", { timeout: 15000 });
    await p.waitForTimeout(800);
  };
  const boton = p.locator('.sh-acts [data-act="tquien"]');
  for (const id of ["SIN-1", "CASA-1"]) { // sin proyecto conocido y en uno personal: no se ofrece
    await ficha(id);
    res[id] = await boton.count();
  }
  await ficha("T-1");
  res.boton = await boton.allInnerTexts();
  if (res.boton.length) {
    await boton.click();
    await p.locator('.sh-acts [data-act="tquien"]', { hasText: "La hago yo" }).waitFor({ timeout: 10000 });
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
