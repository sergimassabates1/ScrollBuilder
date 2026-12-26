// El asesor en un navegador: apagado de serie, encenderlo en Ajustes, abrir su conversación, preguntar y aceptar o
// descartar sus propuestas. Uso: node asesor_navegador.js <playwright> <url> <carpeta> <usuario> <ancho> <idioma>.
// Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho, idioma] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 760;
  const p = await (await b.newContext({ viewport: { width: Number(ancho), height: 900 }, hasTouch: movil, isMobile: movil })).newPage();
  p.setDefaultTimeout(20000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForFunction(() => window.SBT && document.documentElement.dataset.sbListo === "1");
  await p.evaluate(() => window.SBT.setView("ajustes"));
  const aj = p.locator(".as-aj");
  await aj.waitFor();
  const desborda = () => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  const foto = async (l, nombre) => { await l.evaluate((n) => n.scrollIntoView({ block: "center" })); await p.screenshot({ path: `${carpeta}/asesor-${nombre}-${idioma}-${ancho}.png` }); };
  const res = { apagado: await aj.innerText(), abrirApagado: await aj.locator(".as-abrir").count() };
  await aj.locator('[role="radiogroup"]').first().locator("button").nth(1).click();
  await aj.locator(".as-abrir").waitFor();
  res.encendido = await aj.innerText();
  res.desbordaAjustes = await desborda();
  await foto(aj, "ajustes");
  await aj.locator(".as-abrir").click();
  await p.waitForSelector(".c-cab", { state: "visible" });
  const cuadro = p.locator('textarea[placeholder*="Claude"]:visible').first();
  await cuadro.waitFor();
  await cuadro.fill("¿cómo va todo?");
  await cuadro.press(movil ? "Control+Enter" : "Enter");
  const tarjetas = p.locator(".as-prop.pendiente");
  await tarjetas.nth(2).waitFor();
  res.tarjetas = await p.locator(".as-prop").allInnerTexts();
  res.desbordaChat = await desborda();
  await foto(tarjetas.first(), "propuestas");
  // Entre decisión y decisión, un sondeo: ya ha llegado el aviso de que cambió la configuración del asesor.
  const [reparto, prioridad, otra] = [0, 1, 2].map((i) => p.locator(".as-prop").nth(i));
  const decidir = async (tarjeta, boton, estado) => {
    await tarjeta.locator(boton).click();
    await p.waitForFunction(() => !document.querySelector(".as-botones button:disabled"));
    await p.waitForResponse((r) => r.url().includes("/api/cambios"));
    await p.waitForTimeout(1000);
    if (!(await tarjeta.getAttribute("class")).includes(estado)) errores.push(`sin ${estado} a la primera: ${await tarjeta.innerText()}`);
  };
  await decidir(otra, ".btn:not(.pri)", "descartada");
  await decidir(reparto, ".btn.pri", "aceptada");
  await decidir(prioridad, ".btn.pri", "aceptada");
  res.despues = await p.locator(".as-prop").allInnerTexts();
  await foto(p.locator(".as-prop").first(), "decididas");
  // Al recargar, lo decidido sigue decidido.
  if (!errores.length) {
    await p.reload();
    await p.locator(".as-prop.aceptada").first().waitFor();
    res.trasRecargar = await p.locator(".as-prop.pendiente").count();
  }
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
