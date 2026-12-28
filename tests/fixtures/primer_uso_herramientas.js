// Primer uso: el paso «Elige tus herramientas». Cada fila lleva a donde se cambia y el idioma se elige aquí.
// Uso: node primer_uso_herramientas.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const foto = async (n) => { await p.waitForTimeout(350); await p.screenshot({ path: `${carpeta}/herramientas-${ancho}-${n}.png` }); };
  const ir = async (vista) => { await p.locator(`[data-view="${vista}"]:visible`).first().click(); if (!movil) await p.mouse.move(900, 500); };
  // La bienvenida va antes que la guía: aquí ya se saltó (se prueba en `bienvenida_navegador.js`).
  await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  const abrir = async () => {
    const c = p.locator('.pu .pu-cab[aria-controls="pu-herramientas"]');
    await c.waitFor();
    if ((await c.getAttribute("aria-expanded")) !== "true") await c.click();
    await p.locator('.pu-eleccion[data-eleccion="gmail"]').waitFor();
  };
  await abrir();
  await foto("0-paso");
  const out = { filas: await p.locator(".pu-eleccion").evaluateAll((l) => l.map((n) => n.dataset.eleccion)), destinos: {} };
  const destino = { agente: ".aj", voz: ".aj", imagenes: ".in-cuerpo, .integraciones, [class^='in-']", gmail: '[role="dialog"]' };
  for (const [id, donde] of Object.entries(destino)) {
    await p.locator(`.pu-eleccion[data-eleccion="${id}"] .pu-enlace`).click();
    out.destinos[id] = await p.locator(donde).locator("visible=true").first().waitFor().then(() => true, () => false);
    await foto(`1-${id}`);
    if (id === "imagenes") out.comparativa = await p.waitForFunction(() => { const c = document.querySelector(".in-comparar"); return !!c && c.getBoundingClientRect().top < innerHeight / 2; }).then(() => true, () => false);
    if (id === "gmail") await p.keyboard.press("Escape");
    await ir("chat");
    await abrir();
  }
  // Volver enseguida de Ajustes: lo elegido allí se ve ya, sin esperar a que caduque la lectura.
  const voz = p.locator('.pu-eleccion[data-eleccion="voz"]');
  await p.route("**/api/voz/config", (r) => r.fulfill({ json: { opciones: [{ activo: true, tipo: "nube", nombre: "Voz de prueba" }] } }));
  await voz.locator(".pu-enlace").click();
  await ir("chat");
  await abrir();
  out.alVolver = await voz.locator(".pu-v", { hasText: "Voz de prueba" }).waitFor({ timeout: 3000 }).then(() => true, () => false);
  await quitar(p, "**/api/voz/config");
  await p.route("**/api/idioma", (r) => r.fulfill({ status: 500, body: "" }));
  await p.locator('.pu-idiomas button[lang="en"]').click();
  out.fallo = await p.locator('.pu [role="alert"]').innerText();
  await quitar(p, "**/api/idioma");
  await Promise.all([p.waitForNavigation(), p.locator('.pu-idiomas button[lang="en"]').click()]);
  await p.locator('.pu-eleccion[data-eleccion="gmail"]').waitFor(); // vuelve con el paso abierto
  out.idioma = await p.evaluate(() => document.documentElement.lang);
  out.abierto = (await p.locator('.pu-cab[aria-expanded="true"] .pu-t').innerText()).trim();
  await foto("2-en");
  await p.getByRole("button", { name: "Keep these" }).click();
  out.hecho = (await p.locator('.pu-paso.hecho .pu-cab[aria-controls="pu-herramientas"]').count()) === 1;
  out.foco = await p.evaluate(() => (document.activeElement.closest(".pu-cab") || {}).ariaExpanded || "");
  // Con el paso ya hecho, cambiar el idioma lo deja abierto.
  await p.locator('.pu .pu-cab[aria-controls="pu-herramientas"]').click();
  await Promise.all([p.waitForNavigation(), p.locator('.pu-idiomas button[lang="es"]').click()]);
  out.sigueAbierto = await p.locator('.pu-eleccion[data-eleccion="gmail"]').waitFor({ timeout: 5000 }).then(() => true, () => false);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
