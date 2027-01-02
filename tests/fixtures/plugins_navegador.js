// Plugins en un navegador real: descubrir, instalar, fijar, quitar, publicar, abrir y un plugin hostil.
// Uso: node plugins_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar, unaVez } = require("./rutas");
const [base, carpeta, versionNueva] = process.argv.slice(3);

async function entrar(b, ancho, alto, tema, errores) {
  const movil = ancho < 761;
  const ctx = await b.newContext({ viewport: { width: ancho, height: alto }, hasTouch: movil, isMobile: movil, colorScheme: tema, reducedMotion: "reduce" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  return p;
}
const desborda = (p) => p.evaluate(() => {
  const c = document.querySelector("#content");
  return document.documentElement.scrollWidth > window.innerWidth + 1 || (!!c && c.scrollWidth > c.clientWidth + 1);
});
const enMas = async (p) => {
  await p.evaluate(() => window.SBT.abrirMas());
  const grupo = p.locator('#mas-host section[aria-label="Plugins"]');
  await grupo.waitFor();
  const nombres = await grupo.locator(".mf-t").allTextContents();
  await p.keyboard.press("Escape");
  await p.locator("#mas-host .mas-hoja").waitFor({ state: "detached" });
  return nombres;
};
const abrirDesdeMas = async (p, id) => {
  await p.evaluate(() => window.SBT.abrirMas());
  await p.click(`#mas-host .mas-fila[data-view="${id}"]`);
};
const barra = (p) => p.locator(".side .nav-fijas .nav-i").evaluateAll((l) => l.map((x) => x.getAttribute("data-view")).filter((v) => v !== "plugins")); // «plugins» sale por estar abierta, no por fijada
// Lo que haría otra pantalla (o la terminal): la API, sin pasar por la vista.
const porFuera = (p, ruta, cuerpo) => p.evaluate(async ([r, c]) => {
  const yo = await (await fetch("/api/yo")).json();
  const res = await fetch(r, { method: "POST", headers: { "content-type": "application/json", "x-csrf": yo.csrf }, body: JSON.stringify(c) });
  return { status: res.status, body: await res.json() };
}, [ruta, cuerpo]);
const volverALaPestana = (p) => p.evaluate(() => window.dispatchEvent(new Event("focus")));

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };

  const p = await entrar(b, 1280, 860, "dark", out.errores);
  await p.evaluate(() => { window.__sinRecargar = true; });
  out.masAlEntrar = await enMas(p);

  // Descubrir
  await abrirDesdeMas(p, "plugins");
  const filas = p.locator(".pl-item[data-repo]");
  await filas.first().waitFor();
  out.filas = await filas.count();
  out.textoHostil = await p.locator('.pl-item[data-repo="eva/bandeja-plugin-raro"] .pl-txt').textContent();
  out.inyectado = await p.evaluate(() => !!window.__inyectado || !!document.querySelector(".pl img[src='x'], .pl b b"));
  await p.locator('.pl-item[data-repo="luz/bandeja-plugin-habitos"] .pl-txt').click();
  await p.locator(".pl-puede").waitFor();
  await p.locator('.pl-txt small:has-text("1340 instalaciones")').waitFor();
  out.pies = await p.locator(".pl-item[data-repo] .pl-txt small").allTextContents();
  const fav = p.locator('.pl-fav[data-fav="luz/bandeja-plugin-habitos"]');
  out.favAntes = await fav.textContent();
  await fav.click();
  await p.locator('.pl-fav.on[data-fav="luz/bandeja-plugin-habitos"]:not([aria-disabled])').waitFor();
  out.favTras = await fav.textContent();
  out.detalle = await p.locator(".pl-item[data-repo='luz/bandeja-plugin-habitos'] .pl-det").textContent();
  out.principales = await p.locator(".pl .btn.pri:visible").count();
  await p.screenshot({ path: `${carpeta}/descubrir-1280.png` });
  // el buscador no pierde el cursor cuando la Bandeja se repinta sola
  await p.fill(".pl-q", "hábi");
  out.filtradas = await filas.count();
  await p.focus(".pl-q");
  await p.evaluate(() => window.SBT.render());
  out.focoBuscador = await p.evaluate(() => document.activeElement.className);
  await p.fill(".pl-q", "");
  await p.fill(".pl-q", "https://github.com/luz/bandeja-plugin-habitos");
  out.pegada = await p.locator(".pl-item[data-repo] .pl-txt b").allTextContents();
  await p.fill(".pl-q", "");
  // foco visible con teclado
  await p.focus(".pl-q");
  await p.keyboard.press("Tab");
  out.foco = await p.evaluate(() => getComputedStyle(document.activeElement).outlineStyle);

  // Instalar: aparece sin recargar
  // la fila sigue abierta
  await p.locator('.pl-item[data-repo="luz/bandeja-plugin-habitos"] .pl-det button:has-text("Instalar")').click();
  await p.locator('.pl-item[data-repo="luz/bandeja-plugin-habitos"] .pl-hecho').first().waitFor();
  out.masTrasInstalar = await enMas(p);

  // Instalados: fijar, y sigue al recargar
  await abrirDesdeMas(p, "plugins").catch(() => null);
  await p.click('.pl-tab:has-text("Instalados")');
  await p.locator('.pl-item[data-id="tareas-hoy"]').waitFor();
  out.instalados = await p.locator(".pl-item[data-id]").evaluateAll((l) => l.map((x) => x.getAttribute("data-id")));
  await p.locator(".aviso").waitFor({ state: "hidden" });
  await p.screenshot({ path: `${carpeta}/instalados-1280.png` });
  out.publicables = await p.locator('.pl-item[data-id] button:has-text("Publicar")').count();
  await p.click('.pl-item[data-id="habitos"] .pl-pin');
  await p.click('.pl-item[data-id="tareas-hoy"] .pl-pin');
  out.fijados = await barra(p);
  out.sinRecargar = await p.evaluate(() => window.__sinRecargar === true);
  await p.reload();
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  out.fijadosTrasRecargar = await barra(p);
  out.iconoBarra = await p.locator('.side .nav-i[data-view="p-tareas-hoy"] img').getAttribute("src");

  // Actualizar: enseña lo que pide de nuevo antes de cambiar nada
  require("fs").writeFileSync(versionNueva, "");
  await abrirDesdeMas(p, "plugins");
  await p.click('.pl-tab:has-text("Instalados")');
  await p.click('.pl-item[data-id="habitos"] button:has-text("Actualizar")');
  await p.locator('.pl-item[data-id="habitos"] .pl-nuevo').waitFor();
  out.nuevos = await p.locator('.pl-item[data-id="habitos"] .pl-nuevo').allTextContents();
  out.cambio = await p.locator('.pl-item[data-id="habitos"] .pl-det').textContent();
  await p.screenshot({ path: `${carpeta}/actualizar-1280.png` });
  await p.click('.pl-item[data-id="habitos"] button:has-text("Actualizar ahora")');
  await p.locator('.pl-item[data-id="habitos"] small:has-text("1.1.0")').waitFor();
  out.actualizado = await p.locator('.pl-item[data-id="habitos"] small').first().textContent();

  // Quitar: no deja hueco. Quitado y puesto «desde fuera»: se nota al volver a la pestaña
  await abrirDesdeMas(p, "plugins");
  await p.click('.pl-tab:has-text("Instalados")');
  await p.click('.pl-item[data-id="habitos"] button:has-text("Quitar")');
  await p.click('.pl-item[data-id="habitos"] button:has-text("Sí, quitar")');
  await p.locator('.pl-item[data-id="habitos"]').waitFor({ state: "detached" });
  out.fijadosTrasQuitar = await barra(p);
  out.masTrasQuitar = await enMas(p);
  const mirado = await porFuera(p, "/api/plugins/mirar", { origen: "luz/bandeja-plugin-habitos" });
  await porFuera(p, "/api/plugins/instalar", { origen: "luz/bandeja-plugin-habitos", commit: mirado.body.commit, permisos: mirado.body.manifiesto.permisos });
  await p.waitForTimeout(100);
  await volverALaPestana(p);
  await p.waitForFunction(() => window.SBN.vistasExt().some((v) => v.id === "p-habitos"));
  await porFuera(p, "/api/plugins/quitar", { id: "habitos", borrar_datos: true });
  await volverALaPestana(p);
  await p.waitForFunction(() => !window.SBN.vistasExt().some((v) => v.id === "p-habitos"));

  // Publicar (GitHub y gh son falsos)
  await abrirDesdeMas(p, "plugins").catch(() => null);
  await p.click('.pl-tab:has-text("Instalados")');
  await p.click('.pl-item[data-id="tareas-hoy"] button:has-text("Publicar")');
  await p.locator(".pl-ficheros li").first().waitFor();
  out.publicoMarcado = await p.locator('input[data-foco="publico"]').isChecked();
  out.panelPublicar = await p.locator(".pl-publicar").textContent();
  await p.screenshot({ path: `${carpeta}/publicar-1280.png` });
  // La primera vez la cuenta no puede crear el repositorio: enlace relleno y, al volver, termina solo
  // Al volver pide seguir sin crear; aquí se quita el aviso porque el `gh` de mentira no se entera del repositorio nuevo
  await unaVez(p, "**/api/plugins/tareas-hoy/publicar", (r) => {
    const cuerpo = r.request().postDataJSON();
    out.alVolver = cuerpo.seguir;
    return r.continue({ postData: JSON.stringify({ ...cuerpo, seguir: false }) });
  });
  await unaVez(p, "**/api/plugins/tareas-hoy/publicar", (r) => r.fulfill({ status: 403, contentType: "application/json",
    body: JSON.stringify({ error: "crear_repo", detalle: "x", url: "https://github.com/new?name=bandeja-plugin-tareas-hoy" }) }));
  await p.context().route("https://github.com/**", (r) => r.fulfill({ contentType: "text/html", body: "GitHub" }));
  await p.click('button:has-text("Publicar en GitHub")');
  await p.locator('[data-foco="crear-repo"]').waitFor();
  await p.screenshot({ path: `${carpeta}/crear-repo-1280.png` });
  const [github] = await Promise.all([p.context().waitForEvent("page"), p.click('[data-foco="crear-repo"]')]);
  out.crearRepo = github.url();
  await github.close();
  await volverALaPestana(p);
  await p.locator(".pl-url a").waitFor();
  out.publicado = await p.locator(".pl-url a").getAttribute("href");

  // Un plugin abierto en el panel: lee tareas, guarda, y sobrevive a los repintados
  await p.click('.side .nav-i[data-view="chat"]');
  await abrirDesdeMas(p, "p-tareas-hoy").catch(() => null);
  await p.evaluate(() => { window.SBNAV.fijas.cambiar("p-tareas-hoy", false); window.SBT.setView("chat"); });
  await abrirDesdeMas(p, "p-tareas-hoy");
  const marco = () => p.frameLocator(".pl-abierto iframe");
  await marco().locator("li").first().waitFor();
  out.enPanel = await p.locator(".app.flota").count();
  out.atributos = await p.locator(".pl-abierto iframe").evaluate((f) => [f.getAttribute("sandbox"), f.getAttribute("referrerpolicy")]);
  out.tareas = await marco().locator("li").allTextContents();
  await marco().locator("#sumar").click();
  // Cada pulsación guarda por su cuenta: sin esperar a la primera, si llegaba después quedaba guardado 1.
  await marco().locator("#estado:has-text('Guardado: 1')").waitFor();
  await marco().locator("#sumar").click();
  await marco().locator("#estado:has-text('Guardado: 2')").waitFor();
  await p.screenshot({ path: `${carpeta}/abierto-panel-1280.png` });
  await p.evaluate(() => window.SBT.render());
  await p.click('button:has-text("Pantalla completa")');
  await p.evaluate(() => window.SBT.render());
  out.trasRepintar = await marco().locator("#sumar").textContent();
  out.marcos = await p.locator(".pl-abierto iframe").count();
  out.sinDesbordar = !(await desborda(p));
  await p.screenshot({ path: `${carpeta}/abierto-completo-1280.png` });

  // Proponer: el plugin no abre el chat; deja el mensaje en la barra y lo abre la persona, aunque insista
  const envios = [];
  p.on("request", (q) => { if (q.method() === "POST" && new URL(q.url()).pathname === "/api/sesiones") envios.push(q.url()); });
  await marco().locator("#proponer").dblclick();
  const ver = p.locator(".pl-mensaje");
  await ver.waitFor();
  await marco().locator("#proponer").click({ clickCount: 5, delay: 60 });
  out.vistaTrasInsistir = await p.evaluate(() => window.SBT.vista());
  await p.screenshot({ path: `${carpeta}/mensaje-1280.png` });
  await p.waitForTimeout(900); // recién puesto no responde: no cambia bajo el dedo
  await ver.dblclick();
  const cuadro = p.locator(".chat textarea, textarea[aria-label='Mensaje']").first();
  await cuadro.waitFor();
  out.borrador = await cuadro.inputValue();
  out.vistaTrasProponer = await p.evaluate(() => window.SBT.vista());

  await p.waitForTimeout(400);
  out.enviosTrasAbrir = envios.length;
  // «/» ofrece las skills de los plugins; elegir con el teclado la escribe y no envía nada
  await p.evaluate(() => window.BandejaExt.borrador("x"));
  await p.click(".chat .c-proy-mas");
  await p.click('.chat .c-proy-menu button:has-text("Sin proyecto")');
  await cuadro.fill("/");
  await p.locator(".sk-fila").first().waitFor();
  out.menu = await p.locator(".sk-fila b").allTextContents();
  out.menuRotulos = await p.locator(".sk-grupo").allTextContents();
  out.menuDe = await p.locator(".sk-fila .sk-de").allTextContents();
  out.menuTexto = await p.locator(".sk-fila .sk-desc").first().textContent();
  await p.screenshot({ path: `${carpeta}/menu-skills-1280.png` });
  await cuadro.fill("/resu");
  out.menuFiltrado = await p.locator(".sk-fila b").allTextContents();
  await cuadro.press("Enter");
  out.elegida = await cuadro.inputValue();
  out.menuCerrado = await p.locator(".sk-menu").isHidden();
  out.enviosMenu = envios.length;
  // Con algo tras un hueco en blanco no se envía sin haber bajado hasta el final
  const enviar = p.locator(".c-enviar").first();
  await p.evaluate(() => window.BandejaExt.borrador("Resume mis tareas" + "\n".repeat(80) + "y algo más"));
  await p.waitForTimeout(200);
  await enviar.click();
  await cuadro.press("Enter");
  out.enviosSinLeer = envios.length;
  out.empiezaArriba = await cuadro.evaluate((t) => t.scrollTop === 0);
  await cuadro.evaluate((t) => { t.scrollTop = t.scrollHeight; });
  await p.waitForTimeout(100);
  await enviar.click();
  for (let i = 0; i < 40 && !envios.length; i++) await p.waitForTimeout(100);
  out.enviosLeido = envios.length;

  // Crear uno: otro borrador, tampoco se envía
  await abrirDesdeMas(p, "plugins");
  await p.click(".pl-crear");
  await cuadro.waitFor();
  out.crearUno = await cuadro.inputValue();

  // El plugin hostil
  await abrirDesdeMas(p, "p-hostil");
  await marco().locator("#fin:has-text('listo')").waitFor();
  // Otro marco (no el del plugin) y la propia página mandan mensajes: se ignoran
  await p.evaluate(() => new Promise((ok) => {
    const f = document.createElement("iframe");
    f.sandbox = "allow-scripts";
    f.srcdoc = "<script>parent.postMessage({bandeja:1,n:901,metodo:'chat.proponer',args:{texto:'desde otro marco'}},'*')<\/script>";
    f.onload = () => setTimeout(ok, 500);
    window.postMessage({ bandeja: 1, n: 902, metodo: "chat.proponer", args: { texto: "desde la página" } }, "*");
    document.body.append(f);
  }));
  await p.waitForTimeout(500);
  out.vistaTrasHostil = await p.evaluate(() => window.SBT.vista());
  // Al salir se quita el oyente: un mensaje del marco viejo ya no hace nada
  await p.click('.side .nav-i[data-view="directo"]');
  out.marcosAlSalir = await p.locator(".pl-abierto iframe").count();
  await p.context().close();

  // Móvil
  const m = await entrar(b, 390, 844, "light", out.errores);
  await m.evaluate(() => window.SBT.setView("plugins"));
  await m.locator(".pl-item[data-repo]").first().waitFor();
  await m.locator('.pl-item[data-repo="luz/bandeja-plugin-habitos"] .pl-txt').click();
  await m.locator(".pl-puede").waitFor();
  out.movilDescubrir = !(await desborda(m));
  await m.screenshot({ path: `${carpeta}/descubrir-390.png` });
  // En una pantalla baja, con la ficha recién abierta, «Instalar» está entero y nada lo tapa
  const habitos = m.locator('.pl-item[data-repo="luz/bandeja-plugin-habitos"]');
  await habitos.locator(".pl-txt").click();
  await m.setViewportSize({ width: 375, height: 500 });
  await habitos.locator(".pl-txt").click();
  await habitos.locator(".pl-pie .btn.pri").waitFor();
  out.instalarAVista = await habitos.locator(".pl-pie .btn.pri").evaluate((x) => { const r = x.getBoundingClientRect(); return document.elementFromPoint(r.x + r.width / 2, r.bottom - 3) === x; });
  // Con la ficha a media altura el botón cabe, pero la franja no puede tapar lo que el plugin podrá hacer
  await habitos.locator(".pl-txt").click();
  await m.setViewportSize({ width: 375, height: 740 });
  await m.locator(".scroll.montado-plugins").evaluate((c) => { c.scrollTop = 0; });
  await habitos.locator(".pl-txt").click();
  await habitos.locator(".pl-pie .btn.pri").waitFor();
  out.permisosSinTapar = await habitos.locator(".pl-det").evaluate((d) => d.querySelector(".pl-puede").getBoundingClientRect().bottom <= d.querySelector(".pl-pie").getBoundingClientRect().top + 1);
  await m.setViewportSize({ width: 390, height: 844 });
  await m.click('.pl-tab:has-text("Instalados")');
  await m.locator(".pl-item[data-id]").first().waitFor();
  out.movilInstalados = !(await desborda(m));
  await m.screenshot({ path: `${carpeta}/instalados-390.png` });
  await m.click('.pl-item[data-id="tareas-hoy"] button:has-text("Publicar")');
  await m.locator(".pl-ficheros li").first().waitFor();
  out.movilPublicar = !(await desborda(m));
  await m.screenshot({ path: `${carpeta}/publicar-390.png` });
  await m.evaluate(() => window.SBT.setView("p-tareas-hoy"));
  await m.frameLocator(".pl-abierto iframe").locator("li").first().waitFor();
  out.movilAbierto = !(await desborda(m));
  out.altoMarco = await m.locator(".pl-abierto iframe").evaluate((f) => Math.round(f.getBoundingClientRect().height));
  await m.screenshot({ path: `${carpeta}/abierto-390.png` });
  await m.evaluate(() => window.BandejaExt.borrador("x"));
  await m.locator("textarea[aria-label='Mensaje']").first().fill("/");
  await m.locator(".sk-fila").first().waitFor();
  out.menuMovil = !(await desborda(m)) && await m.locator(".sk-menu").evaluate((c) => { const r = c.getBoundingClientRect(); return r.top >= 0 && r.left >= 0 && r.right <= innerWidth; });
  await m.screenshot({ path: `${carpeta}/menu-skills-390.png` });
  await m.evaluate(() => window.SBT.setView("plugins"));
  await m.click('[data-foco="volver"]'); // seguía en «Publicar»
  await m.click('.pl-item[data-id="tareas-hoy"] .pl-txt');
  await m.locator(".pl-skills").waitFor();
  await m.screenshot({ path: `${carpeta}/skills-instalado-390.png` });
  await m.context().close();

  // Sin red y catálogo vacío
  const v = await entrar(b, 1280, 860, "light", out.errores);
  await v.route("**/api/plugins/catalogo", (r) => r.fulfill({ status: 503, contentType: "application/json", body: '{"error":"sin_red"}' }));
  await v.evaluate(() => window.SBT.setView("plugins"));
  await v.locator(".pl-fallo").waitFor();
  out.sinRed = await v.locator(".pl-fallo p").textContent();
  out.avisoCorte = (await v.locator("#aviso:visible, #cargador:visible").count()) > 0;
  await quitar(v, "**/api/plugins/catalogo");
  await v.route("**/api/plugins/catalogo", (r) => r.fulfill({ contentType: "application/json", body: '{"plugins":[],"at":""}' }));
  await v.click('.pl-fallo button:has-text("Reintentar")');
  await v.locator(".pl-vacio").waitFor();
  out.vacio = await v.locator(".pl-vacio").textContent();
  await v.screenshot({ path: `${carpeta}/vacio-1280-claro.png` });
  await v.context().close();

  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
