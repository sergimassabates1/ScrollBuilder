// Ajustes › Comprobaciones, «En este ordenador»: pulsar, ver qué falla y encenderlo. Uso: node ajustes_comprobar_navegador.js
// <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 760;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 844 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(20000);
  const errores = [], res = {};
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => window.SBT);
  await p.waitForTimeout(800);
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.waitForSelector(".ci", { state: "attached" });
  const panel = p.locator(".ci");
  const foto = async (n) => { await panel.screenshot({ path: `${carpeta}/comprobar-${n}-${ancho}.png` }); };
  const frase = (t) => p.waitForFunction((x) => (document.querySelector(".co-como b") || {}).textContent === x, t);
  // El panel pide sus datos cuando se queda a la vista, y lo de arriba de Ajustes llega después y lo empuja:
  // se vuelve a él, como haría una persona, hasta que salen los proyectos.
  await p.waitForFunction(() => { document.querySelector(".ci").scrollIntoView({ block: "start" }); return document.querySelector(".ci-tab"); }, null, { polling: 200 });
  await p.locator(".ci-tab", { hasText: "Mi tienda" }).click();
  await p.locator('.ci-tab.on:has-text("Mi tienda")').waitFor();
  await frase("Sin comprobar todavía");
  const alto = await p.evaluate(() => document.querySelector(".ci").offsetHeight);
  await p.setViewportSize({ width: Number(ancho), height: alto + 700 });
  await panel.scrollIntoViewIfNeeded();
  await foto("1-antes");
  await p.getByRole("button", { name: "Comprobar ahora" }).click();
  await frase("Todo funciona");
  await foto("2-bien");
  await p.locator(".ci-tab", { hasText: "Club de lectura" }).click();
  await frase("Sin comprobar todavía");
  await p.getByRole("button", { name: "Comprobar ahora" }).click();
  await frase("Comprobando…");
  await p.getByRole("button", { name: "Parar" }).waitFor();
  await foto("3-en-marcha");
  await frase("Algo falla");
  res.plegado = await p.evaluate(() => !document.querySelector(".co-det").open);
  await p.locator(".co-det summary").click();
  res.detalle = await p.textContent(".co-det pre");
  await p.locator(".co-solo input").click();
  await p.waitForFunction(() => { const x = document.querySelector(".co-solo input"); return x.checked && !x.disabled; });
  await p.waitForTimeout(300);
  await foto("4-falla");
  res.abierto = await p.evaluate(() => document.querySelector(".co-det").open);
  res.desborda = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
