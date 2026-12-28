// El selector de modelo del chat: todo a la vez, el gráfico y el esfuerzo de cada modelo.
// Uso: node selector_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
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
    // El catálogo no contesta hasta que se ha mirado el menú a medio cargar.
    let soltar;
    const espera = new Promise((r) => { soltar = r; });
    await p.route("**/api/modelos/catalogo", async (r) => { await espera; await r.continue(); });
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("chat"));
    await p.getByRole("button", { name: /Nueva/ }).first().click();
    const proyecto = p.locator(".c-empresas .chip", { hasText: "Demo" }).first();
    if (await proyecto.count()) await proyecto.click();
    await p.click(".c-opciones > summary");
    const o = {};
    await p.waitForSelector(".c-modelos .loading, .c-modelos [data-modelo]");
    o.antes = await p.evaluate(() => ({ cargador: !!document.querySelector(".c-modelos .loading"), modelos: document.querySelectorAll(".c-modelos [data-modelo]").length }));
    soltar();
    // Lo primero es la curva: tocar un nivel elige la suscripción con más cuota libre.
    await p.waitForSelector(".nv-parada");
    await p.waitForTimeout(200);
    o.paradas = await p.$$eval(".nv-parada", (x) => x.map((b) => b.textContent));
    await p.click('[data-nivel="medio"]');
    await p.waitForTimeout(250);
    o.curva = await p.evaluate(() => {
      const m = document.querySelector(".c-opciones-menu"), r = m.getBoundingClientRect();
      return { on: document.querySelector(".nv-parada.on").dataset.nivel, tarjetas: [...document.querySelectorAll(".nv-tarjeta")].map((x) => x.dataset.ref),
        puesta: document.querySelector(".nv-tarjeta.on").dataset.ref, cabe: m.scrollHeight <= m.clientHeight + 1, dentro: r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth };
    });
    o.indices = await p.$$eval(".nv-tarjeta", (x) => x.map((c) => (c.querySelector(".nv-iq") || {}).textContent || ""));
    await p.screenshot({ path: `${carpeta}/selector-curva-${ancho}.png` });
    // El globo dice qué modelos entran; se ve entero y tocar fuera lo quita.
    o.globo = await p.evaluate(() => { const g = document.querySelector(".nv-globo"), r = g.getBoundingClientRect(); return { filas: [...g.querySelectorAll(".nv-fila")].map((x) => x.textContent), logos: g.querySelectorAll(".nv-logo").length, dentro: g.matches(":popover-open") && r.left >= 0 && r.right <= innerWidth && r.top >= 0 }; });
    await p.click('[data-nivel="rapido"]');
    await p.waitForTimeout(150);
    o.gratis = await p.locator(".nv-gratis").count();
    await p.click(".nv-para");
    o.sinGlobo = await p.$eval(".nv-globo", (g) => !g.matches(":popover-open"));
    await p.setViewportSize({ width: ancho === 390 ? 375 : ancho, height: 667 });
    await p.click('[data-nivel="rapido"]'); // repinta con la altura nueva
    await p.click(".nv-para");
    await p.waitForTimeout(100);
    o.baja = await p.evaluate(() => { const m = document.querySelector(".c-opciones-menu"); return m.scrollHeight <= m.clientHeight + 1; });
    await p.screenshot({ path: `${carpeta}/selector-curva-baja-${ancho}.png` });
    await p.setViewportSize({ width: ancho, height: 844 });
    await p.click('[data-nivel="medio"]');
    // El botón cerrado: símbolo del proveedor y modelo; por largo que sea, el micro y enviar siguen en su fila.
    o.cerrado = await p.evaluate(() => {
      const s = document.querySelector(".c-opciones > summary"), t = s.querySelector(".c-opciones-t"), i = s.querySelector(".nv-logo"), antes = t.textContent;
      t.textContent += "-de-nombre-larguísimo";
      const texto = t.textContent, form = document.querySelector(".c-form"), multi = form.classList.contains("multi");
      form.classList.add("multi");
      const parar = document.createElement("button"); // el caso más estrecho: Claude trabajando
      parar.className = "c-redondo c-parar";
      form.append(parar);
      const y = [".c-mas", ".c-opciones", ".c-parar", ".voz-btn", ".c-enviar"].map((q) => form.querySelector(q)).filter((x) => x && x.offsetWidth).map((x) => { const r = x.getBoundingClientRect(); return (r.top + r.bottom) / 2; });
      const r = { texto, logo: i.getAttribute("aria-label"), pintado: i.offsetWidth === 16 && /opencode\.svg/.test(getComputedStyle(i).maskImage), fila: y.length >= 3 && Math.max(...y) - Math.min(...y) < 3 };
      t.textContent = antes;
      form.classList.toggle("multi", multi);
      parar.remove();
      return r;
    });
    // Recordado: otra conversación nueva, sin abrir el menú, dice quién contesta.
    await p.waitForFunction(() => /Kimi|kimi/.test(document.querySelector(".chat .empty").textContent));
    o.nota = await p.locator(".nv-nota").first().innerText();
    await p.locator(".nv-parada.on").focus();
    await p.keyboard.press("ArrowRight");
    await p.waitForSelector('.nv-parada.on[data-nivel="alto"]');
    await p.keyboard.press("ArrowRight");
    await p.waitForSelector('.nv-parada.on[data-nivel="maximo"]');
    o.maximo = await p.$eval(".c-opciones-t", (x) => x.textContent);
    o.tarjetaMaximo = await p.$eval(".nv-tarjeta.on", (x) => [x.querySelector("b").textContent, x.querySelector(".nv-iq").textContent]);
    await p.screenshot({ path: `${carpeta}/selector-maximo-${ancho}.png` });
    o.unica = await p.locator(".nv-nota").first().innerText();
    // El deslizador cambia el esfuerzo sin salir del nivel, y otra tarjeta, el proveedor.
    const mover = (v) => p.$eval(".nv-esfuerzo input", (x, i) => { x.value = i; x.dispatchEvent(new Event("input", { bubbles: true })); x.dispatchEvent(new Event("change", { bubbles: true })); }, v);
    o.pasos = await p.$eval(".nv-esfuerzo input", (x) => Number(x.max) + 1);
    await p.setViewportSize({ width: ancho === 390 ? 375 : ancho, height: 667 });
    await mover("1"); // el 0 es Auto
    await p.waitForTimeout(100);
    o.deslizado = await p.evaluate(() => ({ nivel: document.querySelector(".nv-parada.on").dataset.nivel, tarjeta: document.querySelector(".nv-tarjeta.on b").textContent, abierta: document.querySelector(".c-opciones").open }));
    o.bajaDeslizador = await p.evaluate(() => { const m = document.querySelector(".c-opciones-menu"); return m.scrollHeight <= m.clientHeight + 1; });
    await p.screenshot({ path: `${carpeta}/selector-deslizador-${ancho}.png` });
    await p.setViewportSize({ width: ancho, height: 844 });
    // Arrastrar de Máximo a Rápido, con el dedo o el ratón: al soltar elige, y la hoja sigue abierta y no encoge.
    const altoAntes = await p.$eval(".c-opciones-menu", (m) => m.offsetHeight);
    const centro = (id) => p.$eval(`[data-nivel="${id}"] i`, (x) => { const r = x.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
    const de = await centro("maximo"), a = await centro("rapido");
    await p.mouse.move(de.x, de.y);
    await p.mouse.down();
    await p.mouse.move((de.x + a.x) / 2, a.y, { steps: 6 });
    o.tirador = await p.locator(".nv-tirador").count();
    await p.screenshot({ path: `${carpeta}/selector-arrastrar-${ancho}.png` });
    await p.mouse.move(a.x + 8, a.y, { steps: 6 });
    await p.mouse.up();
    await p.waitForSelector('.nv-parada.on[data-nivel="rapido"]');
    o.arrastre = await p.evaluate((antes) => ({ abierta: document.querySelector(".c-opciones").open, tirador: document.querySelectorAll(".nv-tirador").length, encoge: document.querySelector(".c-opciones-menu").offsetHeight < antes }), altoAntes);
    // La ✕ y «atrás» la cierran sin salir de la conversación nueva.
    const estado = () => p.evaluate(() => ({ abierta: document.querySelector(".c-opciones").open, chat: !!document.querySelector(".c-form") }));
    await p.click(".c-opc-x");
    await p.waitForTimeout(150);
    o.equis = await estado();
    await p.click(".c-opciones > summary");
    await p.waitForSelector(".nv-parada");
    if (movil) { await p.waitForFunction(() => history.state && history.state.h); await p.goBack(); await p.waitForTimeout(200); o.atras = await estado(); await p.click(".c-opciones > summary"); }
    await p.click('[data-nivel="maximo"]');
    await p.waitForSelector('.nv-parada.on[data-nivel="maximo"]');
    // Escape quita el globo y nada más; un esfuerzo guardado a mano no deshace el nivel.
    await p.waitForFunction(() => document.querySelector(".nv-globo").matches(":popover-open"));
    await p.keyboard.press("Escape");
    o.escape = await p.evaluate(() => ({ globo: document.querySelector(".nv-globo").matches(":popover-open"), menu: document.querySelector(".c-opciones").open }));
    await p.evaluate(() => localStorage.setItem("sb.esfuerzo", JSON.stringify({ opus: "max" })));
    await p.click('[data-nivel="alto"]');
    await p.waitForSelector('.nv-parada.on[data-nivel="alto"]');
    o.alto = await p.$eval(".c-opciones-t", (x) => x.textContent);
    await p.click(".nv-para");
    await p.evaluate(() => localStorage.removeItem("sb.esfuerzo"));
    await p.click(".c-concreto > summary");
    o.desplegado = await p.evaluate(() => ({ cerrados: document.querySelectorAll(".c-prov:not([open])").length, logos: document.querySelectorAll(".c-prov b .nv-logo").length,
      comparar: document.querySelector(".c-comparar").open, puntos: document.querySelectorAll(".pa-punto").length }));
    await p.click(".c-comparar > summary");
    await p.waitForSelector(".c-pareto .pa-etiqueta");
    await p.waitForTimeout(200);
    Object.assign(o, await p.evaluate(() => {
      const menu = document.querySelector(".c-opciones-menu"), r = menu.getBoundingClientRect();
      const cajas = [...menu.querySelectorAll(".pa-etiqueta")].map((t) => t.getBoundingClientRect());
      let pisadas = 0;
      cajas.forEach((a, i) => cajas.slice(i + 1).forEach((c) => { if (a.left < c.right - 1 && c.left < a.right - 1 && a.top < c.bottom - 3 && c.top < a.bottom - 3) pisadas++; }));
      return {
        grupos: [...menu.querySelectorAll(".c-prov > summary b")].map((x) => x.textContent),
        accesos: [...menu.querySelectorAll(".c-acceso")].map((x) => x.textContent),
        puntos: menu.querySelectorAll(".pa-punto").length, grafico: menu.querySelector(".c-pareto").textContent, pisadas,
        dentro: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0, lista: menu.querySelector('[data-modelo]').checkVisibility(), desborda: menu.scrollWidth > menu.clientWidth + 1,
      };
    }));
    const foto = (n) => p.screenshot({ path: `${carpeta}/selector-${n}-${ancho}.png` });
    await foto("inicio");
    await p.locator('.c-pareto .pa-punto[data-id="opencode-go/glm-5.4"]').click();
    await p.waitForSelector('.c-modelos [data-modelo="opencode-go/glm-5.4"].on', { state: "attached" });
    o.elegido = await p.$eval(".c-pareto .pa-punto.elegido", (x) => x.dataset.id);
    o.abierto = await p.$eval(".c-opciones", (d) => d.open);
    o.niveles = await p.$$eval("[data-esfuerzo]", (bs) => bs.map((x) => x.dataset.esfuerzo));
    await p.click('[data-esfuerzo="high"]');
    await foto("esfuerzo");
    o.boton = await p.$eval(".c-opciones-t", (x) => x.textContent);
    // El esfuerzo es de cada modelo: el de GLM no se le pega a MiniMax.
    await p.locator('.c-pareto .pa-punto[data-id="opencode-go/minimax-m4"]').click();
    o.otro = await p.$eval("[data-esfuerzo].on", (x) => x.dataset.esfuerzo);
    await p.locator('.c-pareto .pa-punto[data-id="opencode-go/glm-5.4"]').click();
    if (movil) await p.touchscreen.tap(20, 20); // el fondo de la hoja la cierra
    else await p.click(".c-opciones > summary");
    await p.waitForSelector(".c-opciones:not([open])");
    await p.fill(".c-form textarea", "Hola");
    const [req] = await Promise.all([p.waitForRequest((r) => r.url().endsWith("/api/sesiones") && r.method() === "POST"), p.click(".c-enviar")]);
    const { model, effort } = req.postDataJSON();
    o.enviado = { model, effort };
    out[ancho] = o;
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
