// «Cifras» de «Lanza tu Marca» con un tema de una sola publicación. Uso: node … <ruta de playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1100, height: 700 }, reducedMotion: "reduce" });
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.getByRole("button", { name: "Cifras" }).or(p.getByRole("tab", { name: "Cifras" })).first().click();
  await p.locator(".temas p").waitFor();
  out.frase = await p.locator(".temas p").textContent();
  out.barras = await p.locator(".tema .corta").allTextContents();
  await p.screenshot({ path: `${carpeta}/lanza-cifras.png` });
  console.log(JSON.stringify(out));
  await b.close();
})();
