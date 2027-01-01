// Graba la demo: levanta `servidor.py`, maneja la web real con Playwright y guarda los fotogramas y
// un guion de tiempos (`rec.json`) con el que `montar.js` compone el vídeo.
// Uso: node grabar.js <carpeta-de-trabajo> [en|es]   (con PLAYWRIGHT_NODE y BANDEJA_PYTHON)
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require(process.env.PLAYWRIGHT_NODE);

const trabajo = path.resolve(process.argv[2]);
const PUERTO = Number(process.env.DEMO_PUERTO || 8917);
const BASE = `http://127.0.0.1:${PUERTO}/`;
const PC = { width: 1100, height: 587 }; // con la columna de «Tus proyectos» al lado del Feed
const TEL = { width: 375, height: 667 };
const IDIOMA = process.argv[3] || "en";
// Lo que se toca y lo que se escribe, en cada idioma (las respuestas, en claude_falso.py).
const T = {
  en: { locale: "en-US", portada: "Big photo", articulo: "Monday at 9", proyecto: "App", pide: "Add dark mode to the app", conv: "Dark mode", fin: "dark-mode" },
  es: { locale: "es-ES", portada: "Foto grande", articulo: "El lunes a las 9", proyecto: "App", pide: "Añade un modo oscuro a la app", conv: "Modo oscuro", fin: "modo-oscuro" },
}[IDIOMA];
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

// --- el reloj del vídeo: solo corre mientras se graba ----------------------------------------------
const rec = { pc: PC, tel: TEL, frames: { pc: [], tel: [] }, cursor: { pc: [], tel: [] }, clicks: [], scenes: [] };
let acumulado = 0, desde = 0;
const vt = () => acumulado + (desde ? (Date.now() - desde) / 1000 : 0);
const grabando = () => desde !== 0;
const seguir = () => { if (!desde) desde = Date.now(); };
const pausar = () => { if (desde) { acumulado = vt(); desde = 0; } };

let n = 0;
async function foto(page, dev) {
  const t = vt();
  const f = `${dev}-${String(n++).padStart(5, "0")}.jpg`;
  await page.screenshot({ path: path.join(trabajo, f), type: "jpeg", quality: 93, caret: "initial" });
  rec.frames[dev].push({ t, f });
  return f;
}
function camara(page, dev) {
  let vivo = true;
  const bucle = (async () => {
    while (vivo) {
      if (grabando()) await foto(page, dev).catch(() => {});
      else await esperar(30);
    }
  })();
  return () => { vivo = false; return bucle; };
}

const escena = (caption, layout) => rec.scenes.push({ t: vt(), caption, layout });
async function mover(page, dev, destino, dur = 0.7) {
  let p = destino;
  if (typeof destino.boundingBox === "function") {
    const b = await destino.boundingBox();
    p = { x: b.x + Math.min(b.width / 2, 120), y: b.y + b.height / 2 };
  }
  rec.cursor[dev].push({ t: vt(), dur, x: p.x, y: p.y });
  await esperar(dur * 1000);
  if (dev === "pc") await page.mouse.move(p.x, p.y);
  return p;
}
async function pulsar(page, dev, locator, dur = 0.7) {
  await mover(page, dev, locator, dur);
  rec.clicks.push({ t: vt(), dev });
  await esperar(160);
  await locator.click();
}

// La publicación del Feed que tiene ese botón.
const opcion = (page, texto) => page.locator(".cj-post button", { hasText: texto }).first();

