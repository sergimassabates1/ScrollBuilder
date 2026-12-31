// La copia guardada de /api/bandeja tarda 300 ms y los datos de verdad no llegan: cuándo sale «Actualizando…».
// Uso: node cargador_copia_lenta_navegador.js <ruta de playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 390, height: 844 } });
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]:visible');
  await dormir(1000); // que se guarde la copia de la última vez

  await p.addInitScript(() => {
    const leer = IDBObjectStore.prototype.get;
    IDBObjectStore.prototype.get = function (clave) {
      if (clave === "/api/bandeja") {
        const t = this.transaction, hecho = t.oncomplete;
        window.pedida = performance.now();
        t.oncomplete = (e) => setTimeout(() => hecho.call(t, e), 300);
      }
      return leer.call(this, clave);
    };
    new MutationObserver(() => {
      const visto = document.documentElement && document.documentElement.hasAttribute("data-al-dia");
      if (window.avisada === undefined && visto) window.avisada = performance.now();
    }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-al-dia"] });
  });
  await p.route("**/api/bandeja", () => null); // no llega nunca
  await p.reload({ waitUntil: "commit" });
  await p.waitForFunction(() => window.avisada !== undefined, null, { timeout: 15000 });
  const trasMs = await p.evaluate(() => window.avisada - window.pedida);
  await b.close();
  console.log(JSON.stringify({ errores, trasMs }));
})().catch((e) => { console.error(e); process.exit(1); });
