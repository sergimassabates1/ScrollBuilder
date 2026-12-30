// La vista de la página web con un HTML hostil que se salta la limpieza: no sale a internet ni toca la app.
// Uso: node pagina_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  p.setDefaultTimeout(20000);
  const out = { deDentro: [], ventanas: 0 };
  // Lo que el marco llega a recibir, aparte de la propia página (lo que corta la CSP no llega).
  p.on("requestfinished", (r) => {
    let f = null;
    try { f = r.frame(); } catch (_) { return; }
    if (f && f !== p.mainFrame() && !r.url().includes("/api/proyecto-nuevo/web")) out.deDentro.push(r.url());
  });
  p.context().on("page", () => { out.ventanas += 1; });
  p.on("dialog", (d) => { out.ventanas += 1; d.dismiss(); });
  await p.addInitScript(() => { if (window === top) { localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); localStorage.setItem("sb.pn.abierta", "1"); } });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".pn-web iframe");
  await p.frameLocator(".pn-web iframe").locator("h1").waitFor();
  await p.waitForTimeout(2000); // el «refresh» de 1 s ya habría saltado
  await p.click(".pn-web button");
  const dentro = p.frameLocator(".vis-full iframe");
  const titular = (marco) => marco.locator("h1").innerText({ timeout: 5000 }).catch(() => "ya no está");
  out.script = await titular(dentro);
  for (const sel of ["#enlace", "#arriba", "#nueva", "#enviar"]) {
    await dentro.locator(sel).click({ timeout: 3000, force: true }).catch(() => null);
    await p.waitForTimeout(700);
  }
  out.sigue = [p.url().startsWith(base), await p.locator(".pn").count()];
  // Abierta en su propia pestaña, sigue encerrada.
  const sola = await p.context().newPage();
  await sola.goto(new URL("/api/proyecto-nuevo/web", base).href);
  await sola.waitForTimeout(500);
  out.sola = await titular(sola);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
