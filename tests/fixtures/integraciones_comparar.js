// La comparativa de modelos a la vista en Integraciones, a 375 y 1280 px.
// Uso: node integraciones_comparar.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], vistas: {} };
  for (const ancho of [375, 1280]) {
    const movil = ancho < 761;
    const ctx = await b.newContext({ viewport: { width: ancho, height: movil ? 812 : 900 }, isMobile: movil, hasTouch: movil, reducedMotion: "reduce" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    // Guardar prueba la clave contra el proveedor: aquí es falsa y no debe salir del equipo.
    await p.route("**/probar", (ruta) => ruta.fulfill({ contentType: "application/json", body: '{"ok":true,"mensaje":"Conectado."}' }));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("integraciones"));
    const r = (out.vistas[ancho] = {});
    const ver = async (tipo, boton) => {
      if (boton) await p.click(`.in-comparar-tabs button[data-tipo="${tipo}"]`);
      await p.locator(`.in-comparar .pa[data-grafico="${tipo}"] .pa-svg .pa-etiqueta`).first().waitFor();
      await p.waitForTimeout(200);
      r[tipo] = await p.evaluate(() => ({
        visibles: [...document.querySelectorAll(".in-comparar .pa")].filter((n) => n.getBoundingClientRect().width > 0).length,
        desborda: document.documentElement.scrollWidth > innerWidth + 1,
      }));
      await p.locator(".in-comparar").screenshot({ path: `${carpeta}/comparar-${tipo}-${ancho}.png` });
    };
    await ver("imagen", false);
    await ver("codigo", true);
    await ver("imagen", true);
    // Tocar un modelo en la página, guardarlo y ver que la ficha y la página marcan ese mismo.
    const elegidos = (raiz) => p.$$eval(`${raiz} .pa[data-grafico="imagen"] .pa-punto.elegido`, (n) => n.map((e) => e.dataset.id));
    const punto = movil ? "google/gemini-nano-banana-2.1" : "meta/muse-image-2";
    await p.locator(`.in-comparar .pa-punto[data-id="${punto}"]`).dispatchEvent("click");
    await p.locator(".in-hoja .pa-plegado > summary").click();
    await p.locator(".in-hoja .pa-punto.elegido").waitFor({ state: "attached" });
    const hoja = await elegidos(".in-hoja");
    await p.fill(".in-hoja input.in-clave", "sk-prueba-0000000000000000");
    await p.click(".in-hoja .in-guardar");
    await p.waitForFunction((id) => !!document.querySelector(`.in-comparar .pa-punto.elegido[data-id="${id}"]`), punto);
    out[`elegido-${ancho}`] = { tocado: punto, hoja, pagina: await elegidos(".in-comparar") };
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
