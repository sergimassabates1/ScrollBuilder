// El «Rumbo»: se enciende en Ajustes, llega su carta al Feed, con un toque va primero otra tarea y se deshace
// en Ajustes. Uso: node rumbo_navegador.js <playwright> <url> <capturas> <idioma> <ancho>.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma, ancho] = process.argv.slice(3, 7);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: ancho === "390" ? 844 : 900 }, serviceWorkers: "block" });
  await ctx.addInitScript(() => { window.__sbDeshacerMs = 300; });
  const p = await ctx.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  const irA = (v) => p.evaluate((x) => window.BandejaExt.irA(x), v);
  await irA("ajustes");
  const ru = p.locator(".ru");
  await ru.getByRole("radio").nth(1).click(); // cada día
  await ru.locator('[role="radio"]:nth-child(2)[aria-checked="true"]').waitFor();
  await ru.scrollIntoViewIfNeeded();
  await p.screenshot({ path: `${carpeta}/rumbo-ajustes-${idioma}-${ancho}.png` });
  await irA("cartas");
  const post = p.locator('.cj-post[data-tipo="rumbo"]');
  await post.waitFor({ timeout: 15000 });
  await p.waitForTimeout(600); // el ajuste de alturas de los posts
  await p.screenshot({ path: `${carpeta}/rumbo-carta-${idioma}-${ancho}.png` });
  await p.emulateMedia({ colorScheme: "dark" });
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/rumbo-carta-${idioma}-${ancho}-oscuro.png` });
  await p.emulateMedia({ colorScheme: "light" });
  // Los botones, separados entre sí
  const [a, z] = await post.locator(".cj-resp .cj-r").evaluateAll((l) => l.map((e) => e.getBoundingClientRect().toJSON()));
  const hueco = Math.max(z.left - a.right, z.top - a.bottom);
  await post.locator(".cj-post-mas").click();
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/rumbo-carta-abierta-${idioma}-${ancho}.png` });
  const texto = await post.innerText();
  const desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  const puesto = p.waitForResponse((r) => r.url().endsWith("/api/rumbo/carta"), { timeout: 30000 });
  await post.locator(".cj-resp .cj-r").nth(1).click();
  const estado = (await puesto).status();
  const prioridades = () => p.evaluate(async () => (await window.SBN.api("/api/rumbo")).deshacer);
  const habia = await prioridades();
  // El ↶ la deshace aunque ya se haya enviado, y la carta vuelve
  await p.locator(".cj-undo:visible").first().click();
  await post.waitFor({ timeout: 10000 });
  const trasUndo = await prioridades();
  await post.locator(".cj-resp .cj-r").nth(1).click(); // otra vez, para deshacer en Ajustes
  await p.waitForResponse((r) => r.url().endsWith("/api/rumbo/carta"), { timeout: 30000 });
  await irA("ajustes");
  await ru.locator("button.btn").click(); // deshacer
  await ru.locator("button.btn").waitFor({ state: "detached" });
  await b.close();
  console.log(JSON.stringify({ errores, desborda, estado, habia, trasUndo, hueco, texto }));
})();
