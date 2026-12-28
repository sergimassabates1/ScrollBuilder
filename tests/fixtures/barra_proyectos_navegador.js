// La barra de proyectos sobre la caja: qué enseña, «Ver más», teclado y cambio en una conversación empezada.
// Uso: node barra_proyectos_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho> <nº de proyectos> <idioma>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho, cuantos, idioma] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761, n = Number(cuantos);
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: movil ? 667 : 800 }, hasTouch: movil, isMobile: movil, reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => window.SBT.setView("chat"));
  const abrir = async (titulo) => {
    const volver = p.locator(".c-volver:visible");
    if (await volver.count()) await volver.first().click();
    await p.locator(".c-ses", { hasText: titulo }).click();
    // El cuadro de la anterior sigue puesto hasta que carga el hilo: se espera al de esta.
    await p.waitForFunction((t) => document.querySelector(".c-cab").textContent.includes(t) && /^(c\d+|tarea)$/.test(document.querySelector(".c-componer").dataset.clave), titulo);
  };
  const nueva = async () => {
    const volver = p.locator(".c-volver:visible");
    if (await volver.count()) await volver.first().click();
    await p.locator(".c-lista-cab .btn.pri").click();
    await p.waitForSelector(".c-empresas .chip");
  };
  const barra = () => p.locator(".c-empresas .chip[aria-pressed]").allTextContents();
  const elegido = () => p.locator('.c-empresas .chip[aria-pressed="true"]').allTextContents();
  const texto = () => p.locator(".c-componer textarea").inputValue();
  const foco = () => p.evaluate(() => document.activeElement.textContent);
  // Una sola línea: todo a la misma altura, dentro de la pantalla y encima de la caja; el elegido, entero o recortado, se ve.
  const unaLinea = () => p.evaluate(() => {
    const c = document.querySelector(".c-empresas"), r = c.getBoundingClientRect(), f = document.querySelector(".c-form").getBoundingClientRect();
    const hijos = [...c.querySelectorAll(":scope>button")].map((x) => x.getBoundingClientRect());
    const on = c.querySelector('[aria-pressed="true"]').getBoundingClientRect();
    return hijos.every((h) => Math.abs(h.top - hijos[0].top) < 1 && h.right <= innerWidth && h.left >= 0) && r.height <= 37 && c.scrollWidth <= c.clientWidth && r.bottom <= f.top && on.width >= 40;
  });
  const foto = async (nombre) => {
    if (idioma !== "es" || ![0, 3, 12].includes(n)) return;
    for (const tema of ["light", "dark"]) {
      await p.evaluate((t) => { document.documentElement.dataset.theme = t; }, tema);
      await p.waitForTimeout(250);
      await p.screenshot({ path: `${carpeta}/barra-${ancho}-${n}-${nombre}-${tema}.png` });
    }
  };

  await nueva();
  const out = { barra: await barra(), elegido: await elegido(), unaLinea: [await unaLinea()] };
  out.nuevo = await p.locator(".c-proy-nuevo").getAttribute("aria-label");
  await foto("nueva");
  await p.fill(".c-componer textarea", "no me borres");
  const mas = p.locator(".c-proy-mas");
  out.verMas = await mas.textContent();
  await mas.click();
  out.menu = await p.locator(".c-proy-menu button").allTextContents();
  const caja = await p.locator(".c-proy-menu").boundingBox();
  out.unaLinea.push(caja.x >= 0 && caja.x + caja.width <= Number(ancho) && caja.y >= 0);
  await foto("ver-mas");
  await p.keyboard.press("Escape");
  out.escape = { cerrado: !(await p.locator(".c-proy-menu").isVisible()), foco: await foco() };
  if (n) {
    await mas.focus();
    await p.keyboard.press("Enter");
    const items = await p.locator(".c-proy-menu button").allTextContents();
    for (let i = 0; i <= items.length - 2; i++) await p.keyboard.press("Tab"); // el último proyecto de la lista: «Sin proyecto»
    await p.keyboard.press("Enter");
    out.sinProyecto = { barra: await barra(), elegido: await elegido(), foco: await foco(), texto: await texto() };
    out.unaLinea.push(await unaLinea());
    await foto("sin-proyecto");
    await p.fill(".c-componer textarea", "");

    await abrir(`Charla ${n - 1}`);
    await p.waitForSelector(".c-empresas .chip");
    out.empezada = { elegido: await elegido() };
    out.unaLinea.push(await unaLinea());
    await foto("empezada");
    await p.fill(".c-componer textarea", "esto va a otro sitio");
    await p.locator('.c-componer input[type="file"]').first().setInputFiles({ name: "nota.txt", mimeType: "text/plain", buffer: Buffer.from("de ejemplo") });
    await p.locator(".c-adj-item:not(.subiendo)").waitFor();
    await mas.click();
    await p.locator(".c-proy-menu button", { hasText: idioma === "en" ? "No project" : "Sin proyecto" }).click();
    out.cambio = { cabecera: (await p.locator(".c-cab").innerText()).split("\n").find((l) => /conversa/i.test(l)).trim(), elegido: await elegido(), texto: await texto(), adjuntos: await p.locator(".c-adj-n").allTextContents() };
    await abrir(`Charla ${n - 1}`);
    out.cambio.antes = await texto();
    await nueva();
  }
  await abrir("De una tarea");
  await p.waitForTimeout(400);
  out.enTarea = await p.locator(".c-empresas").count();
  await nueva();
  await p.locator(".c-proy-nuevo").click();
  out.dialogo = await p.locator(".proy-dlg").count();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
