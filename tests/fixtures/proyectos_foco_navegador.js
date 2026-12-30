// «Proyectos»: foco del teclado, borradores, pasos que no caben, preguntas pospuestas y el punto de la barra.
// node proyectos_foco_navegador.js <playwright> <url> <capturas>. Última línea: JSON. Datos inventados.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const { quitar } = require("./rutas");

(async () => {
  const b = await chromium.launch();
  const res = { errores: [] };
  const entrar = async (opciones) => {
    const p = await (await b.newContext({ ...opciones, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector("#content", { timeout: 20000 });
    return p;
  };
  const punto = (p) => p.waitForFunction(() => window.SBN.insigniaVista("proyectos"), null, { timeout: 20000 }).then((x) => x.jsonValue());

  // La barra avisa sin haber abierto la vista, también en el móvil
  const movil = await entrar({ viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true });
  res.punto = await punto(movil);

  const p = await entrar({ viewport: { width: 1280, height: 800 } });
  await punto(p);
  await p.evaluate(() => window.BandejaExt.irA("proyectos"));
  await p.waitForSelector(".pr-bloque");
  const bloque = (id) => p.locator(`.pr-bloque[data-proyecto="${id}"]`);
  const foco = () => p.evaluate(() => document.activeElement.dataset.foco || document.activeElement.tagName);
  res.lineas = [];
  for (const id of ["p0", "p1", "p2"]) res.lineas.push((await bloque(id).locator(".pr-ahora").allTextContents()).join(""));
  res.barra = await bloque("p1").locator(".pr-avance span").textContent();
  await p.screenshot({ path: `${OUT}/1280-6-pospuesta-y-barra.png` });
  const solo = (id) => p.locator(`.pr-solo[data-proyecto="${id}"]`);
  const atras = () => p.locator(".pr-volver").click();
  await bloque("p1").locator(".pr-nombre").click();

  // Un cambio del servidor no se lleva el foco
  await solo("p1").locator(".pr-med .pr-link").focus();
  await p.evaluate(async () => {
    const o = (await window.BandejaExt.api("/api/proyectos-estado")).proyectos[1].objetivo;
    await window.BandejaExt.api(`/api/arbol/${o.id}`, { metodo: "PATCH", cuerpo: { if_version: o.version, title: "Cambiado fuera" } });
  });
  await p.waitForFunction(() => document.querySelector('.pr-solo[data-proyecto="p1"] .pr-obj').textContent === "Cambiado fuera");
  res.foco_tras_cambio = await foco();

  // Cancelar devuelve el foco
  await solo("p1").locator(".pr-med .pr-link").click();
  await solo("p1").locator("button", { hasText: "Cancelar" }).click();
  res.foco_tras_cancelar = await foco();

  // El borrador aguanta ir a otro proyecto, volver y abrir la vista desde la barra
  await solo("p1").locator(".pr-med .pr-link").click();
  await solo("p1").locator("textarea").fill("A medio escribir");
  await atras();
  await bloque("p2").locator(".pr-nombre").click();
  await atras();
  await bloque("p1").locator(".pr-nombre").click();
  const uno = await solo("p1").locator("textarea").inputValue();
  await p.evaluate(() => window.SBN.alAbrirVista("proyectos", "barra"));
  await bloque("p1").locator(".pr-nombre").click();
  res.borrador = [uno, await solo("p1").locator("textarea").inputValue()];

  // Guardar uno y, mientras, ponerse a escribir en otro: el foco no se mueve
  await solo("p1").locator("textarea").fill("Guardado mientras escribo en otro");
  let soltar;
  const espera = new Promise((r) => { soltar = r; });
  await p.route("**/api/arbol/*", async (ruta) => { await espera; await ruta.continue(); });
  await solo("p1").locator("button[type=submit]").click();
  await atras();
  await bloque("p2").locator(".pr-nombre").click();
  await solo("p2").locator(".pr-med .pr-link").click();
  soltar();
  await p.waitForFunction(async () => (await window.BandejaExt.api("/api/proyectos-estado")).proyectos[1].objetivo.titulo === "Guardado mientras escribo en otro");
  await p.waitForTimeout(500);
  res.foco_en_otro = await foco();
  await quitar(p, "**/api/arbol/*");
  await solo("p2").locator("button", { hasText: "Cancelar" }).click();

  // Con un título más largo de lo que admite el campo, la fecha se cambia igual
  await solo("p2").locator(".pr-med .pr-link").click();
  await solo("p2").locator("input[type=date]").fill("2030-05-20");
  await solo("p2").locator("button[type=submit]").click();
  await solo("p2").locator(".pr-editar").waitFor({ state: "detached", timeout: 10000 });
  res.foco_tras_guardar = await foco();
  res.largo = await p.evaluate(async () => {
    const o = (await window.BandejaExt.api("/api/proyectos-estado")).proyectos[2].objetivo;
    return [o.titulo.length, o.due];
  });
  await atras();

  // La pospuesta no está en el Feed: se abre la ficha de su tarea
  await bloque("p0").locator(".pr-nombre").click();
  await p.locator(".pr-parte .pr-fila", { hasText: "¿Abro ya?" }).click();
  await p.waitForSelector(".sheet");
  res.ficha = await p.locator(".sheet .sh-top").textContent();
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
