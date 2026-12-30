// El Mazo del paquete en un navegador real, sin extensiones: node mazo_navegador.js <playwright> <url> <carpeta de capturas>
// Imprime en la última línea un JSON con las medidas. Datos ficticios de test_web_mazo_navegador.py.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

const claves = (p) => p.evaluate(() => fetch("/api/bandeja").then((x) => x.json()).then((d) => d.preguntas.map((q) => q.id).sort()));
const clic = (p, sel) => p.evaluate((x) => document.querySelector(x).click(), sel);
const actual = (p) => p.getAttribute(".cj-carta:not([data-viejo])", "data-tipo");
const inicio = async (p) => { for (let i = 0; i < 10; i++) { await clic(p, ".cj-paso.ant"); await p.waitForTimeout(40); } await p.waitForTimeout(300); };
// pasa de carta (como con el dedo) hasta la del tipo pedido
const ir = async (p, tipo) => {
  await inicio(p);
  for (let i = 0; i < 10; i++) {
    if ((await actual(p)) === tipo) return true;
    if (await p.locator(".cj-paso.sig").isDisabled()) return false;
    await clic(p, ".cj-paso.sig");
    await p.waitForTimeout(250);
  }
  return false;
};

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  // la ventana de Deshacer real es de 50 s; aquí 4 s para no esperar
  await ctx.addInitScript(() => { window.__sbDeshacerMs = 4000; window.__sbMazoMontones = true; });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => res.errores.push(e.message));
  p.on("response", (r) => { if (r.status() >= 400 && !/\/api\/yo$/.test(r.url())) res.errores.push(`${r.status()} ${r.url()}`); });
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector(".cj .cj-bloque", { timeout: 20000 });
  await p.waitForTimeout(800);

  // 1) la portada: la pestaña Mazo es la que se abre y los montones son uno por proyecto
  res.vista = await p.evaluate(() => (window.SBT && SBT.vista ? SBT.vista() : null));
  res.montones = await p.evaluate(() => [...document.querySelectorAll(".cj-bloque")].map((x) => [x.dataset.scope, Number(x.dataset.n)]));
  res.cuenta = ((await p.textContent(".cj-sub")) || "").trim();
  res.insignia = await p.evaluate(() => { const i = document.querySelector('[data-view="cartas"] .badge, [data-view="cartas"] .ins, [data-view="cartas"] .n'); return i ? i.textContent.trim() : null; });
  res.sinExtension = await p.evaluate(() => ({ tipos: [...new Set([...document.querySelectorAll(".cj-sello")].map((s) => s.dataset.tipo))].sort(), ext: typeof (window.SBCARTAS_EXT || {}).push }));
  await p.screenshot({ path: `${OUT}/mazo-portada.png` });

  // 2) la carta: se abre el montón de «demo», con una pregunta de Sí / No y otra de opciones
  await p.click('.cj-bloque[data-scope="demo"]');
  await p.waitForSelector(".cj-carta");
  res.tiposDeDemo = [];
  for (const t of ["pregunta", "sino"]) res.tiposDeDemo.push([t, await ir(p, t)]);
  await ir(p, "sino");
  res.carta = await p.evaluate(() => { const c = document.querySelector(".cj-carta:not([data-viejo])"); return { tipo: c.dataset.tipo, titulo: c.querySelector(".cj-titulo").textContent.trim(), respuestas: [...c.querySelectorAll(".cj-resp [data-resp]")].map((x) => x.dataset.resp) }; });
  await p.screenshot({ path: `${OUT}/mazo-carta.png` });

  // 3) contestar «No» y Deshacer: la carta vuelve y el servidor no recibe nada
  const clave = await p.getAttribute(".cj-carta:not([data-viejo])", "data-key");
  res.antes = await claves(p);
  await p.click('.cj-resp [data-resp="no"]');
  await p.waitForSelector(".cj-undo.cuenta:visible");
  res.aviso = await p.locator(".cj-undo.cuenta:visible").getAttribute("aria-label");
  res.barra = await p.locator(".cj-aviso:visible").count();
  await p.click(".cj-undo:visible");
  await p.waitForTimeout(400);
  res.vuelve = await p.evaluate((k) => !!document.querySelector(`.cj-carta[data-key="${k}"]`), clave);
  await p.waitForTimeout(4500);
  res.trasDeshacer = await claves(p);

  // 4) contestar de verdad: pasada la ventana, la respuesta sale y la tarea deja de esperar
  await ir(p, "sino");
  await p.click('.cj-resp [data-resp="no"]');
  await p.waitForSelector(".cj-undo.cuenta:visible");
  await p.screenshot({ path: `${OUT}/mazo-deshacer.png` });
  await p.waitForTimeout(4800);
  res.tras = await claves(p);

  // 5) la voz: lo que la llamada usa del Mazo está en la página
  await p.keyboard.press("Escape");
  await p.waitForTimeout(400);
  res.voz = await p.evaluate(() => {
    const V = window.SBCARTAS;
    if (!V) return null;
    const orden = V.orden();
    return { funciones: ["estado", "abrir", "orden", "retener", "soltar", "deshacer", "cerrar"].filter((f) => typeof V[f] === "function"), orden: Array.isArray(orden) ? orden.length : null };
  });
  // 6) lo que no quieres que te pregunten: la portada dice cuántas quedan fuera y «Mostrar» las trae
  await p.evaluate(() => window.SBN.api("/api/mazo/preferencias", { metodo: "PUT", cuerpo: { no_preguntar: ["opciones"] } }));
  await p.reload();
  await p.waitForSelector(".cj .cj-bloque", { timeout: 20000 });
  await p.waitForSelector(".cj-fuera:not([hidden])", { timeout: 20000 });
  const montones = () => p.evaluate(() => [...document.querySelectorAll(".cj-bloque")].map((x) => x.dataset.scope).sort());
  res.fuera = { texto: ((await p.textContent(".cj-fuera")) || "").trim(), antes: await montones() };
  await p.click(".cj-fuera");
  await p.waitForSelector('.cj-bloque[data-scope="demo"]', { timeout: 20000 });
  res.fuera.tras = await montones();
  res.fuera.guardadas = await p.evaluate(() => window.SBN.api("/api/mazo/preferencias").then((d) => d.no_preguntar || (d.preferencias || {}).no_preguntar));
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
