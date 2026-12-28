// El menú «/» del chat y la skill usada, en móvil y escritorio.
// Uso: node skills_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  for (const [nombre, opciones] of [["movil", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }], ["pc", { viewport: { width: 1280, height: 860 }, colorScheme: "dark" }]]) {
    const p = await (await b.newContext(opciones)).newPage();
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { timeout: 15000 });
    await p.locator('[data-view="chat"]:visible').first().click();
    const abrir = (t) => p.locator(".c-ses", { hasText: t }).click();
    await abrir("Charla con");
    await p.waitForSelector("details.tool.skill");
    const x = (out[nombre] = {});
    x.pedida = await p.locator(".t-cmd").innerText();
    x.usada = (await p.locator("details.tool.skill > summary").innerText()).replace(/\s+/g, " ").trim();
    x.otrasHerramientas = await p.locator("details.tool:not(.skill):visible").count();
    const ta = p.locator(".c-componer textarea"), menu = p.locator(".sk-menu");
    const nombres = async () => { await p.waitForTimeout(200); return p.locator(".sk-fila b").allInnerTexts(); };
    await ta.click();
    await ta.pressSequentially("/");
    await p.waitForSelector(".sk-fila");
    x.todas = await nombres();
    x.cabe = await menu.evaluate((m) => { const r = m.getBoundingClientRect(); return r.top >= 0 && r.left >= 0 && r.right <= innerWidth && document.documentElement.scrollWidth <= innerWidth; });
    await p.screenshot({ path: `${carpeta}/skills-${nombre}.png` });
    await ta.pressSequentially("d");
    x.filtradas = await nombres();
    if (nombre === "pc") {
      await ta.press("Escape");
      x.trasEsc = { cuadro: await ta.inputValue(), menu: await menu.isVisible() };
      await ta.fill("");
      await ta.pressSequentially("/d");
      await ta.press("ArrowDown");
      await ta.press("Enter");
    } else await p.locator(".sk-fila", { hasText: "/decidir-puerta" }).tap();
    x.puesta = { cuadro: await ta.inputValue(), menu: await menu.isVisible(), foco: await ta.evaluate((t) => document.activeElement === t) };
    if (nombre === "pc") {
      await ta.fill("/calcular");
      await ta.press("Enter");
      await p.waitForFunction(() => !document.querySelector(".c-componer textarea").value);
    }
    await ta.fill("");
    if (nombre === "movil") await p.locator(".c-volver").click();
    await abrir("Charla sin");
    await p.waitForFunction(() => document.querySelector(".c-componer").dataset.clave === "sin");
    await ta.click();
    await ta.pressSequentially("/");
    await p.waitForSelector(".sk-fila");
    x.sinProyectoFilas = await nombres();
    x.logos = await p.locator(".sk-fila img.sk-logo").evaluateAll((l) => l.every((i) => i.complete && i.naturalWidth > 0));
    x.avisoAbierta = await p.locator(".sk-nota").count();
    if (nombre === "pc") { // coincide solo por su descripción: Enter la elige, no envía el texto
      await ta.fill("/contratos");
      await ta.press("Enter");
      x.porDescripcion = await ta.inputValue();
      await ta.fill("/");
    }
    if (nombre === "movil") continue;
    // Enviar cierra el aviso, y tras Esc y enviar el menú vuelve con la siguiente «/».
    await ta.press("Escape");
    await ta.pressSequentially("hola");
    await ta.press("Enter");
    await p.waitForFunction(() => !document.querySelector(".c-componer textarea").value);
    x.avisoTrasEnviar = await menu.isVisible();
    await ta.pressSequentially("/");
    x.vuelveTrasEnviar = await menu.isVisible();
    await ta.fill("");
    // Conversación nueva sin proyecto: el aviso no tapa los proyectos y, al elegir uno, salen sus skills.
    await p.getByRole("button", { name: "Nueva", exact: true }).click();
    const chip = (t) => p.locator(".c-empresas .chip", { hasText: t }).first();
    await p.locator(".c-proy-mas").click();
    await p.locator(".c-proy-menu button", { hasText: "Sin proyecto" }).click();
    await ta.click();
    await ta.pressSequentially("/");
    await p.waitForFunction(() => /Elige/.test((document.querySelector(".sk-nota") || {}).textContent || ""));
    x.sinProyecto = await p.locator(".sk-nota").innerText();
    await p.screenshot({ path: `${carpeta}/skills-nueva.png` });
    await chip("Demo").click({ timeout: 3000 });
    await ta.click();
    await p.waitForSelector(".sk-fila");
    x.nueva = (await nombres()).length;
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
