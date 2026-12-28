// La petición de la estrella: node pedir_estrella_navegador.js <playwright> <url> <capturas> <ancho>
// Última línea: JSON con lo visto. Datos ficticios de test_web_pedir_estrella_navegador.py.
const [, , PW, URL, CAPTURAS, ANCHO] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const movil = Number(ANCHO) < 700;
  const ctx = await b.newContext({ viewport: { width: Number(ANCHO), height: movil ? 844 : 800 }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.addInitScript(() => { window.__sbDeshacerMs = 900; });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.locator(".cj-post").first().waitFor();
  const post = (t) => p.locator(".cj-post:not(.sale)", { hasText: t }).first();
  const enviada = () => p.waitForTimeout(2200); // «Deshacer» y el envío
  const tarjetas = () => p.locator(".sb-pide:visible").count();
  const contestar = async (n) => { await post(`¿Color ${n}?`).getByText("Azul", { exact: true }).click(); };

  await post("Aviso uno").locator('[data-resp="visto"]').click();
  await enviada();
  await post("Aviso dos").locator(".cj-menu-post .cj-menu-b").click();
  await post("Aviso dos").locator('[data-resp="nomeimporta"]').click();
  await enviada();
  for (const n of [1, 2, 3, 4]) { await contestar(n); await enviada(); }
  res.cuarta = await tarjetas();
  // otro aparato con la misma cuenta, abierto en el Feed
  const ctx2 = await b.newContext({ viewport: { width: Number(ANCHO), height: 800 }, serviceWorkers: "block" });
  const q = await ctx2.newPage();
  q.on("pageerror", (e) => res.errores.push(e.message));
  // la quinta, con el Feed delante: no aparece y las cartas que quedan no bajan
  await contestar(5);
  // la carta 5 sale y las de abajo suben: hasta que acaban, medir daría el final de ese deslizamiento
  await p.waitForFunction(() => !document.querySelector(".cj-post.sale") &&
    !document.getAnimations().some((a) => a.playState === "running" && a.effect.target.closest(".cj-post")));
  const arriba = () => p.evaluate(() => Math.round([...document.querySelectorAll(".cj-post:not(.sale)")][0].getBoundingClientRect().top));
  const antes = await arriba();
  await p.waitForTimeout(2600);
  res.mirando = await tarjetas();
  res.movido = Math.abs(antes - await arriba()); // sin tarjeta que las empuje (1 px es redondeo)
  await q.goto(URL);
  await q.fill("input[name=usuario]", "ana");
  await q.fill("input[name=password]", "una-contraseña-larga");
  await q.click("button[type=submit]");
  await q.locator(".cj-post").first().waitFor();
  await q.waitForTimeout(800);
  await p.evaluate(() => window.SBT.setView("chat"));
  await p.waitForTimeout(1200);
  res.fuera = await tarjetas();
  await p.screenshot({ path: `${CAPTURAS}/estrella-chat-${ANCHO}.png` });
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.locator(".sb-pide button").waitFor();
  await p.waitForTimeout(600);
  res.sale = await p.evaluate(() => {
    const t = document.querySelector(".sb-pide"), r = t.getBoundingClientRect();
    const choca = (x) => { const o = x.getBoundingClientRect(); return o.width && o.height && o.left < r.right - 1 && o.right > r.left + 1 && o.top < r.bottom - 1 && o.bottom > r.top + 1; };
    const tocables = [...document.querySelectorAll('a[href],button,input,textarea,select,[tabindex]:not([tabindex="-1"])')].filter((x) => !x.disabled && x.getClientRects().length);
    return {
      enElFeed: !!t.closest(".cj-feed"),
      flota: ["fixed", "sticky", "absolute"].includes(getComputedStyle(t).position),
      pisa: [...document.querySelectorAll(".cj-post, textarea")].filter(choca).map((x) => x.className),
      rol: t.getAttribute("role"),
      tabs: tocables.indexOf(t.querySelector("a")) - tocables.findIndex((x) => x.closest(".cj")),
    };
  });
  await p.screenshot({ path: `${CAPTURAS}/estrella-feed-${ANCHO}.png` });
  await q.evaluate(() => window.SBT.setView("chat"));
  await q.waitForTimeout(800);
  await q.evaluate(() => window.SBT.setView("cartas"));
  await q.waitForTimeout(800);
  res.otro = await q.locator(".sb-pide:visible").count();
  await p.locator(".sb-pide button").focus();
  await p.keyboard.press("Escape");
  await p.waitForTimeout(300);
  res.cerrada = { tarjetas: await tarjetas(), foco: await p.evaluate(() => !!document.activeElement.closest(".cj")) };
  await contestar(6);
  await enviada();
  await p.reload();
  await p.locator(".cj-post").first().waitFor();
  await p.waitForTimeout(1500);
  res.despues = await tarjetas();
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
