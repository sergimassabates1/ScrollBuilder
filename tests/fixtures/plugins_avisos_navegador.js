// El aviso de un plugin: uno a la vez, encima del montón y del visor, con botones de 44 px.
// Uso: node plugins_avisos_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

const medir = (p) => p.evaluate(() => {
  const banda = document.querySelector(".pl-avisos"), r = banda.getBoundingClientRect();
  const encima = [...banda.querySelectorAll("button")].every((b) => { const c = b.getBoundingClientRect(); return b.contains(document.elementFromPoint(c.x + c.width / 2, c.y + c.height / 2)); });
  return {
    bandas: document.querySelectorAll(".pl-avisado").length, texto: banda.textContent, alto: Math.round(r.height),
    dentro: r.left >= 0 && r.right <= innerWidth, encima,
    botones: [...banda.querySelectorAll("button")].map((b) => Math.round(b.getBoundingClientRect().height)),
  };
});

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], medidas: {} };
  for (const [ancho, alto] of [[390, 844], [375, 667]]) {
    const ctx = await b.newContext({ viewport: { width: ancho, height: alto }, isMobile: true, hasTouch: true, reducedMotion: "reduce" });
    await ctx.addInitScript(() => { try { localStorage.setItem("sb-mazo-modo", "montones"); } catch (_) { /* sin almacenamiento */ } });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    const m = (out.medidas[ancho] = {});
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.locator(".pl-avisado").waitFor();
    const abrirMonton = async () => {
      await p.evaluate(() => window.SBT.setView("cartas"));
      await p.click('.cj-bloque[data-scope="demo"]');
      await p.locator(".cj-juego").waitFor();
      await p.waitForTimeout(300);
    };
    await abrirMonton();
    m.monton = await medir(p);
    await p.screenshot({ path: `${carpeta}/aviso-monton-${ancho}.png` });
    await p.evaluate(() => window.SBV.abrir({ id: "0".repeat(32), clase: "imagen", titulo: "Captura" }));
    await p.locator(".vis-full").waitFor();
    await p.waitForTimeout(300);
    m.visor = await medir(p);
    await p.screenshot({ path: `${carpeta}/aviso-visor-${ancho}.png` });
    // «Abrir» con el visor y el montón debajo: se cierran los dos y queda el plugin.
    await p.locator('.pl-avisos button:has-text("Abrir")').click();
    await p.waitForFunction(() => !document.querySelector(".vis-full, .cj-juego") && window.SBT.vista().startsWith("p-"));
    await p.waitForTimeout(1200); // que el «atrás» de los dos no lo devuelva a la vista anterior
    m.abierto = await p.evaluate(() => window.SBT.vista());
    m.despues = await medir(p);
    await p.screenshot({ path: `${carpeta}/aviso-uno-${ancho}.png` });
    await p.locator('.pl-avisos button:has-text("Entendido")').click();
    m.final = await p.locator(".pl-avisado").count();
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
