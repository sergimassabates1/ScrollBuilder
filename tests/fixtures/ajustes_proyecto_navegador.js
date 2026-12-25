// Ajustes › «Por proyecto» con clics de verdad: guardar permisos con el cursor en un campo, ver un cambio
// hecho en otra ventana y los avisos de las imágenes que no entran.
// Uso: node ajustes_proyecto_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 900 }, hasTouch: movil, isMobile: movil });
  const errores = [];
  const abrir = async (entrar) => {
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    if (entrar) {
      await p.fill('input[name="usuario"]', usuario);
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
    }
    await p.waitForSelector("[data-view]", { state: "attached" });
    await p.waitForFunction(() => window.SBT);
    await p.evaluate(() => window.SBT.setView("ajustes"));
    await p.waitForSelector('.pp [data-bloque="git"]');
    await p.waitForTimeout(600);
    return p;
  };
  const p = await abrir(true);

  const op = (c, v) => `.pp .pp-gfila[data-c="${c}"] .aj-op[data-op="${v}"]`;
  const guardar = async (pag) => {
    await pag.click('.pp [data-bloque="git"] .pp-guardar');
    await pag.waitForSelector('.pp [data-bloque="git"] .aj-aviso.ok');
  };
  const pantalla = (pag) => pag.evaluate(() => ({
    ...Object.fromEntries(["push", "pr", "merge"].map((c) => [c, document.querySelector(`.pp .pp-gfila[data-c="${c}"] .aj-op.on`).dataset.op])),
    remoto: document.querySelector('.pp [data-bloque="git"] input.pp-input').value,
  }));
  const res = {};

  // con el cursor en «Remoto», «No» en «Subir ramas» y «Guardar»
  await p.fill('.pp [data-bloque="git"] input.pp-input', "upstream");
  res.contadorAlEscribir = await p.textContent('.pp [data-bloque="git"] .pp-bcab .pp-nota');
  await p.click(op("push", "no"));
  await guardar(p);
  res.desdeRemoto = await pantalla(p);
  // con el cursor en la identidad, «No» en «Abrir PRs» y «Guardar»
  await p.fill(".pp .pp-area", "Sobrio");
  await p.click(op("pr", "no"));
  await guardar(p);
  res.desdeIdentidad = await pantalla(p);
  await p.click('.pp [data-bloque="ide"] .pp-guardar');
  await p.waitForSelector('.pp [data-bloque="ide"] .aj-aviso.ok');
  await p.screenshot({ path: `${carpeta}/permisos-${ancho}.png`, fullPage: true });

  // otra ventana enciende «Subir ramas»: esta lo ve sin recargar
  const otra = await abrir(false);
  await otra.click(op("push", "yes"));
  await guardar(otra);
  await otra.close();
  await p.bringToFront();
  await p.waitForSelector(`${op("push", "yes")}.on`);

  // lo que no entra se dice
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
  const foto = (n, buffer = png) => ({ name: n, mimeType: "image/png", buffer });
  const aviso = async (ficheros) => {
    await p.setInputFiles('.pp [data-bloque="ide"] input[type="file"]', ficheros);
    await p.waitForSelector('.pp [data-bloque="ide"] .aj-aviso.mal');
    await p.waitForTimeout(500);
    return p.textContent('.pp [data-bloque="ide"] .aj-aviso');
  };
  res.grande = await aviso([foto("grande.png", Buffer.alloc(20 * 1024 * 1024 + 1)), foto("vale.png")]);
  res.svg = await aviso([{ name: "dibujo.svg", mimeType: "image/svg+xml", buffer: Buffer.from("<svg/>") }]);
  res.demasiadas = await aviso(Array.from({ length: 12 }, (_, i) => foto(`f${i}.png`)));
  res.imagenes = await p.locator(".pp .pp-ide-img").count();

  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
