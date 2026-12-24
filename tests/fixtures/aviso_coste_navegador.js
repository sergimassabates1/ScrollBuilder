// El aviso de coste sobre el cuadro del chat. Uso: node aviso_coste_navegador.js <ruta de playwright> <url>
// <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  for (const [ancho, alto] of idioma ? [[1280, 800]] : [[1280, 800], [390, 844], [375, 667]]) {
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
    const linea = () => p.$eval(".c-coste", (e) => (e.hidden ? "" : e.querySelector(".c-coste-t").textContent));
    const foto = async (n) => {
      for (const tema of ["light", "dark"]) {
        await p.emulateMedia({ colorScheme: tema });
        await p.screenshot({ path: `${carpeta}/coste-${n}-${ancho}-${tema === "light" ? "claro" : "oscuro"}.png` });
      }
    };
    const o = { lineas: {}, medidas: [] };
    if (idioma) { // en otro idioma basta con lo que dicen las tres líneas
      for (const id of ["corto", "sonnet", "largo"]) {
        await abrir(id);
        await p.waitForSelector(".c-coste:not([hidden])");
        o.lineas[id] = await linea();
      }
      out[ancho] = o;
      continue;
    }
    for (const id of ["corto", "sonnet", "largo"]) {
      await abrir(id);
      await p.waitForSelector(".c-coste:not([hidden])");
      o.lineas[id] = await linea();
      o.medidas.push(await p.evaluate(() => {
        const l = document.querySelector(".c-coste"), t = l.querySelector(".c-coste-t");
        return { alto: Math.round(l.getBoundingClientRect().height), cortado: t.scrollWidth > t.clientWidth, scroll: document.documentElement.scrollHeight > window.innerHeight };
      }));
      await foto({ corto: "modelo", sonnet: "largo", largo: "ambos" }[id]);
    }
    await p.click(".c-coste-t");
    o.porque = await p.$eval("#aviso", (e) => e.textContent);
    await p.evaluate(() => { document.querySelector("#aviso").hidden = true; });
    await p.click(".c-opciones > summary");
    await p.waitForSelector(".c-mult");
    o.chips = await p.$$eval('.c-modelos [data-modelo]', (bs) => Object.fromEntries(bs.filter((x) => !x.dataset.modelo.includes("/")).map((x) => [x.dataset.modelo, x.textContent])));
    o.menuDentro = await p.$eval(".c-opciones-menu", (m) => { const r = m.getBoundingClientRect(); return r.left >= 0 && r.right <= window.innerWidth; });
    await foto("selector");
    await p.click(".c-opciones > summary");
    await p.fill(".c-form textarea", "Sigue");
    await p.click(".c-enviar");
    await p.waitForFunction(() => document.querySelector(".c-form textarea").value === "");
    if (ancho === 1280) {
      // La ✕ la oculta en esa conversación, también al recargar; en las demás sigue.
      await abrir("largo");
      await p.click(".c-coste-x");
      const c = { ya: !!(await linea()) };
      await p.reload();
      await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
      await abrir("largo");
      c.alRecargar = !!(await linea());
      await abrir("corto");
      c.otra = !!(await linea());
      o.trasCerrar = c;
      // Cambiar de modelo lo trae de vuelta (el de chat largo sigue oculto).
      await abrir("largo");
      await p.click(".c-opciones > summary");
      await p.click('.c-modelos [data-modelo="fable"]');
      await p.waitForSelector(".c-coste:not([hidden])");
      o.alCambiarModelo = (await linea()).replace(/ gasta (≈\d×) la cuota de Sonnet/, " $1 cuota");
      await p.click('.c-modelos [data-modelo="opus"]'); // como estaba, para los otros anchos
      await p.waitForFunction(() => document.querySelector(".c-coste-t").textContent.startsWith("Opus"));
      // Conversación nueva: sale según el modelo elegido y se quita con Sonnet.
      await p.click("text=Nueva");
      const elegir = async (m) => {
        await p.click(".c-opciones > summary");
        await p.click(`.c-modelos [data-modelo="${m}"]`);
        await p.click(".c-opciones > summary");
      };
      await elegir("opus");
      o.nueva = [await linea()];
      await elegir("sonnet");
      o.nueva.push(await linea());
      // Repintar sin cambios no quita el foco de la línea.
      await elegir("opus");
      o.foco = await p.evaluate(() => {
        const x = document.querySelector(".c-coste-x");
        x.focus();
        document.querySelector(".c-empresas .chip.on").click();
        return document.activeElement === x;
      });
      // Ocultada en una nueva cuyo primer mensaje espera al PC: sigue oculta en la conversación creada.
      await p.click(".c-coste-x");
      await p.route("**/api/sesiones", (r) => (r.request().method() === "POST" ? r.abort() : r.continue()));
      await p.fill(".c-form textarea", "Sin conexión");
      await p.click(".c-enviar");
      await p.waitForFunction(() => document.querySelector(".c-form textarea").value === "", null, { timeout: 30000 });
      await p.unroute("**/api/sesiones");
      await p.waitForFunction(() => Object.keys((JSON.parse(localStorage.getItem("sb.coste.ocultos")) || { modelo: {} }).modelo).some((k) => k.startsWith("s") && !["corto", "sonnet", "largo"].includes(k)), null, { timeout: 60000 });
      o.sinConexion = true;
    }
    out[ancho] = o;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
