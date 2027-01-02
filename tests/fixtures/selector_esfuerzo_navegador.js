// El deslizador de esfuerzo tocado con el dedo (390) y el ratón (1280), sobre una conversación con Opus en Auto.
// Uso: node selector_esfuerzo_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  for (const ancho of [390, 1280]) {
    const movil = ancho < 761;
    const ctx = await b.newContext({ viewport: { width: ancho, height: 844 }, hasTouch: movil, isMobile: movil, reducedMotion: "reduce" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("chat"));
    await p.locator(".c-ses", { hasText: `Charla ${ancho}` }).click();
    await p.click(".c-opciones > summary");
    await p.waitForSelector(".nv-esfuerzo input");
    const o = {};
    const hoja = () => p.evaluate(() => [document.querySelector(".nv-parada.on").dataset.nivel, document.querySelector(".nv-esfuerzo output").textContent, document.querySelector(".nv-tarjeta.on b").textContent]);
    // Toca el paso `valor` del deslizador donde está dibujado.
    const tocar = async (valor) => {
      const c = await p.$eval(".nv-esfuerzo input", (x, i) => { const r = x.getBoundingClientRect(), medio = 8; return { x: r.x + medio + (r.width - 2 * medio) * (i / Number(x.max)), y: r.y + r.height / 2 }; }, valor);
      if (movil) await p.touchscreen.tap(c.x, c.y);
      else await p.mouse.click(c.x, c.y);
    };
    // La hoja se repinta cuando contesta el PATCH: se espera a lo que se va a leer, no un rato.
    const pintada = (dice, tarjeta) => p.waitForFunction(([d, t]) => document.querySelector(".nv-esfuerzo output").textContent === d && document.querySelector(".nv-tarjeta.on b").textContent === t, [dice, tarjeta]);
    o.auto = await hoja();
    const [req] = await Promise.all([p.waitForRequest((r) => r.method() === "PATCH"), tocar(2)]); // Auto, Bajo, Medio
    o.parche = req.postDataJSON();
    await pintada("Medio", "Opus · Medio");
    o.medio = await hoja();
    await Promise.all([p.waitForResponse((r) => r.request().method() === "PATCH"), tocar(3)]);
    await pintada("Alto", "Opus · Alto");
    o.antes = await hoja();
    // El cambio no se guarda: la hoja vuelve a lo que hay.
    await p.route(`**/api/sesiones/a${ancho}`, (r) => (r.request().method() === "PATCH" ? r.fulfill({ status: 409, contentType: "application/json", body: '{"detail":"ocupada"}' }) : r.continue()));
    await Promise.all([p.waitForResponse((r) => r.request().method() === "PATCH"), tocar(1)]);
    await pintada("Alto", "Opus · Alto");
    o.fallo = await hoja();
    o.boton = await p.$eval(".c-opciones > summary", (x) => x.title);
    await p.click(".c-opc-x");
    // Otra tarjeta del nivel no olvida el nivel; un modelo sin nivel no deja el hueco de las tarjetas.
    await p.click(".c-volver", { timeout: 2000 }).catch(() => null); // en ancho no está
    await p.getByRole("button", { name: /Nueva/ }).first().click();
    await p.click(".c-opciones > summary");
    await p.click('[data-nivel="medio"]');
    await p.locator(".nv-tarjeta:not(.on)").first().click();
    o.tarjeta = await p.evaluate(() => localStorage.getItem("sb.nivel5"));
    await p.click(".c-concreto > summary");
    await p.locator('.c-modelos [data-modelo="fable"]').click();
    await p.evaluate(() => localStorage.removeItem("sb.nivel5"));
    o.hueco = await p.$eval(".c-niveles", (x) => (x.querySelector(".nv-tarjeta") ? "con tarjetas" : x.style.minHeight));
    out[ancho] = o;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
