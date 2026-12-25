// Encender el reporte semanal, leerlo, montar un árbol de mes y semana y colgar una tarea.
// Uso: node reportes_objetivos_navegador.js <ruta de playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, colorScheme: movil ? "dark" : "light" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const foto = async (n) => { await p.waitForTimeout(300); await p.screenshot({ path: `${carpeta}/${n}-${ancho}.png` }); };
  const cabe = () => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  const out = {};

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");

  await p.evaluate(() => BandejaExt.irA("reportes"));
  const sw = p.getByRole("switch", { name: "Reporte semanal de Demo" });
  await sw.waitFor();
  out.deSerie = await sw.getAttribute("aria-checked");
  await foto("1-reportes-apagados");
  await sw.click();
  await p.waitForSelector(".rep-rep .rep-resumen");
  out.titular = await p.locator(".rep-rep summary b").textContent();
  await foto("2-reporte");
  out.paraVer = await p.locator(".rep-rep .rep-vistas a").count();
  out.sobran = await p.locator(".rep-rep .rep-bloque", { hasText: "Para ver" }).locator(".rep-nota").count();
  const alto = async (l) => (await p.getByRole("switch", { name: `Reporte ${l} de Demo` }).boundingBox()).y;
  out.alineados = (await alto("semanal")) === (await alto("mensual"));
  out.anchoReportes = await cabe();
  out.objetivo = await p.locator(".rep-rep .rep-obj").first().textContent();

  await p.evaluate(() => BandejaExt.irA("objetivos"));
  await p.getByRole("textbox", { name: "Objetivo del mes en Demo" }).fill("Vender las primeras 10 unidades");
  await p.locator(".obj-nuevo .obj-alta button").click();
  await p.getByRole("button", { name: "+ Semana" }).click();
  await p.getByRole("textbox", { name: "Objetivo de la semana en Demo" }).fill("Página de compra publicada");
  await p.locator(".obj-o.mes .obj-alta button").click();
  await p.waitForSelector(".obj-o.semana");
  await p.locator(".obj-sueltas summary").click();
  await p.getByRole("combobox", { name: "Objetivo de Escribir el correo de aviso" }).selectOption({ label: "Semana: Página de compra publicada" });
  await p.waitForSelector(".obj-o.mes .obj-tarea");
  out.mes = await p.locator(".obj-o.mes > .obj-cab .obj-n").textContent();
  await foto("3-objetivos");
  out.anchoObjetivos = await cabe();

  await p.locator(".obj-o.semana .obj-abrir").first().click();
  const ficha = p.locator(".sheet .obj-ficha select");
  await ficha.waitFor();
  out.ficha = await ficha.evaluate((s) => s.selectedOptions[0].textContent);
  await foto("4-ficha");
  out.repetido = await p.locator(".sheet .props > .k:visible", { hasText: /^Objetivo$/ }).count();

  // El PC falla al guardar: el desplegable vuelve a lo de antes y la ficha lo dice.
  await p.route("**/api/arbol-tarea/**", (r) => r.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await ficha.selectOption("");
  await p.waitForSelector(".sheet .obj-ficha [role=alert]");
  out.trasFallo = await ficha.evaluate((s) => s.selectedOptions[0].textContent);
  out.aviso = await p.locator(".sheet .obj-ficha [role=alert]").textContent();
  await foto("5-ficha-fallo");

  // El reporte se abre en un chat: el primer mensaje va a la ruta del reporte, que le da el contexto.
  await p.keyboard.press("Escape");
  await p.evaluate(() => BandejaExt.irA("reportes"));
  await p.getByRole("button", { name: "Preguntar en un chat" }).first().click();
  const cuadro = p.locator("textarea:visible").last();
  await cuadro.fill("¿Qué falta?");
  await foto("6-chat");
  // La primera respuesta se pierde: la web reintenta sola y el PC no puede preguntar dos veces.
  let intentos = 0;
  await p.route(/\/preguntar$/, async (r) => {
    if (intentos++ === 0) { await r.fetch(); return r.abort("connectionreset"); }
    return r.continue();
  });
  const enviado = p.waitForResponse((r) => /\/api\/informes\/.+\/preguntar$/.test(r.url()) && r.ok());
  await cuadro.press(movil ? "Control+Enter" : "Enter");
  await enviado;
  out.intentos = intentos;
  await foto("7-chat-enviado");
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
