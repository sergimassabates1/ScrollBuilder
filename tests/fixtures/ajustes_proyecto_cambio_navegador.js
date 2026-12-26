// Ajustes › «Por proyecto»: llega un cambio con el cursor en un campo aún sin tocar y luego se escribe y se
// guarda. Lo escrito no se pierde y el segundo «Guardar» no pisa lo otro que cambió.
// Uso: node ajustes_proyecto_cambio_navegador.js <playwright> <url> <carpeta> <usuario>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, , usuario] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })).newPage();
  p.setDefaultTimeout(30000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT);
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.waitForSelector('.pp [data-bloque="git"]');
  await p.waitForTimeout(600);

  const res = {};
  for (const [bloque, selector, texto] of [["git", 'input[aria-label="Remoto de git"]', "upstream"], ["ide", ".pp-area", "Verde y sin sombras"]]) {
    const campo = p.locator(`.pp [data-bloque="${bloque}"] ${selector}`);
    const guardar = p.locator(`.pp [data-bloque="${bloque}"] .pp-guardar`);
    await campo.click(); // el cursor, sin tocar nada
    const llega = p.waitForResponse((r) => r.request().method() === "GET" && /\/api\/proyectos\/demo$/.test(r.url()));
    // Desde otro sitio: un permiso de git, que también cambia la versión que mira cada bloque
    await p.evaluate(async (ide) => {
      const d = await window.SBN.api("/api/proyectos/demo");
      if (ide) await window.SBN.api("/api/proyectos/demo/identidad", { metodo: "PUT", cuerpo: { if_version: d.versiones.scope, cambios: { texto: "De otra pestaña" } } });
      else await window.SBN.api("/api/proyectos/demo/git", { metodo: "PUT", cuerpo: { if_version: d.git.version, cambios: { push: false } } });
    }, bloque === "ide");
    await llega;
    await p.waitForTimeout(300);
    await p.keyboard.press("Control+A");
    await p.keyboard.type(texto);
    await guardar.click();
    await p.waitForSelector(`.pp [data-bloque="${bloque}"] .aj-aviso.mal`);
    const trasAviso = await campo.inputValue();
    if (await guardar.isEnabled()) { // sin borrador no hay nada que volver a guardar
      await guardar.click();
      await p.waitForSelector(`.pp [data-bloque="${bloque}"] .aj-aviso.ok`);
    }
    res[bloque] = { trasAviso, alFinal: await campo.inputValue() };
  }
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
