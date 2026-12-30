// Una consulta con tres preguntas son tres publicaciones y una sola respuesta; las imágenes de una pregunta, un carrusel.
// node feed_una_pregunta_navegador.js <playwright> <url> <carpeta de capturas>
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], envios: [] };
const COLOR = { a: "#3b6ea5", b: "#a5533b", c: "#3ba56b" };

(async () => {
  const b = await chromium.launch();
  const entrar = async (opciones) => {
    const ctx = await b.newContext({ serviceWorkers: "block", ...opciones });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    p.on("request", (r) => { if (r.method() === "POST" && /\/mensajes$|\/mazo\/parcial$/.test(r.url())) res.envios.push([r.url().split("/").pop(), r.postDataJSON()]); });
    await p.route("**/api/visuales/*", (r) => {
      const letra = r.request().url().split("/").pop()[0];
      return r.fulfill({ contentType: "image/svg+xml", body: `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700"><rect width="1200" height="700" fill="${COLOR[letra] || "#888"}"/><text x="600" y="400" font-size="160" fill="#fff" text-anchor="middle" font-family="sans-serif">Portada ${letra.toUpperCase()}</text></svg>` });
    });
    await p.addInitScript(() => { window.__sbDeshacerMs = 700; });
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    return p;
  };
  const titulos = (p) => p.locator(".cj-post:not(.sale) .cj-post-titulo").allTextContents();

  const p = await entrar({ viewport: { width: 1280, height: 900 } });
  res.titulos = await titulos(p);
  const post = p.locator('.cj-post[data-key="c:t1~0"]');
  await post.locator(".carr-diapo img").first().waitFor();
  await p.waitForTimeout(400);
  await p.screenshot({ path: `${OUT}/una-pregunta-pc.png` });

  // el carrusel con el ratón: arrastrar pasa y no abre; poco, vuelve; las flechas pasan; un clic abre el visor
  const pista = post.locator(".carr-pista");
  const actual = () => pista.evaluate((x) => [...x.children].findIndex((d) => d.hasAttribute("data-actual")));
  const encaja = () => pista.evaluate((x) => { const d = x.querySelector("[data-actual]"); return Math.abs(d.getBoundingClientRect().left - x.getBoundingClientRect().left) < 2; });
  const arrastrar = async (dx, lento) => {
    const c = await pista.boundingBox();
    const x = c.x + c.width / 2, y = c.y + c.height / 2;
    await p.mouse.move(x, y); await p.mouse.down();
    await p.mouse.move(x + dx, y, { steps: 8 });
    if (lento) { await p.waitForTimeout(150); await p.mouse.move(x + dx + 1, y); }
    await p.mouse.up();
    await p.waitForTimeout(900);
    return [await actual(), await encaja()];
  };
  res.arrastre = await arrastrar(-260);
  await p.screenshot({ path: `${OUT}/una-pregunta-pc-2.png` });
  res.poco = await arrastrar(-40, true);
  res.vuelve = await arrastrar(260);
  res.abreAlArrastrar = await p.locator(".vis-full").count();
  await post.locator(".carr-flecha.sig").click(); await p.waitForTimeout(700);
  res.flecha = await actual();
  await pista.click({ position: { x: 200, y: 60 } });
  await p.locator(".vis-full").waitFor();
  res.abreAlPulsar = true;
  // a pantalla completa dice de qué opción es; escondidos los botones, pasar a otra lo vuelve a enseñar
  const visor = (q) => q.evaluate(() => {
    const e = document.querySelector(".vis-opcion"), r = e.getBoundingClientRect();
    return [document.querySelector(".vis-cuenta").textContent, e.textContent, getComputedStyle(e).opacity, r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight];
  });
  await p.waitForTimeout(400);
  res.nombre = [await visor(p)];
  await p.screenshot({ path: `${OUT}/una-pregunta-visor-pc.png` });
  await p.waitForFunction(() => document.querySelector(".vis-full").classList.contains("limpio"));
  await p.waitForTimeout(400);
  res.nombre.push(await visor(p));
  await p.evaluate(() => { // el dedo pasa de imagen sin teclado ni ratón
    const c = document.querySelector(".vis-full-cuerpo");
    const t = (tipo, x) => c.dispatchEvent(new PointerEvent(tipo, { bubbles: true, pointerId: 1, pointerType: "touch", clientX: x, clientY: 300 }));
    t("pointerdown", 700); t("pointermove", 500); t("pointerup", 300);
  });
  await p.waitForTimeout(900);
  res.nombre.push(await visor(p));
  await p.keyboard.press("Escape"); await p.waitForTimeout(400);

  // contestar la primera la guarda; no sale nada a la conversación, y en el móvil tampoco vuelve a salir
  await post.locator('[data-resp="op1"]').click();
  await p.waitForFunction(() => document.querySelectorAll(".cj-post:not(.sale)").length === 3);
  res.aviso = await p.locator(".cj-undo:visible").first().getAttribute("aria-label");
  await p.waitForResponse((r) => r.url().endsWith("/api/mazo/parcial"));
  await p.waitForTimeout(500);
  // el ↶ la devuelve aunque ya esté guardada; se contesta otra vez
  await p.locator(".cj-undo:visible").first().click();
  await post.waitFor();
  await post.locator('[data-resp="op0"]').click();
  await p.waitForResponse((r) => r.url().endsWith("/api/mazo/parcial"));
  await p.waitForTimeout(500);

  const m = await entrar({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  res.enMovil = await titulos(m);
  await m.screenshot({ path: `${OUT}/una-pregunta-movil.png` });
  // un nombre larguísimo, en el móvil: dos líneas justas (18 px cada una), sin asomar la tercera ni salirse
  await m.evaluate(() => window.SBV.abrir({ id: "b".repeat(32), clase: "imagen", titulo: "x", opcion: "Una portada de color teja con el título grande arriba y la foto del taller debajo, con un marco fino y el nombre del autor al pie" }, { lista: ["b", "c"].map((l) => ({ id: l.repeat(32), clase: "imagen", titulo: "x", opcion: "Una portada de color teja con el título grande arriba y la foto del taller debajo, con un marco fino y el nombre del autor al pie" })) }));
  await m.waitForTimeout(500);
  res.nombreLargo = [...(await visor(m)).slice(2), await m.locator(".vis-opcion").evaluate((e) => [e.clientHeight, e.scrollHeight > e.clientHeight])];
  await m.screenshot({ path: `${OUT}/una-pregunta-visor-movil.png` });
  await m.locator(".vis-cerrar").click(); await m.waitForTimeout(400);
  // «Esto no me lo preguntes»: Escape y «Atrás» devuelven el foco al «⋯»; al aceptarla, cuenta como contestada
  const color = m.locator('.cj-post[data-key="c:t1~1"]');
  const abrir = async () => { await color.locator(".cj-menu-post .cj-menu-b").click(); await color.locator('[data-accion="regla"]').click(); await m.locator(".cj-hoja").waitFor(); };
  const foco = () => m.evaluate(() => !!document.activeElement && document.activeElement.classList.contains("cj-menu-b"));
  await abrir(); await m.keyboard.press("Escape"); await m.waitForTimeout(300);
  res.foco = [await foco()];
  await abrir(); await m.locator(".cj-hoja .cj-r.sec").click(); await m.waitForTimeout(300);
  res.foco.push(await foco());
  await abrir();
  const regla = m.waitForResponse((r) => r.url().endsWith("/api/aprendizajes") && r.request().method() === "POST");
  const guardada = m.waitForResponse((r) => r.url().endsWith("/api/mazo/parcial"));
  await m.locator('.cj-hoja [data-resp="no-preguntar"]').click();
  res.regla = (await regla).status();
  await guardada; await m.waitForTimeout(400);
  // la última lo envía todo junto
  const envio = m.waitForResponse((r) => r.url().endsWith("/mensajes"));
  await m.locator('.cj-post[data-key="c:t1~2"] [data-resp="op0"]').click();
  res.envio = (await envio).status();
  await m.waitForTimeout(600);
  res.quedan = await titulos(m);
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
