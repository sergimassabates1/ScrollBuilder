// Un encargo de varias líneas en una tarea que espera a la persona: node esperan_varias_navegador.js <playwright> <url> <capturas>.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], cajas: {} };
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark", permissions: ["clipboard-read", "clipboard-write"] });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  const post = p.locator('.cj-post[data-tipo="espera"]').first();
  await post.waitFor({ timeout: 20000 });
  for (const w of [1280, 390]) {
    await p.setViewportSize({ width: w, height: 844 });
    await p.waitForTimeout(500);
    res.cajas[w] = await post.locator(".pasos-pc-cmd").evaluateAll((xs) => xs.map((x) => {
      const c = x.getBoundingClientRect(), t = x.querySelector("code").getBoundingClientRect();
      return { alto: x.offsetHeight, dentro: t.top >= c.top && t.bottom <= c.bottom && t.right <= c.right };
    }));
    await post.screenshot({ path: `${OUT}/esperan-varias-${w}.png` });
  }
  await post.locator(".pasos-pc-b").first().click();
  await p.waitForTimeout(100);
  res.copiado = await p.evaluate(() => navigator.clipboard.readText());
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
