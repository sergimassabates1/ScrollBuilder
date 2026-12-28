// «En directo»: las tareas atascadas, con su porqué y el botón que las desatasca.
// Uso: node atascos_navegador.js <playwright> <url> <capturas> <ancho> <idioma>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho, idioma] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const out = {};
  const abrir = () => p.evaluate(() => document.querySelectorAll("#content details").forEach((d) => { d.open = true; }));

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => SBT.setView("directo"));
  await p.waitForSelector("#dx-sec-runs", { state: "attached" });
  await abrir();
  await p.waitForSelector(".dxr-porque");
  out.titulo = await p.textContent(".dxr-h3");
  out.cifra = (await p.locator(".dx-flag.stale", { hasNotText: "24" }).first().innerText()).replace(/\s+/g, " ").trim();
  out.porques = await p.locator(".dxr-porque").allTextContents();
  const todas = p.locator('[data-dxr="todas"]'); // en el móvil solo salen las primeras
  if (await todas.count()) await todas.click();
  out.botones = await p.locator('[data-dxr="desatascar"]').allTextContents();
  await p.locator(".dxr-sinh").evaluate((e) => e.scrollIntoView({ block: "nearest" })); // la vista se repinta sola
  await p.waitForTimeout(400);
  await p.screenshot({ path: `${carpeta}/atascos-${ancho}-${idioma}.png` });
  out.repetidas = await p.locator("#dx-attn .dx-fila").count(); // la fallida no sale dos veces
  out.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  // «1 fallida» lleva a la lista donde está, aunque haya otra tarea esperando algo
  out.fallida = await p.locator(".dx-flag.bad").getAttribute("data-id");
  // Sin conexión, el botón lo dice con palabras
  await ctx.setOffline(true);
  await p.locator('[data-dxr="desatascar"][data-id="D-2"]').click();
  await p.waitForSelector(".dxr-err");
  out.sinRed = await p.locator(".dxr-err").first().innerText();
  await ctx.setOffline(false);
  await p.locator('[data-dxr="desatascar"][data-id="D-2"]:not([disabled])').click();
  await p.waitForFunction(() => !document.querySelector('[data-dxr="desatascar"][data-id="D-2"]'));
  out.quedan = await p.locator('[data-dxr="desatascar"]').count();
  // «Cerrar» quita la fila y deja un aviso con «Deshacer», que la devuelve
  const cerrar = '[data-dxr="desatascar"][data-id="D-8"]';
  await p.locator(cerrar).click();
  await p.waitForSelector(cerrar, { state: "detached" });
  out.aviso = (await p.locator(".toast.undo span").innerText()).trim();
  await p.screenshot({ path: `${carpeta}/atascos-cerrar-${ancho}-${idioma}.png` });
  await p.locator(".toast.undo button").click();
  await p.waitForSelector(cerrar);
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
