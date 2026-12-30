// Primer uso: la caja «Empieza por aquí», añadir un proyecto y conversar en él.
// Uso: node primer_uso_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho> <otra carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const USO = '.tel-tarjeta[aria-label="Datos de uso"]'; // la de actualizaciones comparte clase
const { quitar } = require("./rutas");
const [base, carpeta, ancho, otra] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const fuera = []; // peticiones a otro origen: en una instalación local no puede haber ninguna
  p.on("request", (r) => { const u = new URL(r.url()); if (/^(https?|wss?):$/.test(u.protocol) && u.host !== new URL(base).host) fuera.push(r.url()); });
  const foto = async (n, completa) => { await p.waitForTimeout(350); await p.screenshot({ path: `${carpeta}/primer-uso-${ancho}-${n}.png`, fullPage: !!completa }); };
  const ir = async (vista) => { await p.locator(`[data-view="${vista}"]:visible`).first().click(); if (!movil) await p.mouse.move(900, 500); }; // la barra lateral se abre al pasar
  const volver = async () => { const v = p.locator(".c-volver:visible"); if (await v.count()) await v.first().click(); };
  const enviar = async (texto) => {
    await p.fill(".c-componer textarea", texto);
    const peticion = p.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/sesiones"));
    await p.locator(".c-componer textarea").press("Control+Enter").catch(() => null);
    const ya = await Promise.race([peticion, new Promise((r) => setTimeout(r, 1500, null))]);
    if (!ya) await p.locator('.c-componer button[type="submit"], .c-componer .c-enviar').first().click();
    return (ya || (await peticion)).postDataJSON();
  };
  const elegidos = () => p.locator('.c-empresas .chip[aria-pressed="true"]').allTextContents();

  // La bienvenida va antes que la guía: aquí ya se saltó (se prueba en `bienvenida_navegador.js`).
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  // Quien no tiene nada entra en Chat, con la guía a la vista (en el escritorio, en el panel ancho).
  const paso = async (titulo) => { const c = p.locator(".pu .pu-cab", { hasText: titulo }); if ((await c.getAttribute("aria-expanded")) !== "true") await c.click(); };
  await p.waitForSelector(".pu .proy-fila", { state: "attached" });
  await p.evaluate(() => document.fonts.ready);
  await foto("0-inicio");
  const out = {
    enPanel: await p.locator(".c-turnos>.pu").count(),
    cabe: await p.locator(".pu").evaluate((n) => n.getBoundingClientRect().bottom <= innerHeight),
    abiertos: await p.locator('.pu-cab[aria-expanded="true"]').count(),
    pasos: await p.locator(".pu-n").nth(4).waitFor().then(() => p.locator(".pu-n").allTextContents()),
    candidatos: await p.locator(".pu .proy-fila button").evaluateAll((l) => l.map((x) => x.getAttribute("aria-label"))),
  };
  const tarjeta = () => p.locator(USO).isVisible();
  await p.waitForTimeout(500);
  out.tarjeta = [await tarjeta()];
  await p.waitForSelector(".pu-req", { state: "attached" });
  await paso("Conecta GitHub");
  out.github = await p.locator(".pu-req").innerText();
  await foto("1-guia");
  await p.locator(".pu-req").scrollIntoViewIfNeeded();
  await foto("1b-github");
  // Con texto en el buscador, la guía del panel ancho sigue respondiendo.
  if (!movil) {
    await p.fill(".c-lista input", "zzz");
    await p.waitForTimeout(600);
    await paso("Pregunta algo");
    out.buscando = await p.locator('.pu-cab[aria-expanded="true"]').innerText();
    await p.fill(".c-lista input", "");
    await p.waitForTimeout(600);
  }
  await paso("Elige dónde corren");
  await p.getByRole("button", { name: /^Saltar: Elige dónde corren/ }).click(); // el paso de las demos, y no vuelve
  out.trasSaltar = await p.locator(".pu-n").count();
  await paso("Conecta GitHub");
  await p.getByRole("button", { name: "Saltar: Conecta GitHub" }).click(); // como el de las demos: pendiente, retendría la guía
  await paso("Elige tus herramientas");
  await p.getByRole("button", { name: "Me vale así" }).click(); // lo que hay puesto vale: el paso queda hecho
  // Cerrar el diálogo devuelve el foco a quien lo abrió, también si se cierra antes de que acabe la
  // búsqueda de carpetas (que repinta la guía).
  const lenta = async (r) => { await new Promise((ok) => setTimeout(ok, 800)); await r.continue(); };
  await p.route("**/api/proyectos/candidatos", lenta);
  const buscada = p.waitForResponse("**/api/proyectos/candidatos");
  await paso("Añade un proyecto");
  await p.locator(".pu .pu-enlace:visible").first().click();
  await p.keyboard.press("Escape");
  await p.waitForSelector(".proy-dlg", { state: "detached" });
  await (await buscada).finished();
  await p.waitForTimeout(300);
  await quitar(p, "**/api/proyectos/candidatos", lenta);
  out.foco = await p.evaluate(() => document.activeElement.className);

  await ir("cartas");
  await p.waitForSelector(".cj-vacio:visible, .cj-juego:visible, .cj:visible");
  await p.waitForTimeout(600);
  out.mazo = await p.locator("#content").innerText();
  await foto("2-mazo-vacio");

  await ir("chat");
  await paso("Conecta tu móvil");
  await foto("2b-movil");
  await p.locator(".pu button", { hasText: "Preparar el acceso" }).click();
  await p.waitForSelector("#aj-acceso");
  await p.waitForTimeout(1800);
  out.acceso = await p.locator("#aj-acceso").evaluate((n) => { const r = n.getBoundingClientRect(); return r.top >= -5 && r.top < innerHeight - 100; });
  await foto("3-acceso");

  await ir("chat");
  await paso("Añade un proyecto");
  await p.locator('.pu button[aria-label="Elegir Mi tienda"]').click();
  const anadir = p.locator(".proy-dlg .proy-anadir");
  await anadir.waitFor();
  await foto("4-elegida");
  await anadir.click();
  await p.waitForSelector(".c-empresas .chip");
  out.elegido = await elegidos();
  out.tarjeta.push(await tarjeta());
  await foto("5-conversacion");
  out.cuerpo = await enviar("hola");
  await p.waitForSelector(".turno");
  await p.locator(USO).waitFor();
  out.tarjeta.push(await tarjeta());
  await foto("5b-tarjeta");
  // Plegada es una línea y no pisa el campo de escribir.
  const caja = (s) => p.locator(s).first().boundingBox();
  const [t, c] = [await caja(USO), await caja(".c-componer")];
  out.barra = t.height <= 48 && t.y + t.height <= c.y;
  await p.locator(".tel-cab").click();
  await foto("5c-tarjeta-abierta");
  const [a, d] = [await caja(USO), await caja(".c-componer")];
  out.abiertaNoTapa = a.y + a.height <= d.y && d.y + d.height <= (movil ? 844 : 800);
  await p.locator(`${USO} button`, { hasText: "No, gracias" }).click();
  await p.locator(USO).waitFor({ state: "hidden" });

  await volver();
  await p.locator("button:visible", { hasText: /^Nueva$/ }).first().click();
  await p.fill(".c-componer textarea", "no me borres");
  await p.locator(".c-proy-mas").click();
  await p.locator(".c-proy-menu button", { hasText: "Añadir una carpeta" }).click();
  await p.locator(".proy-ruta").fill("/no/existe");
  await p.locator(".proy-ruta").press("Enter"); // la ruta escrita sale como una fila: se elige
  await p.locator(".proy-ruta").press("Enter");
  await p.waitForFunction(() => /existe/.test(document.querySelector(".proy-error").textContent));
  out.error = await p.locator(".proy-error").textContent();
  await foto("6-error");
  await p.locator(".proy-ruta").fill(otra);
  await p.locator(".proy-ruta").press("Enter");
  await p.locator(".proy-ruta").press("Enter");
  await p.waitForSelector(".proy-dlg", { state: "detached" });
  out.enNueva = await p.locator(".c-empresas .chip[aria-pressed]").allTextContents();
  out.elegidoTras = await elegidos();
  out.borrador = await p.locator(".c-componer textarea").inputValue();
  await foto("7-nueva-con-proyecto");
  await volver();
  out.guia = await p.locator(".pu").count();
  await foto("8-lista");
  out.errores = errores;
  out.fuera = fuera;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
