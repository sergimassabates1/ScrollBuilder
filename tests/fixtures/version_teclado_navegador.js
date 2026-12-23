// Dos cosas que molestaban en el móvil. Uso: node version_teclado_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
// A. Una versión nueva de la web NO recarga la página sola: sale un aviso «Recargar» que dice qué cambia.
// B. Con el cursor en un cuadro de texto fuera de la Bandeja y el Chat (el Mazo), el repintado del tablero no lo saca del DOM
//    (si no, el móvil cierra el teclado cada 10 s, cuando el sondeo repinta).
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  const errores = [];
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  // Contexto nuevo: siempre hay que entrar. `fill` espera al formulario; `isVisible` no, y lo saltaba.
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]', { timeout: 10000 });
  const out = {};

  // --- A ---
  await p.evaluate(() => { window.__marca = "misma-pagina"; });
  await p.route("**/api/yo?*", async (route) => {
    const r = await route.fetch();
    const j = await r.json();
    await route.fulfill({ response: r, json: { ...j, web: "otra-version", cambios: ["ext/nucleo/cartas.js", "ext/nucleo/cartas.css", "tablero.js", "voz-pcm.js", "sw.js"] } });
  });
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await p.waitForSelector(".version-nueva", { timeout: 5000 });
  await dormir(1500); // si fuese a recargar sola, ya lo habría hecho
  out.marcaTrasAviso = await p.evaluate(() => window.__marca);
  out.avisoTexto = await p.locator(".version-nueva").innerText();
  out.avisoTitle = await p.locator(".version-nueva .vn-t").getAttribute("title");
  out.botones = await p.locator(".version-nueva button").count();
  await p.screenshot({ path: `${carpeta}/aviso-version.png` });
  // El aviso se arrastra donde no tape, se descarta con ✕ y esa versión no vuelve a avisar.
  const caja = () => p.locator(".version-nueva").boundingBox();
  const a0 = await caja();
  await p.mouse.move(a0.x + 20, a0.y + 10);
  await p.mouse.down();
  await p.mouse.move(a0.x - 180, a0.y - 90, { steps: 20 });
  await dormir(300);
  await p.mouse.up();
  await dormir(400);
  const a1 = await caja();
  out.movido = { dx: Math.round(a1.x - a0.x), dy: Math.round(a1.y - a0.y) };
  await p.click(".version-nueva .vn-x");
  await p.evaluate(() => window.dispatchEvent(new Event("focus")));
  await dormir(800);
  out.trasDescartar = await p.locator(".version-nueva").count();

  // --- B ---
  const r = await p.evaluate(async () => {
    const ta = document.createElement("textarea");
    ta.className = "cj-ta";
    document.querySelector("#root .main").append(ta); // dentro de lo que el tablero rehace, fuera de la Bandeja y del Chat
    ta.focus();
    const antes = document.activeElement === ta;
    window.SBT.render(); // lo que hace el sondeo cada 10 s al llegar un cambio
    await new Promise((res) => setTimeout(res, 150));
    const durante = { enDom: ta.isConnected, enfocada: document.activeElement === ta };
    ta.blur();
    await new Promise((res) => setTimeout(res, 900)); // al soltar el cuadro, lo pendiente se repinta
    return { antes, durante, trasSoltar: { enDom: ta.isConnected } };
  });
  out.cuadro = r;
  // C. Con el cursor en un cuadro, cambiar de vista (una notificación, «atrás») sigue funcionando.
  out.navegar = await p.evaluate(async () => {
    const ta = document.createElement("textarea");
    document.querySelector("#root").append(ta);
    ta.focus();
    window.SBT.setView("chat");
    await new Promise((res) => setTimeout(res, 300));
    return { vista: !!document.querySelector(".chat") };
  });
  out.errores = errores;
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
