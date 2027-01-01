// Ajustes › «Comprobaciones (CI)» en un navegador: nada se pide hasta abrirlo, y cada proyecto enseña lo suyo.
// Uso: node ajustes_ci_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 760;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 844 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(20000);
  const errores = [], pedidas = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("request", (r) => { if (r.url().includes("/api/ci")) pedidas.push(r.url()); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT);
  await p.waitForTimeout(800);
  const res = { antesDeAbrir: pedidas.length };
  await p.evaluate(() => window.SBT.setView("ajustes"));
  await p.waitForSelector(".ci", { state: "attached" });
  await p.waitForTimeout(1200);
  // Con Ajustes abierto pero el panel más abajo de la pantalla, todavía nada.
  res.debajo = await p.evaluate(() => document.querySelector(".ci").getBoundingClientRect().top > window.innerHeight);
  res.sinVerlo = pedidas.length;
  await p.locator(".ci").scrollIntoViewIfNeeded();
  await p.waitForSelector(".ci .ci-cifras"); // sin elegir: el primero con GitHub
  res.texto = await p.evaluate(() => document.querySelector(".ci").innerText);
  res.desborda = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  res.botones = await p.evaluate(() => [...document.querySelectorAll(".ci button")].map((x) => x.textContent));
  // La sección entera en una ventana alta, para que no la tape nada fijo.
  const alto = await p.evaluate(() => document.querySelector(".ci").offsetHeight);
  await p.setViewportSize({ width: Number(ancho), height: alto + 300 });
  await p.locator(".ci").scrollIntoViewIfNeeded();
  await p.locator(".ci").screenshot({ path: `${carpeta}/ci-${ancho}.png` });
  await p.locator(".ci .ci-tab", { hasText: "Sin GitHub" }).click();
  // «En este ordenador» llega antes que la respuesta de /api/ci: hay que esperar también a que deje de cargar.
  await p.waitForFunction(() => !document.querySelector(".ci .ci-cifras, .ci .ci-cuerpo .loading") && document.querySelector(".ci .co-como"));
  res.sinRepo = await p.evaluate(() => document.querySelector(".ci").innerText);
  await p.locator(".ci").screenshot({ path: `${carpeta}/ci-sin-repo-${ancho}.png` });
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
