// «Acción en tu PC» en un navegador real: node accion_pc_navegador.js <playwright> <url> <capturas>. La última línea es un JSON.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], anchos: {}, altos: {} };
(async () => {
  const b = await chromium.launch({ ignoreDefaultArgs: ["--hide-scrollbars"] });
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2, colorScheme: "dark", permissions: ["clipboard-read", "clipboard-write"] });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector('.cj-post[data-tipo="accion"]', { timeout: 20000 });
  await p.waitForTimeout(800);
  const leer = () => p.evaluate(() => navigator.clipboard.readText());
  res.posts = await p.evaluate(() => [...document.querySelectorAll('.cj-post[data-tipo="accion"]')].map((x) => ({
    pastilla: x.querySelector(".cj-pill-pc").textContent.trim(), comandos: [...x.querySelectorAll("code")].map((c) => c.textContent),
    respuestas: [...x.querySelectorAll(".cj-resp button")].map((r) => r.textContent), decide: !!x.querySelector(".cj-decide"),
  })));
  res.enlaces = await p.evaluate(() => [...document.querySelectorAll('.cj-post[data-tipo="accion"]')[2].querySelectorAll("a")].map((a) => [a.textContent, a.href, a.target]));
  // lo que se selecciona a mano en el primer y el último paso del caso largo
  res.seleccion = await p.evaluate(() => {
    const pasos = [...document.querySelectorAll('.cj-post[data-tipo="accion"]')[2].querySelectorAll("li")];
    return [pasos[0].querySelector("p"), pasos[pasos.length - 1].querySelector("code")].map((el) => { getSelection().selectAllChildren(el); const t = getSelection().toString(); getSelection().removeAllRanges(); return t; });
  });
  const post = p.locator('.cj-post[data-tipo="accion"]').first();
  await post.locator(".pasos-pc-b").nth(1).click();
  await p.waitForTimeout(100);
  res.uno = await leer();
  res.dice = await post.locator(".pasos-pc-b").nth(1).textContent();
  await post.locator(".pasos-pc-todo").click();
  await p.waitForTimeout(100);
  res.todo = await leer();
  // sin HTTPS no hay `navigator.clipboard`: se copia igual
  await p.evaluate(() => navigator.clipboard.writeText("vacío"));
  await p.evaluate(() => { navigator.clipboard.writeText = () => Promise.reject(new Error("no")); });
  await post.locator(".pasos-pc-b").first().click();
  await p.waitForTimeout(100);
  res.sinPermiso = await leer();
  for (const w of [375, 390, 1280]) {
    await p.setViewportSize({ width: w, height: w === 375 ? 667 : 844 });
    await p.waitForTimeout(400);
    res.anchos[w] = await p.evaluate(() => [...document.querySelectorAll('.cj-post[data-tipo="accion"]')].every((x) => x.scrollWidth <= x.clientWidth + 1 && x.scrollHeight <= x.clientHeight + 1));
    res.altos[w] = await p.evaluate(() => {
      const posts = [...document.querySelectorAll('.cj-post[data-tipo="accion"]')], tope = parseFloat(document.querySelector(".cj").style.getPropertyValue("--cj-alto"));
      const ol = posts[2].querySelector("ol");
      return { tope, huecos: Math.max(...posts.map((x) => { const c = x.querySelector(".pasos-pc"); return c.offsetHeight - c.querySelector("ol").offsetHeight; })), deLado: posts.some((x) => { const o = x.querySelector("ol"); return o.scrollWidth > o.clientWidth || o.offsetHeight > o.clientHeight + 1; }), adjunto: posts[2].querySelector(".cj-portadas").offsetHeight > 0, fundidas: posts.map((x) => x.querySelector("ol").classList.contains("sigue")), pasan: posts.map((x) => x.offsetHeight).filter((a) => !(a <= tope + 1)), listaLarga: ol.scrollHeight > ol.clientHeight && ol.clientHeight >= 60, linea: Math.max(...posts.flatMap((x) => [...x.querySelectorAll(".pasos-pc-cmd")].map((c) => c.offsetHeight))) };
    });
    await p.screenshot({ path: `${OUT}/accion-pc-${w}.png` });
    await p.locator('.cj-post[data-tipo="accion"]').nth(2).scrollIntoViewIfNeeded();
    await p.evaluate(() => document.querySelectorAll('.cj-post[data-tipo="accion"]')[2].scrollIntoView({ block: "center" }));
    await p.waitForTimeout(200);
    await p.screenshot({ path: `${OUT}/accion-pc-largo-${w}.png` });
    await p.evaluate(() => { document.querySelector("#content").scrollTop = 0; });
  }
  await p.setViewportSize({ width: 667, height: 375 });
  await p.waitForTimeout(400);
  res.tumbado = await p.evaluate(() => document.querySelectorAll('.cj-post[data-tipo="accion"]')[2].querySelector("ol").offsetHeight);
  await p.setViewportSize({ width: 390, height: 844 });
  await p.waitForTimeout(400);
  await post.locator('.cj-resp button:has-text("Hecho")').click();
  await p.waitForSelector(".cj-undo.cuenta:visible");
  res.aviso = await p.locator(".cj-undo.cuenta:visible").getAttribute("aria-label");
  await p.click(".cj-undo:visible");
  // la misma acción en la Bandeja (la tarjeta del chat es la misma): título limpio y sus comandos para copiar
  await p.setViewportSize({ width: 1280, height: 844 });
  await p.evaluate(() => { window.__sbBandejaEnEscritorio = true; SBT.setView("bandeja"); });
  await p.waitForSelector(".pq .pasos-pc code");
  await p.waitForTimeout(400);
  res.bandeja = await p.evaluate(() => [...document.querySelectorAll(".pq")].map((x) => [x.querySelector(".pq-t").textContent.replace(/\u00a0/g, " "), x.querySelectorAll(".pasos-pc code").length]));
  await p.screenshot({ path: `${OUT}/accion-pc-bandeja.png` });
  // y en la carta abierta, en claro
  await p.setViewportSize({ width: 390, height: 844 });
  await p.emulateMedia({ colorScheme: "light" });
  await p.addInitScript(() => { window.__sbMazoMontones = true; }); // la carta abierta se mira desde un montón
  await p.goto(URL);
  await p.click(".cj-bloque");
  await p.waitForSelector('.cj-carta[data-tipo="accion"] .pasos-pc code');
  await p.waitForTimeout(400);
  res.carta = await p.evaluate(() => ({ pastilla: document.querySelector(".cj-carta .cj-pill-pc").textContent, cabe: ((x) => x.scrollWidth <= x.clientWidth)(document.querySelector(".cj-carta .cj-pill-pc")) && document.querySelector(".cj-carta .cj-interior").scrollWidth <= document.querySelector(".cj-carta .cj-interior").clientWidth + 1 }));
  await p.screenshot({ path: `${OUT}/accion-pc-carta.png` });
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
