// Valorar y recargar antes de que el PC confirme: la carta no vuelve a salir.
// node feed_recarga_navegador.js <playwright> <url> <carpeta de capturas>
const [, , PW, URL] = process.argv;
const { chromium } = require(PW);
const { quitar } = require("./rutas.js");
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const carta = p.locator(".cj-post:not(.sale)", { hasText: "Elegir el dominio" });
  await carta.first().waitFor();
  // el PC no contesta a la respuesta: la página se recarga con ella aún sin confirmar
  await ctx.route("**/api/tareas/**", (r) => r.abort());
  await carta.first().locator('[data-resp="op0"]').click();
  await carta.first().waitFor({ state: "detached" });
  await p.reload();
  await p.locator(".cj-post", { hasText: "Publicar la guía" }).first().waitFor();
  await p.waitForTimeout(1500);
  res.trasRecargar = await carta.count();
  // vuelve el PC: la respuesta se entrega y sigue sin salir
  await quitar(ctx, "**/api/tareas/**");
  await p.waitForFunction(() => !window.BandejaExt.enCola().length, null, { timeout: 40000 });
  await p.waitForTimeout(1000);
  res.entregada = await carta.count();
  res.apuntadas = await p.evaluate(() => window.localStorage.getItem("sb-contestadas"));
  await b.close();
  console.log(JSON.stringify(res));
  process.exit(0);
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
