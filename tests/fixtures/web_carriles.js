// Los carriles de subagentes en el Chat: de uno a dos, reconexión, salir y volver, y turno parado.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1300, height: 900 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("dialog", (d) => { errores.push("dialog"); d.dismiss(); });
  await p.addInitScript(() => {
    window.EventSource = class { constructor() { window.ES = this; this.readyState = 1; } close() {} };
    window.emite = (e) => window.ES.onmessage({ data: JSON.stringify(e) });
    window.lanza = (id, desc, hace, mas = {}, parent = null) => emite({ type: "tool", id, name: "Agent", summary: desc, input: `encargo ${id}`, parent, agent: { type: "general-purpose", description: desc, status: "running", startedAt: new Date(Date.now() - hace * 1000).toISOString(), ...mas } });
    window.estado = () => {
      const t = document.querySelector('.turno[data-run="viva"]');
      return {
        tarjetas: t.querySelectorAll(".carriles").length, abierta: !!t.querySelector(".carriles.abierta"),
        cuenta: (t.querySelector(".cl-cab small") || {}).textContent, sueltas: [...t.querySelectorAll(".agentes>.agente")].map((x) => x.dataset.id),
        filas: [...t.querySelectorAll("button.cl-fila")].map((f) => f.dataset.id), sel: (t.querySelector(".cl-fila.sel") || { dataset: {} }).dataset.id || null,
        duraciones: [...t.querySelectorAll("button.cl-fila .cl-dur")].map((x) => x.textContent),
        informe: (t.querySelector('.agente[data-id="a1"] .ag-informe') || {}).textContent, inyectado: t.querySelectorAll(".carriles img, .carriles script").length,
      };
    };
  });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => window.SBN && window.SBT);
  await p.evaluate(() => SBN.abrirSesion("s"));
  await p.waitForSelector('.turno[data-run="viva"]');
  await p.waitForFunction(() => window.ES && window.ES.onmessage);
  const r = {}, ver = async (n) => { await p.waitForTimeout(250); r[n] = await p.evaluate(() => estado()); };
  const empieza = () => p.evaluate(() => { emite({ type: "start", run: "viva", texto: "hola", createdAt: new Date(Date.now() - 70000).toISOString() }); lanza("a1", "Uno <img src=x onerror=alert(1)>", 60); });
  const sigue = () => p.evaluate(() => { emite({ type: "text", delta: "Sigo." }); lanza("a2", "Dos", 30, { activity: "<script>alert(1)</script>" }); lanza("a3", "Anidado", 20, {}, "a2"); });
  await empieza(); await ver("uno");
  await sigue(); await ver("varios");
  await p.click('button.cl-fila[data-id="a1"]');
  await empieza(); await sigue(); // el núcleo repite el run al reconectar
  await p.evaluate(() => emite({ type: "tool_result", id: "a1", output: "INFORME UNO", isError: false, agent: { status: "completed", endedAt: new Date().toISOString() } }));
  await ver("reconexion");
  await p.screenshot({ path: `${carpeta}/carriles.png` });
  await p.click(".c-ag-btn");
  await p.click('.c-mapa button.cl-fila[data-id="a2"]');
  await ver("desdePanel");
  await p.evaluate(() => SBT.setView("tablero"));
  await p.waitForTimeout(1300);
  await p.evaluate(() => SBT.setView("chat"));
  await ver("vuelta");
  await p.waitForTimeout(2100);
  await ver("despues");
  await p.evaluate(() => emite({ type: "done", run: { id: "viva", data: { status: "stopped", prompt: "hola", endedAt: new Date().toISOString() } } }));
  await ver("parado");
  console.log(JSON.stringify({ ...r, errores }));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
