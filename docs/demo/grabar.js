// Graba la demo: levanta `servidor.py`, maneja la web real con Playwright y guarda los fotogramas y
// un guion de tiempos (`rec.json`) con el que `montar.js` compone el vídeo.
// Uso: node grabar.js <carpeta-de-trabajo>   (con PLAYWRIGHT_NODE y BANDEJA_PYTHON)
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require(process.env.PLAYWRIGHT_NODE);

const trabajo = path.resolve(process.argv[2]);
const PUERTO = Number(process.env.DEMO_PUERTO || 8917);
const BASE = `http://127.0.0.1:${PUERTO}/`;
const PC = { width: 1024, height: 548 }; // por debajo de 1001 px el chat esconde la lista
const TEL = { width: 375, height: 667 };
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

// --- el reloj del vídeo: solo corre mientras se graba ----------------------------------------------
const rec = { pc: PC, tel: TEL, frames: { pc: [], tel: [] }, cam: { pc: [], tel: [] }, cursor: { pc: [], tel: [] }, clicks: [], scenes: [], stills: {} };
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
// La cámara enseña un recorte {x, y, w, h} de la pantalla, siempre por bordes de bloques enteros.
const zoom = (dev, r, dur = 0.9) => rec.cam[dev].push({ t: vt(), dur, ...r });
const entera = (dev, dur = 0) => zoom(dev, { x: 0, y: 0, w: rec[dev].width, h: rec[dev].height }, dur);
async function recorte(page, selectores, margen) {
  const cajas = await Promise.all(selectores.map((s) => page.locator(s).first().boundingBox()));
  const x = Math.min(...cajas.map((c) => c.x)) - margen, y = Math.max(0, Math.min(...cajas.map((c) => c.y)) - margen);
  return { x, y, w: Math.max(...cajas.map((c) => c.x + c.width)) + margen - x, h: Math.max(...cajas.map((c) => c.y + c.height)) + margen - y };
}
// La columna de conversaciones, hasta la última fila que se ve entera.
async function panelLista(page) {
  const c = await page.locator(".c-lista").boundingBox();
  const abajo = await page.evaluate((tope) => Math.max(...[...document.querySelectorAll(".c-sesiones .c-ses-fila")].map((e) => e.getBoundingClientRect().bottom).filter((b) => b <= tope)), c.y + c.height);
  return { x: c.x, y: c.y, w: c.width, h: abajo - c.y };
}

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

// La fila de `titulo` ya no pregunta: la lista la ha pasado a «Trabajando».
const enMarcha = (page, titulo) =>
  page.waitForFunction((t) => [...document.querySelectorAll(".c-sesiones .c-ses-tt")].some((e) => e.textContent === t && !e.closest("button, li, div.c-ses, a")?.textContent.includes("Te pregunta")), titulo, { timeout: 15000 });

