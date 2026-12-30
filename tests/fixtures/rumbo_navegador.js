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
  // si llega con el Feed ya pintado, espera en la píldora de arriba
  for (let k = 0; k < 60 && !(await post.count()); k++) { if (await p.locator(".cj-nuevas").isVisible()) await p.locator(".cj-nuevas").click(); await p.waitForTimeout(250); }
  await post.waitFor({ timeout: 15000 });
  await p.waitForTimeout(600); // el ajuste de alturas de los posts
  await p.screenshot({ path: `${carpeta}/rumbo-carta-${idioma}-${ancho}.png` });
  await p.emulateMedia({ colorScheme: "dark" });
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/rumbo-carta-${idioma}-${ancho}-oscuro.png` });
  await p.emulateMedia({ colorScheme: "light" });
  // El pie de todas las cartas: 👍, 👎, Visto y Comentar en una fila, sin pisarse y con sitio para el dedo
  const cajas = await post.locator(".cj-post-pie button").evaluateAll((l) => l.map((e) => e.getBoundingClientRect().toJSON()));
  const pie = { botones: cajas.length, enFila: cajas.every((r, i) => !i || (r.left >= cajas[i - 1].right && Math.abs(r.top - cajas[0].top) < 2)), dedo: cajas.every((r) => r.width >= 44 && r.height >= 44) };
  await post.locator(".cj-post-mas").click();
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/rumbo-carta-abierta-${idioma}-${ancho}.png` });
  const texto = await post.innerText();
  const desborda = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  // Un comentario sin pulgar no se pierde ni se manda: la carta se queda
  await post.locator(".cj-comentar").click();
  await post.locator(".cj-hoja textarea").fill("Sobra la suscripción");
  await post.locator(".cj-hoja .c-enviar").click();
  await post.locator('.cj-r[data-resp="visto"]').click();
  await p.waitForTimeout(800);
  const sigue = await post.count();
  await post.locator('[data-voto="dislike"]').click();
  await p.screenshot({ path: `${carpeta}/rumbo-comentada-${idioma}-${ancho}.png` });
  const ponerAntes = async () => {
    await post.locator(".cj-menu-post > button, .cj-menu-post > summary").first().click();
    await p.screenshot({ path: `${carpeta}/rumbo-menu-${idioma}-${ancho}.png` });
    await post.locator('.cj-menu-post [data-resp^="primero:"]').first().click();
  };
  const puesto = p.waitForResponse((r) => r.url().endsWith("/api/rumbo/carta"), { timeout: 30000 });
  await ponerAntes();
  const estado = (await puesto).status();
  const prioridades = () => p.evaluate(async () => (await window.SBN.api("/api/rumbo")).deshacer);
  const habia = await prioridades();
  // El ↶ la deshace aunque ya se haya enviado, y la carta vuelve
  await p.locator(".cj-undo:visible").first().click();
  await post.waitFor({ timeout: 10000 });
  const trasUndo = await prioridades();
  const votada = await post.locator('[data-voto="dislike"]').getAttribute("aria-pressed");
  await ponerAntes(); // otra vez, para deshacer en Ajustes
  await p.waitForResponse((r) => r.url().endsWith("/api/rumbo/carta"), { timeout: 30000 });
  await irA("ajustes");
  await ru.locator("button.btn").click(); // deshacer
  await ru.locator("button.btn").waitFor({ state: "detached" });
  await b.close();
  console.log(JSON.stringify({ errores, desborda, estado, habia, trasUndo, pie, sigue, votada, texto }));
})();
