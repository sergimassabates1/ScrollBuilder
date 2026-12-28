// 👎, texto, «Enviar» y recargar antes de que se guarde: la opinión llega entera, y lo último que se quiso gana.
// node opinion_cola_navegador.js <playwright> <url> <ancho> <alto> <usuario> <marca>
// `marca`: «paquete» (pulgares de `mazo_web`) o «propio» (los de una extensión con nota). Datos ficticios.
const [, , PW, URL, W, H, USUARIO, MARCA] = process.argv;
const { chromium } = require(PW);
const { quitar } = require("./rutas");
const SEL = MARCA === "paquete"
  ? { si: '.val-voto[data-voto="like"]', no: '.val-voto[data-voto="dislike"]', campo: ".val-campo", enviar: ".val-tira > button.pri" }
  : { si: '.valora-voto[data-n="5"]', no: '.valora-voto[data-n="1"]', campo: ".valora-campo", enviar: ".valora-guardar" };
const RUTA = "**/api/valoraciones";

(async () => {
  const b = await chromium.launch();
  const movil = Number(W) < 600;
  const ctx = await b.newContext({ viewport: { width: Number(W), height: Number(H) }, isMobile: movil, hasTouch: movil, serviceWorkers: "block" });
  const p = await ctx.newPage();
  const out = { errores: [] };
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(URL);
  await p.fill('input[name="usuario"]', USUARIO);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("button[type=submit]");

  const montar = async (id) => {
    await p.waitForFunction(() => window.SBN && window.SBN.valorador && window.SBN.valorador({ que: { tipo: "visual", id: "sonda" }, titulo: "s", pide: "x" }), null, { timeout: 15000, polling: 250 });
    await p.evaluate((id) => {
      document.getElementById("prueba")?.remove();
      const v = window.SBN.valorador({ que: { tipo: "visual", id }, titulo: id, clase: "imagen", autor: { persona: "Claude" }, pide: "prueba" });
      const caja = document.createElement("div");
      caja.id = "prueba";
      caja.style.cssText = "position:fixed;inset:0 0 auto 0;z-index:99999;background:#fff;color:#000;padding:8px";
      caja.append(v.sello, v.lineas, v.tira);
      document.body.append(caja);
    }, id);
  };
  const tocar = (q) => p.click(`#prueba ${q}`);
  const opinar = async (texto) => { await tocar(SEL.no); await p.fill(`#prueba ${SEL.campo}`, texto); await tocar(SEL.enviar); await p.waitForTimeout(150); };
  const cortar = () => p.route(RUTA, (r) => (r.request().method() === "POST" ? r.abort() : r.continue()));
  const volver = () => quitar(p, RUTA);
  // Lo vigente en el servidor, cuando ya no queda nada por enviar.
  const vigente = async (id) => {
    const enCola = () => p.evaluate(async () => {
      const db = await new Promise((ok) => { const q = indexedDB.open("sb-envios"); q.onsuccess = () => ok(q.result); });
      const todos = await new Promise((ok) => { const q = db.transaction("items").objectStore("items").getAll(); q.onsuccess = () => ok(q.result); });
      db.close();
      return todos.filter((i) => i.ruta === "/api/valoraciones").length;
    });
    for (let n = 0; await enCola(); n++) {
      if (n > 180) throw new Error(`${id}: la cola no se vacía`);
      await p.waitForTimeout(250);
    }
    return p.evaluate(async ([id, marca]) => {
      const r = await (await fetch("/api/valoraciones")).json();
      const d = r.valoraciones.map((x) => x.data || x).find((x) => x.que.id === id);
      if (!d) return null;
      return marca === "paquete" ? [d.voto, d.comentario] : [d.nota >= 4 ? "like" : "dislike", d.opinion || ""];
    }, [id, MARCA]);
  };

  // 1. Guardado de 3 s y recarga con el 👎 aún guardándose.
  await montar("lenta");
  await p.route(RUTA, async (r) => {
    if (r.request().method() === "POST") await new Promise((ok) => setTimeout(ok, 3000));
    await r.continue().catch(() => null); // la de la página que se cerró ya no existe
  });
  await opinar("Más contraste");
  await p.reload();
  out.lenta = await vigente("lenta");
  await volver();

  // 2. Sin conexión: recargar y que vuelva después.
  await montar("cortada");
  await cortar();
  await opinar("Falta el menú");
  await p.reload();
  await p.waitForTimeout(500);
  await volver();
  out.cortada = await vigente("cortada");

  // 3. Cambia de opinión, ya recargada, con lo anterior todavía en la cola.
  await montar("cambia");
  await cortar();
  await opinar("No me convence");
  await p.reload();
  await montar("cambia");
  await tocar(SEL.si);
  await p.waitForTimeout(150);
  await volver();
  out.cambia = await vigente("cambia");

  // 4. Quita el voto (solo el paquete: tocar el pulgar marcado) con lo anterior en la cola.
  if (MARCA === "paquete") {
    await montar("quita");
    await cortar();
    await opinar("Sobra texto");
    await tocar(SEL.no);
    await volver();
    out.quita = await vigente("quita");
  }
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
