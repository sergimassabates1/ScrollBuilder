// Las respuestas del usuario pasan por la cola de reintento (como el chat): node cola_acciones_navegador.js <playwright> <url> <carpeta>.
// Última línea: JSON. Se corta la red a mano (route.abort) y se deja que la petición llegue al PC pero se pierda su respuesta
// (route.fetch + abort): lo que pasa en un reinicio del núcleo de ~6 s.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  const errores = [];
  const out = { errores };
  const abrir = async () => {
    const p = await ctx.newPage();
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    // La segunda página ya entra logada: se espera a lo que salga (formulario o la app). `isVisible` no espera.
    await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
    if (await p.$("#login:not([hidden])")) {
      await p.fill('input[name="usuario"]', "ana");
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
    }
    await p.waitForSelector('[data-view="bandeja"]', { timeout: 10000 });
    return p;
  };
  const esperar = async (fn, ms = 20000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await dormir(150); } return false; };
  const guardados = (p) => p.evaluate(() => new Promise((res) => {
    const q = indexedDB.open("sb-envios");
    q.onerror = () => res({ error: true });
    q.onsuccess = () => { const db = q.result; const t = db.transaction(["items"]); const a = t.objectStore("items").count(); t.oncomplete = () => { res(a.result); db.close(); }; };
  }));
  // El reinicio del PC sale con el cargador, en el centro; el resto de avisos, en la barra de arriba.
  const aviso = async (p) => (await p.locator("#aviso:visible, #cargador:visible").allInnerTexts()).join(" ");

  const p = await abrir();
  await p.click('[data-view="bandeja"]');
  const tarjeta = p.locator(".dcard", { hasText: "¿Qué color?" }).first();
  await tarjeta.waitFor({ timeout: 10000 });
  await tarjeta.locator(".pq-op").first().click();

  // A. La petición llega al PC, pero la respuesta se pierde (reinicio) y el reintento no da un 409 ni duplica la respuesta.
  let perdidas = 0, vistas = [];
  await p.route("**/api/sesiones/*/mensajes", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const cuerpo = JSON.parse(route.request().postData() || "{}");
    vistas.push(cuerpo.cid || null);
    if (perdidas < 1) { perdidas++; await route.fetch(); return route.abort(); } // el PC la aplicó; el móvil no se entera
    return route.continue();
  });
  await tarjeta.locator(".pq-acts button").first().click();
  await esperar(async () => (await tarjeta.count()) === 0 || !(await tarjeta.isVisible().catch(() => false)), 20000);
  out.tarjetaSigue = (await p.locator(".dcard", { hasText: "¿Qué color?" }).count()) > 0;
  out.avisoErrorA = await tarjeta.locator(".dc-estado, .pq-aviso").allInnerTexts().catch(() => []);
  out.cidsA = vistas;
  out.perdidasA = perdidas;
  await esperar(async () => (await guardados(p)) === 0, 8000);
  out.guardadosA = await guardados(p);
  await quitar(p, "**/api/sesiones/*/mensajes");
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
