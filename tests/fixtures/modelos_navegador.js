// Ajustes → Modelos: la secundaria para todo, una tarea aparte, deshacer y volver a lo recomendado.
// Uso: node modelos_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  for (const ancho of [390, 1280]) {
    const movil = ancho < 761;
    const ctx = await b.newContext({ viewport: { width: ancho, height: 844 }, hasTouch: movil, isMobile: movil, colorScheme: movil ? "dark" : "light", reducedMotion: "reduce" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => { window.SBAJ.ir("modelos"); window.SBT.setView("ajustes"); });
    await p.waitForSelector('[data-clave="todo-1"] option[value="opencode-go"]', { state: "attached" });
    const foto = (n) => p.screenshot({ path: `${carpeta}/modelos-${n}-${ancho}.png` });
    const guardado = (texto) => p.waitForFunction((t) => document.querySelector(".mo-pie [role=status]").textContent.startsWith(t), texto);
    const valor = (clave) => p.$eval(`[data-clave="${clave}"]`, (s) => s.value);
    await foto("inicio");
    const o = await p.evaluate(() => ({
      filas: [...document.querySelectorAll(".mo-fila[data-tipo]")].filter((x) => x.checkVisibility()).length,
      opciones: document.querySelectorAll('[data-clave="codigo-0"] option').length,
      desborda: document.documentElement.scrollWidth > window.innerWidth + 1,
      abajo: document.querySelector(".mo").getBoundingClientRect().bottom, alto: window.innerHeight,
    }));
    await p.selectOption('[data-clave="todo-1"]', "opencode-go");
    await guardado("Guardado");
    o.todo = await p.$$eval(".mo-caja > .mo-fila[data-tipo] select:last-child", (ss) => ss.map((s) => s.value));
    await p.selectOption('[data-clave="codigo-1"]', "__mas");
    await p.selectOption('[data-clave="codigo-1"]', "opencode-go/m6");
    await guardado("Guardado");
    await p.waitForFunction(() => document.querySelector('[data-clave="codigo-1"]').value === "opencode-go/m6");
    o.una = await valor("codigo-1");
    await p.click(".mo-ligeras > summary");
    await foto("elegido");
    await p.click("text=Deshacer");
    await p.waitForFunction(() => document.querySelector('[data-clave="codigo-1"]').value === "opencode-go/m0");
    o.deshecho = await valor("codigo-1");
    const espera = (clave, v) => p.waitForFunction(([c, x]) => document.querySelector(`[data-clave="${c}"]`).value === x, [clave, v]);
    await p.selectOption('[data-clave="codigo-0"]', "ollama/q");
    await espera("codigo-0", "ollama/q");
    o.local = [await valor("codigo-0"), await valor("codigo-1")];
    await p.evaluate(async () => {
      const d = await SBN.api("/api/modelos");
      await SBN.api("/api/modelos", { metodo: "PUT", cuerpo: { if_version: d.version, orden: Object.fromEntries(d.tipos.map((t) => [t.id, ["opencode-go/m0", "opencode-go/m1"]])) } });
      SBAJ.cambios([["config", "modelos"]]);
      document.activeElement.blur();
    });
    await espera("codigo-0", "opencode-go/m0");
    o.misma = await valor("todo-1");
    await p.click("text=Volver a lo recomendado");
    await p.waitForFunction(() => document.querySelector('[data-clave="codigo-1"]').value === "");
    out[ancho] = o;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
