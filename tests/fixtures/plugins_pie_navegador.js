// La franja fija de «Instalar» / «Actualizar ahora» no tapa «Leer las instrucciones» de la primera skill.
// Uso: node plugins_pie_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

// La línea y el botón, enteros a la vista y sin nada encima.
const medir = (ficha) => ficha.evaluate((d) => {
  const leer = d.querySelector(".pl-leer"), pie = d.querySelector(".pl-pie"), boton = pie.querySelector(".btn.pri");
  const entero = (x) => { const r = x.getBoundingClientRect(); return [r.top + 2, r.bottom - 2].every((y) => x.contains(document.elementFromPoint(r.x + 12, y))); };
  return { leer: entero(leer), boton: entero(boton), hueco: Math.round(pie.getBoundingClientRect().top - leer.getBoundingClientRect().bottom) };
});

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], medidas: {}, sinSkills: {} };
  for (const [ancho, alto] of [[390, 844], [375, 667], [1280, 860]]) {
    const movil = ancho < 761;
    const ctx = await b.newContext({ viewport: { width: ancho, height: alto }, isMobile: movil, hasTouch: movil, reducedMotion: "reduce" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("plugins"));
    // Cuántos recomendados haya esta semana baja o sube las fichas del catálogo: aquí se mide solo la franja.
    await p.addStyleTag({ content: ".pl-item[data-recomendado]{display:none}" });
    if (alto > 700) { // en la baja la ficha no cabe y subir la fila es lo correcto
      const llano = p.locator('.pl-item[data-repo="luz/bandeja-plugin-llano"]'), marco = p.locator(".scroll.montado-plugins");
      await llano.locator('button:has-text("Instalar")').waitFor();
      await marco.evaluate((c) => { c.scrollTop = 0; });
      await llano.locator(".pl-txt").evaluate((x) => x.click()); // sin el desplazamiento propio de Playwright
      await llano.locator(".pl-pie").waitFor();
      await p.waitForTimeout(300);
      out.sinSkills[`${ancho}x${alto}`] = await marco.evaluate((c) => c.scrollTop);
    }
    const nuevo = p.locator('.pl-item[data-repo="luz/bandeja-plugin-ayudas"]');
    await nuevo.locator('button:has-text("Instalar")').click();
    await nuevo.locator(".pl-leer").waitFor();
    await p.waitForTimeout(300);
    out.medidas[`instalar ${ancho}x${alto}`] = await medir(nuevo.locator(".pl-det"));
    await p.screenshot({ path: `${carpeta}/pie-instalar-${ancho}.png` });
    await p.click('.pl-tab:has-text("Instalados")');
    const viejo = p.locator('.pl-item[data-id="competidores"]');
    await viejo.locator('button:has-text("Actualizar")').click();
    await viejo.locator(".pl-leer").first().waitFor();
    await p.waitForTimeout(300);
    out.medidas[`actualizar ${ancho}x${alto}`] = await medir(viejo.locator(".pl-det"));
    await p.screenshot({ path: `${carpeta}/pie-actualizar-${ancho}.png` });
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
