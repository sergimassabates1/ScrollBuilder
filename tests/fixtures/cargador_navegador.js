// El cargador en cada espera. Uso: node cargador_navegador.js <ruta de playwright> <url> <capturas> <ancho>.
// Última línea: JSON. Cada espera se retiene desde el navegador (route) hasta haberla mirado: con tiempos fijos, en un PC cargado la respuesta llegaba antes.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho] = [process.argv[3], process.argv[4], +process.argv[5]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: ancho, height: ancho < 500 ? 844 : 800 }, colorScheme: ancho < 500 ? "dark" : "light" });
  const errores = [], out = { errores };
  p.on("pageerror", (e) => errores.push(e.message));
  const foto = (n) => p.screenshot({ path: `${carpeta}/cargador-${n}-${ancho}.png` });
  // El cargador que se ve: su texto y si su caja está en el centro de la pantalla.
  const ver = () => {
    const ns = [...document.querySelectorAll(".loading:not(.local), .cargador")].filter((n) => n.checkVisibility());
    const r = ns[0] && ns[0].getBoundingClientRect();
    const centro = r && Math.abs(r.x + r.width / 2 - innerWidth / 2) < 2 && Math.abs(r.y + r.height / 2 - innerHeight / 2) < 2;
    return { texto: ns[0] ? ns[0].textContent : "", centrado: !!centro, visibles: ns.length };
  };
  const mirar = () => p.evaluate(ver);
  // Retiene las respuestas de `ruta`; devuelve con qué soltarlas.
  const retener = async (ruta) => {
    let soltar;
    const puerta = new Promise((r) => { soltar = r; });
    await p.route(ruta, async (r) => { await puerta; await r.continue().catch(() => null); });
    return soltar;
  };

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]:visible');
  await dormir(1000); // que se guarde la copia de la última vez

  // Al abrir: la página espera a saber quién eres.
  let soltar = await retener("**/api/yo*");
  await p.reload({ waitUntil: "commit" });
  await p.waitForSelector("#root > .loading");
  await p.waitForLoadState("load"); // con sus estilos y su código: antes, lo que se ve es el HTML en crudo
  await dormir(700);
  out.arranque = await mirar();
  await foto("arranque");
  soltar();
  await p.waitForSelector('[data-view="chat"]:visible');
  await quitar(p, "**/api/yo*");

  // Con la copia pintada y los datos de verdad en camino.
  soltar = await retener("**/api/bandeja");
  await p.reload();
  await p.waitForSelector(".al-dia:visible", { timeout: 8000 });
  await dormir(500);
  out.datos = await p.evaluate(() => {
    const ns = [...document.querySelectorAll(".al-dia")].filter((n) => n.checkVisibility()), e = getComputedStyle(ns[0]);
    return { texto: ns[0].textContent, arriba: ns[0].getBoundingClientRect().bottom <= 48, visibles: ns.length, caja: e.borderTopWidth !== "0px" || e.boxShadow !== "none" };
  });
  out.centro = (await mirar()).visibles;
  out.barra = await p.locator("#aviso").isVisible();
  out.dejaTocar = await p.evaluate(() => !document.elementFromPoint(innerWidth / 2, 20).closest(".al-dia"));
  await foto("datos");
  soltar();
  await p.waitForFunction(() => ![...document.querySelectorAll(".al-dia")].some((n) => n.checkVisibility()), null, { timeout: 10000 });
  out.trasDatos = (await mirar()).visibles;
  await quitar(p, "**/api/bandeja");

  // Una conversación que tarda en llegar.
  soltar = await retener("**/api/sesiones/*/mensajes*");
  await p.locator('[data-view="chat"]:visible').first().click();
  await p.locator(".c-ses", { hasText: "Conversación A" }).first().click();
  await dormir(800);
  out.hilo = await mirar();
  await foto("hilo");
  soltar();
  await dormir(1200);

  // Ajustes tiene varios bloques esperando a la vez: cada uno con el suyo, ninguno en el centro (se pisarían).
  const soltarModelos = await retener("**/api/modelos*");
  const soltarBrevedad = await retener("**/api/brevedad*");
  await p.evaluate(() => BandejaExt.irA("ajustes"));
  await p.waitForSelector(".loading.local:visible");
  await p.waitForSelector('[aria-label="Respuestas más cortas"] .loading:visible');
  out.ajustes = (await mirar()).visibles;
  await foto("ajustes");
  soltarModelos();
  soltarBrevedad();
  await dormir(1500);

  // El PC se reinicia: el aviso sale en el centro, también si la vista está cargando.
  await p.route("**/api/**", (r) => r.abort());
  await p.evaluate(() => { document.querySelector("#content").insertAdjacentHTML("beforeend", '<div class="loading" id="falso">Cargando…</div>'); return BandejaExt.api("/api/scopes").catch(() => null); });
  out.reinicio = await p.locator("#cargador:visible").allInnerTexts();
  await foto("reinicio");
  await quitar(p, "**/api/**");
  await p.evaluate(() => { document.querySelector("#falso")?.remove(); return BandejaExt.api("/api/scopes"); });

  // Versión nueva: «Recargar» tapa la página vieja y la nueva sigue con el mismo texto.
  await p.route("**/api/yo*", async (r) => {
    const x = await r.fetch();
    await r.fulfill({ response: x, json: { ...(await x.json()), web: "otra" } });
  });
  await p.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await p.locator(".version-nueva .btn.pri").waitFor({ timeout: 10000 });
  await quitar(p, "**/api/yo*");
  soltar = await retener("**/api/yo*");
  // Con algo a medias el navegador pregunta; quien se queda recupera la página.
  await p.evaluate(() => { window.freno = (ev) => ev.preventDefault(); addEventListener("beforeunload", window.freno); });
  const pregunta = p.waitForEvent("dialog");
  await p.locator(".version-nueva .btn.pri").click();
  await (await pregunta).dismiss();
  await dormir(400);
  out.trasQuedarse = await p.evaluate(() => [document.querySelector("#cargador").checkVisibility(), sessionStorage.getItem("sb.actualizando")]);
  await p.evaluate(() => removeEventListener("beforeunload", window.freno));
  // Pulsar y mirar en la misma vuelta: con la navegación en marcha, Playwright ya no deja leer la página vieja.
  out.recarga = await p.evaluate(`document.querySelector(".version-nueva .btn.pri").click(); (${ver})()`);
  await p.waitForSelector("#root > .loading", { timeout: 8000 });
  await p.waitForLoadState("load");
  await dormir(500);
  out.paginaNueva = await mirar();
  soltar();
  await p.waitForSelector('[data-view="chat"]:visible');
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
