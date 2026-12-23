// Ajustes → Voz en un navegador real, en un móvil: se elige el idioma del dictado y «Repasar al parar» y, al recargar,
// siguen puestos. Uso: node voz_ajustes_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  const abrir = async () => {
    await p.evaluate(() => { window.SBAJ.ir("voz"); window.SBT.setView("ajustes"); });
    await p.waitForSelector(".vz-idioma select", { timeout: 10000 });
  };
  const elegidos = () => p.$$eval(".vz-idioma select", (ss) => ss.map((s) => s.value));
  const out = {};
  await abrir();
  out.antes = await elegidos();
  out.idiomas = await p.$$eval(".vz-idioma label:first-child option", (os) => os.map((o) => o.value));
  // Lo que se ve al entrar, con la fila de palabras plegada.
  out.controles = await p.evaluate(() => ({
    botones: [...document.querySelectorAll(".vz-aj button")].filter((x) => x.checkVisibility()).length,
    modelos: document.querySelectorAll(".vz-ajitem").length,
    graficos: document.querySelectorAll(".vz-aj .pa-plegado").length,
    abierto: document.querySelector(".vz-voc-det").open,
  }));
  await p.screenshot({ path: `${carpeta}/voz-ajustes-plegado.png` });
  await p.selectOption(".vz-idioma select >> nth=0", "es");
  await p.waitForSelector(".vz-res .ok");
  if (out.antes.length > 1) {
    await p.selectOption(".vz-idioma select >> nth=1", "si");
    await p.waitForSelector(".vz-idioma >> text=Afinando el texto");
  }
  await p.click(".vz-voc-det > summary");
  const apuntar = async (termino, alias) => {
    await p.fill('.vz-voc input[name="termino"]', termino);
    await p.fill('.vz-voc input[name="alias"]', alias);
    await p.click(".vz-voc-ok");
    await p.waitForSelector(`.vz-voc-fila >> text=${termino}`);
  };
  await apuntar("mini PC", "Minecraft, mini pez");
  await apuntar("Kubernetes", "");
  await apuntar("sobra", "");
  await p.click('.vz-voc-quitar[aria-label="Quitar sobra"]');
  await p.waitForSelector('.vz-voc-quitar[aria-label="Quitar sobra"]', { state: "detached" });
  await p.reload();
  await abrir();
  out.despues = await elegidos();
  await p.click(".vz-voc-det > summary");
  out.vocabulario = await p.$$eval(".vz-voc-fila .vz-voc-t", (fs) => fs.map((f) => f.innerText.replace(/\n+/g, " | ")));
  out.desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  await p.screenshot({ path: `${carpeta}/voz-ajustes.png` });
  await p.setViewportSize({ width: 1280, height: 800 });
  await p.screenshot({ path: `${carpeta}/voz-ajustes-escritorio.png` });
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
