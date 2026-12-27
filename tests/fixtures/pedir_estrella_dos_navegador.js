// Dos aparatos a la vez, o sin poder apuntar: node pedir_estrella_dos_navegador.js <playwright> <url> <capturas> <modo>
const [, , PW, URL, , MODO] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], intentos: 0, consultas: 0 };

(async () => {
  const b = await chromium.launch();
  const abrir = async () => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    if (MODO === "falla") {
      await p.route("**/api/pedir-estrella/mostrada", (r) => { res.intentos++; return r.fulfill({ status: 500, body: "{}" }); });
    }
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    await p.waitForTimeout(800);
    return p;
  };
  const a = await abrir(), c = await abrir();
  const ver = (p, v) => p.evaluate((x) => window.SBT.setView(x), v);
  await Promise.all([ver(a, "chat"), ver(c, "chat")]);
  await a.waitForTimeout(1500);
  await Promise.all([ver(a, "cartas"), ver(c, "cartas")]);
  await a.waitForTimeout(800);
  res.tarjetas = [await a.locator(".sb-pide:visible").count(), await c.locator(".sb-pide:visible").count()];
  if (MODO === "falla") {
    // y si la consulta misma falla, tampoco hay ráfaga: 10 s con la vista cambiando
    res.intentos = 0;
    const d = await (await b.newContext({ storageState: await a.context().storageState(), serviceWorkers: "block" })).newPage();
    d.on("pageerror", (e) => res.errores.push(e.message));
    await d.route("**/api/pedir-estrella", (r) => { res.consultas++; return r.fulfill({ status: 500, body: "{}" }); });
    await d.goto(URL);
    await d.locator(".cj-post").first().waitFor();
    for (let i = 0; i < 20; i++) { await ver(d, i % 2 ? "cartas" : "chat"); await ver(a, i % 2 ? "cartas" : "chat"); await d.waitForTimeout(500); }
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
