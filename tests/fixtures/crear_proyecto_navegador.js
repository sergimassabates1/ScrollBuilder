// El proyecto creado desde el chat y su confirmación.
// Uso: node crear_proyecto_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: "dark" });
  const p = await ctx.newPage();
  await p.addInitScript(() => { window.__sbDeshacerMs = 300; });
  const out = { errores: [], cabe: {}, enviados: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.route("**/api/sesiones/s-confirma/mensajes", async (r) => {
    if (r.request().method() !== "POST") return r.continue();
    out.enviados.push(r.request().postDataJSON().respuestas[0].elegidas);
    return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ run: { id: `r-${out.enviados.length}`, data: { status: "done", prompt: "", createdAt: "2099-01-01T10:09:00.000Z" } } }) });
  });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  await p.waitForFunction(() => window.BandejaExt && window.SBT);
  const enviado = (n) => p.waitForFunction(() => true).then(async () => { for (let i = 0; i < 100 && out.enviados.length < n; i++) await p.waitForTimeout(100); return out.enviados[n - 1]; });

  // En el Feed: el «no» manda la opción de la tarjeta.
  await p.evaluate(() => SBT.setView("cartas"));
  const post = p.locator(".cj-post", { hasText: "Club de Lectura" });
  await post.waitFor({ timeout: 10000 });
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${carpeta}/crear-proyecto-feed.png` });
  out.enFeed = await post.evaluate((x) => {
    const t = x.querySelector(".cj-post-texto"), si = x.querySelector('[data-resp="si"]');
    const cabe = (n) => n.scrollHeight <= n.clientHeight + 1;
    return { entero: getComputedStyle(t).webkitLineClamp === "none" && cabe(x) && t.getBoundingClientRect().height > 1000, siDebajo: si.getBoundingClientRect().top >= t.getBoundingClientRect().bottom };
  });
  // La app apunta la respuesta cuando el PC contesta: si la conversación ya está abierta, la tarjeta sale contestada.
  const contestado = p.waitForResponse((r) => r.url().endsWith("/api/sesiones/s-confirma/mensajes") && r.request().method() === "POST");
  await post.locator('[data-resp="no"]').click();
  await (await contestado).finished();
  await p.waitForTimeout(500);
  out.feed = await enviado(1);

  const abrir = async (sid) => { await p.evaluate((s) => window.BandejaExt.abrirSesion(s), sid); await p.waitForSelector(`.turno[data-run="r-${sid}"]`); };
  await abrir("s-confirma");
  const q = p.locator(".turno .pq");
  await q.waitFor();
  out.confirma = await q.evaluate((x) => {
    const t = x.querySelector(".pq-post-texto");
    return { texto: t.textContent, lineas: t.innerText.includes("\n- apuntarse\n"), botones: [...x.querySelectorAll(".pildoras .pq-lbl")].map((l) => l.textContent), decide: x.querySelectorAll(".pq-tu").length };
  });
  await p.screenshot({ path: `${carpeta}/crear-proyecto-confirma.png` });
  await q.locator(".pildoras .pq-op").first().click();
  await q.locator(".pq-acts .btn.pri").click();
  out.chat = await enviado(2);

  await abrir("s-hecho");
  const tarjeta = p.locator(".pq-creado");
  await tarjeta.waitFor();
  out.creado = await tarjeta.evaluate((x) => ({
    nombre: x.querySelector("b").textContent, meta: x.querySelector("small").textContent, encargo: x.querySelector(".pq-post-texto").textContent,
    filas: x.closest(".turno").querySelectorAll("details.tool").length,
  }));
  for (const w of [1280, 390]) {
    await p.setViewportSize({ width: w, height: 844 });
    await p.waitForTimeout(300);
    out.cabe[w] = await tarjeta.evaluate((x) => x.scrollWidth <= x.clientWidth && x.getBoundingClientRect().right <= innerWidth);
    await p.screenshot({ path: `${carpeta}/crear-proyecto-hecho-${w}.png` });
  }
  const turnos = async () => { await p.waitForSelector('.turno[data-run="r-s-nueva"]'); return p.$$eval(".c-turnos .turno", (l) => l.map((x) => x.dataset.run)); };
  await tarjeta.locator("button").click();
  out.trasBoton = await turnos();
  await abrir("s-hecho");
  await p.locator(".t-texto a", { hasText: "Abrir conversación" }).click();
  out.trasEnlace = await turnos();
  out.pestanas = ctx.pages().length;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
