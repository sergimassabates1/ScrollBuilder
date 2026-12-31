// La carta «Resultado», «Esto no me lo preguntes» y el recordatorio que se decide, en un navegador real:
// node feed_resultado_navegador.js <playwright> <url> <carpeta de capturas> <idioma>
// Última línea: JSON con lo visto. Datos ficticios de test_web_feed_resultado_navegador.py.
const [, , PW, URL, OUT, IDIOMA] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 }, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  p.on("console", (m) => { if (m.type() === "error" && !/401/.test(m.text())) res.errores.push(m.text()); });
  await p.addInitScript(() => { window.__sbDeshacerMs = 1500; });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const post = (t) => p.locator(".cj-post", { hasText: t }).first();
  const foto = async (t, nombre) => {
    await post(t).evaluate((el) => el.scrollIntoView({ block: "start" }));
    await p.waitForTimeout(250);
    await p.screenshot({ path: `${OUT}/${IDIOMA}-${nombre}.png` });
  };
  const titulos = [["Informe de ventas", "resultado"], ["Elegir proveedor", "recordatorio"], ["botón principal", "pregunta"]];
  await p.locator(".cj-post", { hasText: "Informe de ventas" }).first().waitFor();
  for (const [t, n] of titulos) await foto(t, `${n}-1280`);
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(600);
  for (const [t, n] of titulos) await foto(t, `${n}-390`);
  res.alturas = [];
  for (const [t] of titulos) res.alturas.push(await post(t).evaluate((el) => el.getBoundingClientRect().height / window.innerHeight));
  res.texto = await post("Informe de ventas").innerText();
  // qué se hizo, solo tras «Ver más»
  await post("Informe de ventas").locator(".cj-post-mas").click();
  res.mas = await post("Informe de ventas").innerText();
  await foto("Informe de ventas", "resultado-abierto-390");
  await post("Informe de ventas").locator(".cj-post-mas").click();
  res.probar = (await post("Informe de ventas").locator(".cj-vivo.con-nombre").innerText()).trim();

  const envio = (parte) => p.waitForResponse((r) => r.url().includes(parte) && r.request().method() === "POST", { timeout: 20000 });
  // Comentar solo guarda: la carta sigue ahí, con lo escrito a la vista
  const informe = post("Informe de ventas");
  await informe.locator(".cj-comentar").click();
  await informe.locator(".cj-hoja .c-form textarea").fill("Me gustó");
  let r = envio("/api/resultados/");
  await informe.locator(".cj-hoja .c-enviar").click();
  res.comentar = (await r).status();
  await informe.locator(".cj-comentado", { hasText: "Me gustó" }).waitFor();
  await p.reload();
  await informe.locator(".cj-comentado", { hasText: "Me gustó" }).waitFor();
  await foto("Informe de ventas", "resultado-comentado-390");
  // Aceptar, de un toque
  r = envio("/api/resultados/");
  await post("Informe de ventas").locator('button[data-resp="aceptar"]').click();
  res.aceptar = (await r).status();
  // Rehacer: abre el cuadro y enviarlo la manda
  const guia = post("Guía de inicio");
  await guia.locator('button[data-resp="rehacer"]').click();
  await guia.locator(".cj-hoja .c-form textarea").fill("Más corta");
  await foto("Guía de inicio", "rehacer-390");
  r = envio("/api/resultados/");
  await guia.locator(".cj-hoja .c-enviar").click();
  res.rehacer = (await r).status();
  // decidir el recordatorio desde la carta
  r = envio("/decidir");
  await post("Elegir proveedor").locator('button[data-resp="o1"]').click();
  res.decidir = (await r).status();
  // «Esto no me lo preguntes»
  await post("botón principal").evaluate((el) => el.scrollIntoView({ block: "start" }));
  await post("botón principal").locator("button.cj-menu-post, .cj-menu-post").first().click();
  await p.locator('[data-accion="regla"]:visible').first().click();
  await p.locator(".cj-hoja textarea").fill("Siempre azul");
  await p.waitForTimeout(400); // la hoja entra con una animación
  await p.screenshot({ path: `${OUT}/${IDIOMA}-regla-390.png` });
  r = envio("/api/aprendizajes");
  const contesta = envio("/api/tareas/");
  await p.locator('.cj-hoja [data-resp="no-preguntar"]').click();
  res.regla = (await r).status();
  res.contesta = (await contesta).status();
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${OUT}/${IDIOMA}-despues-390.png` });
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
