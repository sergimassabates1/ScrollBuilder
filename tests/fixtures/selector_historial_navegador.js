// La hoja del modelo en el móvil y «atrás»: un paso cada vez, también al recargar, enviar o cambiar de conversación.
// Uso: node selector_historial_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const entrar = async (ancho) => {
    const movil = ancho < 761;
    const p = await (await b.newContext({ viewport: { width: ancho, height: 844 }, hasTouch: movil, isMobile: movil, reducedMotion: "reduce" })).newPage();
    p.setDefaultTimeout(10000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await p.evaluate(() => window.SBT.setView("chat"));
    return p;
  };
  const abrirHoja = async (p) => {
    await p.click(".c-opciones > summary");
    await p.waitForSelector(".nv-parada");
    await p.waitForFunction(() => innerWidth > 760 || (history.state && history.state.h));
  };
  const estado = (p) => p.evaluate(() => [SBN.conversacion(), !!document.querySelector(".c-opciones[open]")]);
  const atras = async (p) => { await p.goBack(); await p.waitForTimeout(150); return estado(p); };
  const casos = {
    recargar: async () => {
      const p = await entrar(390);
      await p.locator(".c-ses", { hasText: "Charla uno" }).click();
      await abrirHoja(p);
      await p.reload();
      await p.waitForSelector(".c-opciones");
      await p.waitForFunction(() => history.state && history.state.sb && !history.state.h);
      return [await estado(p), await atras(p)];
    },
    cambiar: async () => {
      const p = await entrar(390);
      await p.locator(".c-ses", { hasText: "Charla uno" }).click();
      await abrirHoja(p);
      await p.evaluate(() => SBN.abrirSesion("a2"));
      await p.waitForTimeout(150);
      const o = [await estado(p)];
      await abrirHoja(p);
      return [...o, await atras(p), await atras(p), await atras(p)];
    },
    volver: async () => { // «‹» con la hoja abierta: a la lista, y «atrás» no reabre la conversación
      const p = await entrar(390);
      await p.locator(".c-ses", { hasText: "Charla uno" }).click();
      await abrirHoja(p);
      await p.evaluate(() => document.querySelector(".c-volver").click());
      await p.waitForFunction(() => !SBN.conversacion());
      return [await estado(p), await p.evaluate(() => history.state.d)];
    },
    vista: async () => { // salir a otra vista con la hoja abierta: al volver está cerrada
      const p = await entrar(390);
      await p.locator(".c-ses", { hasText: "Charla uno" }).click();
      await abrirHoja(p);
      await p.evaluate(() => window.SBT.setView("bandeja"));
      await p.waitForTimeout(150);
      return [await atras(p), await atras(p)];
    },
    enviar: async () => {
      const p = await entrar(390);
      await p.getByRole("button", { name: /Nueva/ }).first().click();
      let soltar;
      const espera = new Promise((r) => { soltar = r; });
      await p.route("**/api/sesiones", async (r) => { if (r.request().method() === "POST") await espera; await r.continue(); });
      await p.fill(".c-form textarea", "Hola");
      const pide = p.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/sesiones"));
      await p.click(".c-form button[type=submit]");
      await pide;
      await abrirHoja(p);
      soltar();
      await p.waitForFunction(() => SBN.conversacion() && SBN.conversacion() !== "+");
      await p.waitForTimeout(150);
      return [(await estado(p))[1], await atras(p)];
    },
    raton: async () => { // soltar fuera sin haber arrastrado no deja la curva enganchada
      const p = await entrar(1280);
      await p.getByRole("button", { name: /Nueva/ }).first().click();
      await abrirHoja(p);
      const c = await p.$eval('[data-nivel="medio"] i', (x) => { const r = x.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
      const fondo = await p.$eval(".nv-curva", (x) => x.getBoundingClientRect().bottom);
      await p.mouse.move(c.x, c.y);
      await p.mouse.down();
      await p.mouse.move(c.x, fondo + 30, { steps: 5 });
      await p.mouse.up();
      await p.mouse.move(c.x, c.y, { steps: 5 });
      await p.mouse.move(c.x + 60, c.y, { steps: 5 });
      const tirador = await p.locator(".nv-tirador").count();
      await p.mouse.move(5, 5);
      await p.keyboard.press("Escape");
      await p.keyboard.press("Escape");
      return [tirador, (await estado(p))[1]];
    },
  };
  // De uno en uno: los seis cargando la app a la vez no llegaban a abrirla con el PC cargado.
  for (const [k, f] of Object.entries(casos)) { try { out[k] = await f(); } catch (e) { out[k] = String(e.stack).slice(0, 900); } }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
