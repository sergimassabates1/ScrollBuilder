// La limpieza en la Bandeja y en Ajustes: aceptar, descartar y deshacer de un toque, sin desbordes.
// Uso: node limpieza_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho> <idioma>. Última línea: JSON.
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
  const cabe = () => p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  const foto = async (n, sel) => {
    // «En directo» se repinta y el nodo puede estar moviéndose: se lleva a la vista sin esperar a que se quede quieto
    await p.locator(sel).first().evaluate((n) => n.scrollIntoView({ block: "center" }));
    await p.waitForTimeout(300);
    await p.screenshot({ path: `${carpeta}/limpieza-${n}-${idioma}-${ancho}.png` });
  };
  const out = {};

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => SBT.setView("directo"));
  // Una línea plegada con la cuenta; se abre de un toque
  const linea = p.locator("#dx-sec-limpieza");
  await linea.locator("summary .sub", { hasText: "5" }).waitFor();
  await linea.locator("summary").click();
  const caja = linea.locator(".limp");
  await caja.locator(".limp-fila").first().waitFor();
  out.filas = await caja.locator(".limp-fila").count();
  out.texto = await caja.innerText();
  out.cabe = await cabe();
  await foto("directo", "#dx-sec-limpieza");

  // Un toque acepta, otro descarta; lo aceptado se deshace
  await caja.locator('.limp-fila[data-tarea="T-2"] .btn.pri').click();
  await caja.locator('.limp-fila[data-tarea="T-2"]').waitFor({ state: "detached" });
  await caja.locator('.limp-fila[data-tarea="T-7"] .btn:not(.pri)').click();
  await caja.locator('.limp-fila[data-tarea="T-7"]').waitFor({ state: "detached" });
  await caja.locator(".limp-hechas").click();
  await caja.locator(".limp-fila.hecha").waitFor();
  await foto("hecha", "#dx-sec-limpieza .limp-hechas");
  await caja.locator(".limp-fila.hecha button").click();
  await caja.locator(".limp-fila.hecha").waitFor({ state: "detached" });
  out.quedan = await caja.locator(".limp-fila").count();

  await p.evaluate(() => SBT.setView("ajustes"));
  const aj = p.locator("section.limp-aj");
  await aj.locator('[role="radio"]').first().waitFor();
  out.marcada = await aj.locator('[role="radio"][aria-checked="true"]').innerText();
  await aj.locator('[role="radio"]').nth(2).click();
  await aj.locator('[role="radio"]').nth(2).and(aj.locator(".on")).waitFor();
  out.ajustes = await aj.innerText();
  out.cabeAjustes = await cabe();
  await foto("ajustes", "section.limp-aj");
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
