// Un error sin capturar y una promesa rechazada llegan al servidor como {donde, tipo}; el de un marco aislado, no.
// Uso: node errores_web.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  p.setDefaultTimeout(15000);
  const cuerpos = [];
  p.on("request", (r) => { if (r.url().endsWith("/api/telemetria/error")) cuerpos.push(r.postData()); });
  // Contestados los dos: el servidor ya los ha apuntado.
  const contados = new Promise((ok) => {
    let n = 0;
    p.on("requestfinished", (r) => { if (r.url().endsWith("/api/telemetria/error") && ++n === 2) ok(); });
  });
  // Un marco aislado como el de un plugin: su propia CSP deja correr sus scripts (la de la app no se toca).
  await p.route("**/marco-de-prueba", (r) => r.fulfill({
    contentType: "text/html",
    headers: { "content-security-policy": "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'" },
    body: "<script>nada.de.nada</script><script>parent.postMessage('marco-roto', '*')</script>",
  }));
  await p.route("**/static/roto.js", (r) => r.fulfill({ contentType: "text/javascript", body: "setTimeout(() => { null.secreto; }); Promise.reject('texto privado de Ana');" }));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => window.SBERR.activo() && window.SBT.vista() === "bandeja");
  // El segundo script del marco avisa: prueba que corrió, y el primero ya había fallado.
  await p.evaluate(() => new Promise((ok) => {
    window.addEventListener("message", (e) => { if (e.data === "marco-roto") ok(); });
    const marco = document.createElement("iframe");
    marco.sandbox = "allow-scripts";
    marco.src = "/marco-de-prueba";
    document.body.append(marco);
  }));
  // Desde un script de la propia web (lo que evalúa Playwright no tiene fichero y contaría como ajeno).
  await p.addScriptTag({ url: "/static/roto.js" });
  await contados;
  await b.close();
  console.log(JSON.stringify({ cuerpos }));
})().catch((e) => { console.error(e); process.exit(1); });
