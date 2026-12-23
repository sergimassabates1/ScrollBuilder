// El hilo no se mueve al repintar el tablero y la flecha baja al final.
// Uso: node scroll_hilo_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 800 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  // El directo, en la mano: `fuente.onmessage(...)` hace de núcleo.
  await p.addInitScript(() => { window.EventSource = class { constructor() { window.fuente = this; this.readyState = 0; } close() {} }; });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click('#form-login button[type=submit]');
  await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
  const out = { cargas: {} };
  const estado = () => p.evaluate(() => {
    const c = document.querySelector(".c-turnos"), f = document.querySelector(".c-bajar");
    return { fondo: c.scrollHeight - c.scrollTop - c.clientHeight < 5, flecha: !!f && f.offsetParent !== null };
  });
  // Mete un marco y cuenta sus cargas: si el nodo sale del documento y vuelve, carga otra vez.
  const marco = (sel) => p.evaluate((s) => new Promise((ok) => {
    window.cargas = 0;
    const f = document.createElement("iframe"); f.srcdoc = "<p>hola</p>"; f.style.height = "60px";
    f.addEventListener("load", () => { window.cargas++; ok(); });
    document.querySelector(s).append(f);
  }), sel);
  const repintar = () => p.evaluate(async () => {
    for (let i = 0; i < 4; i++) { SBT.render(); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); }
  });

  await p.evaluate(() => window.BandejaExt.abrirSesion("sa"));
  await p.waitForFunction(() => document.querySelectorAll(".c-turnos .turno").length === 6); // la primera página
  await dormir(400);
  out.alAbrir = await estado();

  // Recién abierta: crece lo último y sigue abajo; si se sube (sin que el hilo reciba el gesto), ya no tira hacia abajo.
  out.pegado = await p.evaluate(async () => {
    const c = document.querySelector(".c-turnos"), u = [...c.querySelectorAll(".turno")].pop();
    const espera = () => new Promise((r) => setTimeout(r, 120));
    const x = document.createElement("div"); u.append(x); x.style.height = "200px"; await espera();
    const sigue = c.scrollHeight - c.scrollTop - c.clientHeight < 5;
    c.scrollTop -= 250; await espera();
    const y = c.scrollTop;
    x.style.height = "240px"; await espera();
    const quieto = c.scrollTop === y;
    x.remove();
    return { sigue, quieto };
  });

  // Al subir llegan los anteriores: lo que sigue prueba el hilo entero (12).
  await p.evaluate(() => { document.querySelector(".c-turnos").scrollTop = 0; });
  await p.waitForFunction(() => document.querySelectorAll(".c-turnos .turno").length === 12);
  await marco(".c-turnos .turno");
  await p.evaluate(() => { const c = document.querySelector(".c-turnos"); c.dispatchEvent(new Event("wheel")); c.scrollTop = 1500; });
  await dormir(300);
  out.arriba = await estado();
  await p.screenshot({ path: `${carpeta}/flecha-bajar.png` });
  out.saltos = await p.evaluate(async () => {
    const c = document.querySelector(".c-turnos"), y = c.scrollTop, malos = [];
    for (let i = 0; i < 6; i++) {
      SBT.render();
      if (c.scrollTop !== y) malos.push(c.scrollTop);
      await new Promise((r) => requestAnimationFrame(r));
      if (c.scrollTop !== y) malos.push(c.scrollTop);
    }
    return malos;
  });
  await dormir(400);
  out.cargas.chat = await p.evaluate(() => window.cargas);

  // Un run nuevo en el núcleo recarga el hilo entero: lo que se lee se queda a la misma altura.
  const altura = () => p.evaluate(() => [...document.querySelectorAll(".c-turnos .turno")][5].getBoundingClientRect().top);
  await p.evaluate(() => { document.querySelector(".c-turnos iframe").remove(); });
  await dormir(200);
  const antes = await altura();
  await p.evaluate(() => { window.viejo = document.querySelector(".c-turnos .turno"); });
  await p.evaluate(() => window.SBN.cambios([["runs", "nuevo"]]));
  await p.waitForFunction(() => !window.viejo.isConnected);
  await dormir(300);
  out.trasRecargarHilo = (await altura()) - antes;

  // Leyendo a media altura, al Feed; allí el hilo se recarga y, pasado el pegado al final, se vuelve: mismo sitio.
  out.trasFeed = [];
  for (const espera of [300, 2800]) {
    await p.evaluate(() => { const c = document.querySelector(".c-turnos"); c.scrollTop = 700; });
    await dormir(200);
    await p.evaluate(() => { window.hilo = document.querySelector(".c-turnos"); window.viejo = window.hilo.querySelector(".turno"); SBT.setView("cartas"); window.SBN.cambios([["runs", `otro${Math.random()}`]]); });
    await p.waitForFunction(() => !window.hilo.contains(window.viejo));
    await dormir(espera);
    await p.evaluate(() => SBT.setView("chat"));
    await dormir(500);
    out.trasFeed.push(await p.evaluate(() => document.querySelector(".c-turnos").scrollTop));
  }

  // El directo se reconecta y repite el último turno desde cero: quien lee dentro de él no sube.
  out.trasRepetir = await p.evaluate(async () => {
    const c = document.querySelector(".c-turnos");
    c.dispatchEvent(new Event("wheel")); c.scrollTop = c.scrollHeight - c.clientHeight - 150;
    const y = c.scrollTop;
    window.fuente.onmessage({ data: JSON.stringify({ type: "start", run: "r11" }) });
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    return c.scrollTop - y;
  });

  await p.waitForTimeout(1700);
  await p.evaluate(() => { document.querySelector(".c-turnos").scrollTop = 800; });
  await p.waitForSelector(".c-bajar", { state: "visible" });
  await p.click(".c-bajar");
  await dormir(1200);
  out.trasFlecha = await estado();

  await p.evaluate(() => SBT.setView("cartas"));
  await p.waitForSelector(".cj-vista");
  await dormir(300);
  await marco(".cj-vista");
  await repintar();
  await dormir(300);
  out.cargas.cartas = await p.evaluate(() => window.cargas);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
