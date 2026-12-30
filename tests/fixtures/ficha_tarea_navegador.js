// La ficha de una tarea: lo principal a la vista, lo demás plegado, y la prioridad siempre editable.
// Uso: node ficha_tarea_navegador.js <playwright> <url> <capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: movil ? 844 : 860 }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" })).newPage();
  p.setDefaultTimeout(15000);
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  const foto = async (n) => { await p.waitForTimeout(350); await p.screenshot({ path: `${carpeta}/tarea-${n}-${ancho}.png` }); };
  const abrir = async (id) => { await p.goto(base + "#" + id); await p.reload(); await p.waitForSelector(".sheet .tk-caja"); };
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");

  await abrir("PAN-12");
  await p.waitForSelector(".tk-obj select");
  await foto("1-ia");
  out.abiertos = await p.locator(".tk-f[open]").count();
  out.texto = await p.locator(".tk-txt").isVisible();
  const cuerpo = () => p.evaluate(() => document.querySelector(".sh-body").scrollHeight);
  out.alto = await cuerpo();
  await p.locator('.sheet [data-sel="priority"]').selectOption("1");
  await p.waitForSelector(".toast.undo");
  out.prioridad = await p.locator(".tk-pas .tk-v").first().textContent();
  await foto("2-prioridad");
  await p.locator(".tk-mas").first().click();
  out.trasVerMas = await p.locator(".tk-txt").isVisible();
  for (const s of await p.locator(".tk-f > summary").all()) await s.click();
  out.pliegues = await p.locator(".tk-f > summary b").allTextContents();
  await p.evaluate(() => SBT.recargar()); // un repintado no los cierra
  await p.waitForTimeout(500);
  out.siguen = await p.locator(".tk-f[open]").count();
  await foto("3-todo");
  await p.evaluate(() => { document.querySelector(".tk-lista").scrollIntoView(); });
  await foto("4-pliegues");
  await p.locator(".tk-rel button").first().click();
  await p.waitForFunction(() => document.querySelector("#sh-title").textContent.includes("Catálogo"));
  out.otraPlegada = await p.locator(".tk-f[open]").count();
  await abrir("PAN-20");
  await foto("5-hecha");
  await abrir("PAN-30");
  await p.locator('[data-act="tkfechas"]').click();
  await p.locator('[data-tf="due"]').waitFor();
  await foto("6-mia");
  out.masSobra = await p.locator('[data-act="tktexto"]').isVisible();
  out.cabe = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
