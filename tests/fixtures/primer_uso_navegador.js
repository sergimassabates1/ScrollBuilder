// Primer uso: la caja «Empieza por aquí», añadir un proyecto y conversar en él.
// Uso: node primer_uso_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho> <otra carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho, otra] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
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

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  // Quien no tiene nada entra en Chat, con la guía a la vista.
  await p.waitForSelector(".pu .proy-fila");
  const out = {
    pasos: await p.locator(".pu-n").nth(4).waitFor().then(() => p.locator(".pu-n").allTextContents()),
    candidatos: await p.locator(".pu .proy-fila button").evaluateAll((l) => l.map((x) => x.getAttribute("aria-label"))),
  };
  const tarjeta = () => p.locator(".tel-tarjeta").isVisible();
  await p.waitForTimeout(500);
  out.tarjeta = [await tarjeta()];
  await p.waitForSelector(".pu-reqs li");
  out.github = await p.locator(".pu-reqs li").count();
  await foto("1-guia");
  await p.locator(".pu-reqs").scrollIntoViewIfNeeded();
  await foto("1b-github");
  await p.getByRole("button", { name: /^Saltar: Elige dónde corren/ }).click(); // el paso de las demos, y no vuelve
  out.trasSaltar = await p.locator(".pu-n").count();
  await p.getByRole("button", { name: "Saltar: Conecta GitHub" }).click(); // como el de las demos: pendiente, retendría la guía
  // Cerrar el diálogo devuelve el foco a quien lo abrió, también si se cierra antes de que acabe la
  // búsqueda de carpetas (que repinta la guía).
  const lenta = async (r) => { await new Promise((ok) => setTimeout(ok, 800)); await r.continue(); };
  await p.route("**/api/proyectos/candidatos", lenta);
  const buscada = p.waitForResponse("**/api/proyectos/candidatos");
  await p.locator(".pu .pu-enlace").first().click();
  await p.keyboard.press("Escape");
  await p.waitForSelector(".proy-dlg", { state: "detached" });
  await (await buscada).finished();
  await p.waitForTimeout(300);
  await p.unroute("**/api/proyectos/candidatos", lenta);
  out.foco = await p.evaluate(() => document.activeElement.className);

  await ir("cartas");
  await p.waitForSelector(".cj-vacio:visible, .cj-juego:visible, .cj:visible");
  await p.waitForTimeout(600);
  out.mazo = await p.locator("#content").innerText();
  await foto("2-mazo-vacio");

  await ir("chat");
  await p.locator(".pu button", { hasText: "Ver el código" }).click();
  await p.waitForSelector("#aj-acceso");
  await p.waitForTimeout(1800);
  out.acceso = await p.locator("#aj-acceso").evaluate((n) => { const r = n.getBoundingClientRect(); return r.top >= -5 && r.top < innerHeight - 100; });
  await foto("3-acceso");

  await ir("chat");
  await p.locator('.pu button[aria-label="Añadir mi-tienda"]').click();
  const seguir = p.locator(".proy-dlg button", { hasText: "Empezar una conversación" });
  await seguir.waitFor();
  await foto("4-anadido");
  await seguir.click();
  await p.waitForSelector(".c-empresas .chip");
  out.elegido = await elegidos();
  out.tarjeta.push(await tarjeta());
  await foto("5-conversacion");
  out.cuerpo = await enviar("hola");
  await p.waitForSelector(".turno");
  await p.locator(".tel-tarjeta").waitFor();
  out.tarjeta.push(await tarjeta());
  await foto("5b-tarjeta");
  await p.locator(".tel-tarjeta button", { hasText: "No, gracias" }).click();
  await p.locator(".tel-tarjeta").waitFor({ state: "hidden" });

  await volver();
  await p.locator("button:visible", { hasText: /^Nueva$/ }).first().click();
  await p.fill(".c-componer textarea", "no me borres");
  await p.locator(".c-anadir").click();
  await p.locator(".proy-ruta").fill("/no/existe");
  await p.locator(".proy-otra button").click();
  await p.waitForFunction(() => /existe/.test(document.querySelector(".proy-error").textContent));
  out.error = await p.locator(".proy-error").textContent();
  await foto("6-error");
  await p.locator(".proy-ruta").fill(otra);
  await p.locator(".proy-ruta").press("Enter");
  await seguir.click();
  out.enNueva = await p.locator(".c-empresas .chip").allTextContents();
  out.elegidoTras = await elegidos();
  out.borrador = await p.locator(".c-componer textarea").inputValue();
  await foto("7-nueva-con-proyecto");
  await volver();
  out.guia = await p.locator(".pu").count();
  await foto("8-lista");
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