async function main() {
  const casa = fs.mkdtempSync(path.join(trabajo, "srv-"));
  const log = fs.openSync(path.join(trabajo, "servidor.log"), "w");
  const srv = spawn(process.env.BANDEJA_PYTHON || "python3", [path.join(__dirname, "servidor.py"), casa, String(PUERTO), IDIOMA], { stdio: ["ignore", log, log] });
  let b, pc, tel;
  try {
    for (let i = 0; ; i++) {
      if (srv.exitCode !== null || i > 240) throw new Error("el servidor de la demo no arrancó (servidor.log)");
      try { if ((await fetch(`${BASE}api/salud`)).ok) break; } catch (_) { /* aún no */ }
      await esperar(500);
    }
    b = await chromium.launch();
    const entrar = async (opciones) => {
      const c = await b.newContext({ colorScheme: "dark", locale: T.locale, ...opciones });
      await c.addInitScript(() => localStorage.setItem("sb.primeros.oculto", "1"));
      // Lo contestado sale al cerrarse el «deshacer», que de serie dura 50 s: aquí, recortado como las demás esperas.
      await c.addInitScript(() => { window.__sbDeshacerMs = 2500; });
      const p = await c.newPage();
      await p.goto(BASE);
      await p.fill('input[name="usuario"]', "demo");
      await p.fill('input[name="password"]', "demo-bandeja-ejemplo");
      await p.click("#form-login button[type=submit]");
      await p.waitForSelector("html[data-sb-listo]");
      // El Feed con las tres preguntas ya redactadas.
      // Las que acaban de redactarse se ofrecen con un botón («Ver 2 publicaciones»): al recargar, ya están puestas.
      for (let i = 0; (await p.locator(".cj-post").count()) < 3; i++) {
        if (i > 20) throw new Error("el Feed no enseña las tres preguntas");
        await esperar(3000);
        await p.reload();
        await p.waitForSelector("html[data-sb-listo]");
        await esperar(1000);
      }
      await p.evaluate(() => document.fonts.ready);
      return p;
    };
    pc = await entrar({ viewport: PC, deviceScaleFactor: 2 });
    tel = await entrar({ viewport: TEL, deviceScaleFactor: 2.5, isMobile: true, hasTouch: true });
    await pc.bringToFront();
    await esperar(1500);

    // 1 · Un solo Feed con las preguntas de tres proyectos -------------------------------------------
    await pc.mouse.move(900, 500);
    rec.cursor.pc.push({ t: 0, dur: 0, x: 900, y: 500 });
    const parar = camara(pc, "pc");
    await foto(pc, "pc");
    escena("feed", "pc");
    seguir();
    await esperar(900);
    await mover(pc, "pc", { x: 240, y: 110 }, 0.7);
    await esperar(500);
    await mover(pc, "pc", { x: 240, y: 300 }, 0.6);
    await esperar(700);

    // 2 · Contestar con un toque ---------------------------------------------------------------------
    escena("answer", "pc");
    await esperar(300);
    await pulsar(pc, "pc", opcion(pc, T.portada), 0.8);
    await mover(pc, "pc", { x: 640, y: 420 }, 0.6);
    await esperar(2000);

    // 3 · Encargar algo ------------------------------------------------------------------------------
    escena("start", "pc");
    await pulsar(pc, "pc", pc.locator("[data-micro]:visible").first(), 0.7);
    const chip = pc.locator(".mic-proys .chip", { hasText: T.proyecto });
    await chip.waitFor();
    await pulsar(pc, "pc", chip, 0.5);
    const caja = pc.locator(".mic-hoja textarea");
    await caja.click();
    await caja.pressSequentially(T.pide, { delay: 30 });
    await esperar(300);
    pausar();
    // El móvil ya tiene abierta la lista de conversaciones cuando se envía.
    await tel.bringToFront();
    await tel.locator('.bbar [data-view="chat"]').click();
    await tel.locator(".c-sesiones .c-ses-tt").first().waitFor();
    await pc.bringToFront();
    seguir();
    await pulsar(pc, "pc", pc.locator(".mic-enviar:visible"), 0.4);
    await esperar(1200);
    pausar();

    // 4 · Verlo en el móvil --------------------------------------------------------------------------
    await tel.bringToFront();
    const conv = tel.locator(".c-sesiones .c-ses-tt", { hasText: T.conv }).first();
    await conv.waitFor({ timeout: 20000 });
    rec.cursor.tel.push({ t: vt(), dur: 0, x: 300, y: 560 });
    await foto(tel, "tel");
    const pararTel = camara(tel, "tel");
    escena("phone", "duo");
    seguir();
    await esperar(300);
    await pulsar(tel, "tel", conv, 0.5);
    await tel.locator(".c-turnos").getByText(T.fin).first().waitFor({ timeout: 60000 });
    await esperar(1300);

    // 5 · Y contestar desde allí ---------------------------------------------------------------------
    escena("tap", "duo");
    await pulsar(tel, "tel", tel.locator('.bbar [data-view="cartas"]'), 0.5);
    await opcion(tel, T.articulo).waitFor();
    await esperar(800);
    await pulsar(tel, "tel", opcion(tel, T.articulo), 0.6);
    // La respuesta sale al cerrarse el «deshacer»: entonces se quita también del Feed del ordenador.
    await opcion(pc, T.articulo).waitFor({ state: "detached", timeout: 30000 });
    await esperar(1500);
    escena("end", "end");
    await esperar(2400);
    pausar();
    rec.fin = vt();
    await parar();
    await pararTel();
    fs.writeFileSync(path.join(trabajo, "rec.json"), JSON.stringify(rec));
    console.log(`grabados ${rec.fin.toFixed(1)} s · ${rec.frames.pc.length} fotogramas de PC · ${rec.frames.tel.length} del móvil`);
  } catch (e) {
    if (pc) await pc.screenshot({ path: path.join(trabajo, "fallo.png") }).catch(() => {});
    if (tel) await tel.screenshot({ path: path.join(trabajo, "fallo-tel.png") }).catch(() => {});
    throw e;
  } finally {
    // Lo que sigue «en marcha» son procesos aparte: se para antes de apagar el servidor.
    if (pc) {
      await pc.evaluate(async () => {
        const { sessions = [] } = await window.SBN.api("/api/sesiones");
        for (const s of sessions) await window.SBN.api(`/api/sesiones/${s.id}/parar`, { metodo: "POST" }).catch(() => {});
      }).catch(() => {});
    }
    if (b) await b.close();
    srv.kill();
  }
}
main().catch((e) => { console.error(e); process.exit(1); });