async function main() {
  const casa = fs.mkdtempSync(path.join(trabajo, "srv-"));
  const log = fs.openSync(path.join(trabajo, "servidor.log"), "w");
  const srv = spawn(process.env.BANDEJA_PYTHON || "python3", [path.join(__dirname, "servidor.py"), casa, String(PUERTO)], { stdio: ["ignore", log, log] });
  let b, pc, sesiones = [];
  try {
    for (let i = 0; ; i++) {
      if (srv.exitCode !== null || i > 120) throw new Error("el servidor de la demo no arrancó (servidor.log)");
      try { if ((await fetch(`${BASE}api/salud`)).ok) break; } catch (_) { /* aún no */ }
      await esperar(500);
    }
    b = await chromium.launch();
    const pagina = async (opciones) => {
      const c = await b.newContext({ colorScheme: "dark", locale: "es-ES", ...opciones });
      await c.addInitScript(() => localStorage.setItem("sb.primeros.oculto", "1"));
      // La fila «sin enviar» asoma un instante al contestar: en la demo parecería un fallo.
      await c.addInitScript(() => addEventListener("DOMContentLoaded", () => {
        const e = document.createElement("style");
        e.textContent = "#pend-envio{visibility:hidden!important}";
        document.head.append(e);
      }));
      return c.newPage();
    };
    pc = await pagina({ viewport: PC, deviceScaleFactor: 2.5 });
    await pc.goto(BASE);
    await pc.fill('input[name="usuario"]', "demo");
    await pc.fill('input[name="password"]', "demo-bandeja-ejemplo");
    await pc.click("#form-login button[type=submit]");
    await pc.waitForSelector("html[data-sb-listo]");
    for (const [scope, texto] of [["tienda", "Arregla el formulario de pedidos"], ["app", "Prepara la galería de fotos"]]) {
      const r = await pc.evaluate(([s, t]) => window.SBN.api("/api/sesiones", { metodo: "POST", cuerpo: { texto: t, scope: s } }), [scope, texto]);
      sesiones.push(r.session.id);
    }
    await esperar(2500);
    const vista = async (v) => {
      await pc.evaluate((v) => sessionStorage.setItem("sb-vista", v), v);
      await pc.reload();
      await pc.waitForSelector("html[data-sb-listo]");
      await pc.evaluate(() => document.fonts.ready);
      await esperar(900);
    };
    const fila = (titulo) => pc.locator(".c-sesiones .c-ses-tt", { hasText: titulo }).first();

    // 1 · La lista: quién te necesita, quién trabaja y qué terminó -----------------------------------
    await vista("chat");
    await fila("Fotos ligeras").click();
    await pc.locator(".c-turnos li").first().waitFor();
    await esperar(800);
    await pc.mouse.move(640, 300);
    rec.cursor.pc.push({ t: 0, dur: 0, x: 640, y: 300 });
    let parar = camara(pc, "pc");
    await foto(pc, "pc");
    escena("inbox", "pc");
    entera("pc");
    seguir();
    await esperar(600);
    await mover(pc, "pc", { x: 190, y: 196 }, 0.8);
    await esperar(700);
    await mover(pc, "pc", { x: 190, y: 350 }, 0.7);
    await esperar(700);

    // 2 · Contestar con un botón ---------------------------------------------------------------------
    escena("answer", "pc");
    await pulsar(pc, "pc", fila("Portada"), 0.6);
    const opcion = pc.locator(".c-turnos .pq-op", { hasText: "Foto grande" });
    await opcion.waitFor();
    await esperar(900);
    await pulsar(pc, "pc", opcion, 0.6);
    await esperar(200);
    await pulsar(pc, "pc", pc.locator(".c-turnos .pq-acts .btn.pri"), 0.5);
    await mover(pc, "pc", { x: 240, y: 330 }, 0.6);
    await enMarcha(pc, "Portada"); // la lista la pasa a «Trabajando»
    await esperar(700);

    // 3 · Empezar trabajo en otro proyecto -----------------------------------------------------------
    escena("start", "pc");
    await pulsar(pc, "pc", pc.getByRole("button", { name: "Nueva", exact: true }), 0.5);
    const chip = pc.locator(".c-empresas .chip", { hasText: "App" });
    await chip.waitFor();
    await pulsar(pc, "pc", chip, 0.5);
    const caja = pc.locator(".c-form textarea");
    await caja.click();
    await caja.pressSequentially("Añade un modo oscuro a la app", { delay: 15 });
    await pulsar(pc, "pc", pc.locator(".c-form .c-enviar"), 0.4);
    await mover(pc, "pc", { x: 860, y: 420 }, 0.5);
    await pc.getByText("Queda en la rama").waitFor({ timeout: 30000 });
    await esperar(400);
    pausar();
    await esperar(300);
    rec.stills.hero = await foto(pc, "pc");

    // 4 · Suscripciones y gasto ----------------------------------------------------------------------
    await vista("integraciones");
    await pc.locator('.in-card[data-id="claude"]').waitFor();
    await esperar(600);
    await pc.mouse.move(800, 400);
    rec.cursor.pc.push({ t: vt(), dur: 0, x: 800, y: 400 });
    await foto(pc, "pc");
    escena("spend", "pc");
    entera("pc");
    seguir();
    await esperar(500);
    // Primer plano de los planes y los topes: de la primera tarjeta a la fila de imágenes, sin partir ninguna.
    const planes = await recorte(pc, ['.in-card[data-id="claude"]', '.in-card[data-id="opencode"]', '.in-card[data-id="openrouter"]', '.in-card[data-id="openai"]'], 12);
    const arriba = (await pc.locator(".in-resumen").boundingBox()).y - 10; // con el total del mes
    planes.h += planes.y - arriba;
    planes.y = arriba;
    zoom("pc", planes, 0.8);
    await esperar(900);
    await mover(pc, "pc", { x: 150, y: 205 }, 0.6);
    await esperar(600);
    await mover(pc, "pc", { x: 150, y: 430 }, 0.6);
    await esperar(800);
    entera("pc", 0.6);
    await mover(pc, "pc", { x: 700, y: 3 }, 0.6);
    await esperar(250);
    await pulsar(pc, "pc", pc.locator(".uso-btn"), 0.4);
    await pc.locator(".uso-pop:not([hidden])").waitFor();
    zoom("pc", await recorte(pc, [".uso-btn", ".uso-pop"], 8), 0.7);
    await mover(pc, "pc", { x: 2000, y: 900 }, 0.5);
    await esperar(2000);
    pausar();

    // 5 · Seguir en el móvil -------------------------------------------------------------------------
    await pc.keyboard.press("Escape");
    await vista("ajustes");
    const conectar = pc.getByRole("button", { name: "Conectar un móvil" });
    await conectar.waitFor();
    await esperar(1200);
    await pc.locator("#aj-movil").evaluate((e) => e.scrollIntoView({ block: "center" }));
    await esperar(600);
    const creado = pc.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith("/api/movil"));
    await conectar.click();
    const { url } = await (await creado).json();
    await pc.locator(".mv-qr").evaluate((i) => i.decode());
    await pc.mouse.move(2000, 900);
    await esperar(300);
    await foto(pc, "pc");
    escena("phone", "qr");
    zoom("pc", await recorte(pc, ["#aj-movil"], 10), 0);
    rec.cursor.pc.push({ t: vt(), dur: 0, x: 2000, y: 900 });
    seguir();
    await esperar(2200);
    pausar();
    const tel = await pagina({ viewport: TEL, deviceScaleFactor: 3, isMobile: true, hasTouch: true });
    await tel.goto(`${BASE}movil#${new URL(url).hash.slice(1)}`);
    await tel.waitForSelector("html[data-sb-listo]", { timeout: 15000 });
    await tel.getByText("El lunes a las 9").first().waitFor();
    await tel.evaluate(() => document.fonts.ready);
    await esperar(1500);
    rec.stills.tel = await foto(tel, "tel");
    const pararTel = camara(tel, "tel");
    rec.cursor.tel.push({ t: vt(), dur: 0, x: 300, y: 560 });
    // El ordenador vuelve al chat, con la misma pregunta abierta, y al lado se ve solo su lista entera.
    await vista("chat");
    const entendido = pc.getByRole("button", { name: "Entendido" });
    if (await entendido.isVisible().catch(() => false)) await entendido.click();
    await fila("Artículo").click();
    await pc.locator(".c-turnos .pq").waitFor();
    await pc.locator(".mv-aviso:not([hidden])").waitFor({ state: "hidden" }).catch(() => {});
    await esperar(600);
    await foto(pc, "pc");
    zoom("pc", await panelLista(pc), 0);
    rec.cursor.pc.push({ t: vt(), dur: 0, x: 2000, y: 900 });
    escena("phone", "duo");
    seguir();
    await esperar(800);
    await pulsar(tel, "tel", tel.locator('.bbar [data-view="chat"]'), 0.5);
    await esperar(600);
    await pulsar(tel, "tel", tel.locator(".c-sesiones .c-ses-tt", { hasText: "Artículo" }).first(), 0.5);
    const opcionTel = tel.locator(".c-turnos .pq-op", { hasText: "El lunes a las 9" });
    await opcionTel.waitFor();
    await esperar(600);
    await pulsar(tel, "tel", opcionTel, 0.5);
    await pulsar(tel, "tel", tel.locator(".c-turnos .pq-acts .btn.pri"), 0.5);
    await enMarcha(pc, "Artículo");
    zoom("pc", await panelLista(pc), 0.3); // al subir las filas cambia dónde acaba la última entera
    await esperar(2000);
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
    throw e;
  } finally {
    // Los dos trabajos «en marcha» son procesos aparte: se paran antes de apagar el servidor.
    for (const id of sesiones) await pc.evaluate((id) => window.SBN.api(`/api/sesiones/${id}/parar`, { metodo: "POST" }), id).catch(() => {});
    if (b) await b.close();
    srv.kill();
  }
}
main().catch((e) => { console.error(e); process.exit(1); });
