// El coste de cada modelo en el selector del chat. Uso: node aviso_coste_navegador.js <ruta de playwright> <url>
// <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  for (const [ancho, alto] of [[1280, 800], [390, 844], [375, 667]]) {
    const movil = ancho < 761;
    const ctx = await b.newContext({ viewport: { width: ancho, height: alto }, hasTouch: movil, isMobile: movil, reducedMotion: "reduce" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    const abrir = async (id) => {
      await p.evaluate((s) => { SBT.setView("chat"); SBN.abrirSesion(s); }, id);
      await p.waitForFunction((s) => (document.querySelector(".c-componer") || { dataset: {} }).dataset.clave === s && document.querySelector(".c-turnos").textContent.includes("Quedan dos cosas"), id);
    };
    const foto = async (n) => {
      for (const tema of ["light", "dark"]) {
        await p.emulateMedia({ colorScheme: tema });
        await p.screenshot({ path: `${carpeta}/coste-${n}-${ancho}-${tema === "light" ? "claro" : "oscuro"}.png` });
      }
    };
    const o = { sobreElCuadro: {} };
    for (const id of ["corto", "sonnet", "largo"]) {
      await abrir(id);
      o.sobreElCuadro[id] = await p.evaluate(() => /≈|cuota|[Cc]hat largo/.test(document.querySelector(".c-componer").innerText));
      await foto({ corto: "fable", sonnet: "sonnet", largo: "opus" }[id]);
    }
    await p.click(".c-opciones > summary");
    await p.click(".c-concreto > summary");
    await p.waitForSelector(".c-mult");
    o.chips = await p.$$eval('.c-modelos [data-modelo]', (bs) => Object.fromEntries(bs.filter((x) => !x.dataset.modelo.includes("/")).map((x) => [x.dataset.modelo, x.textContent])));
    o.menuDentro = await p.$eval(".c-opciones-menu", (m) => { const r = m.getBoundingClientRect(); return r.left >= 0 && r.right <= window.innerWidth; });
    await foto("selector");
    if (movil) await p.mouse.click(20, 20); // el fondo de la hoja la cierra
    else await p.click(".c-opciones > summary");
    await p.fill(".c-form textarea", "Sigue");
    await p.click(".c-enviar");
    await p.waitForFunction(() => document.querySelector(".c-form textarea").value === "");
    out[ancho] = o;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
