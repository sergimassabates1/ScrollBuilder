// La ficha de una tarea no pisa la fecha que se cambió desde otro sitio mientras el cursor estaba en el
// campo: ni sin haber tocado nada, ni después de haber guardado ya la propia.
// Uso: node fechas_ajenas_navegador.js <ruta de playwright> <url> <carpeta> <fecha propia> <fecha ajena>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, propia, ajena] = [process.argv[3], process.argv[5], process.argv[6]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, locale: "en-US", serviceWorkers: "block" });
  // Para saber cuándo ha llegado el cambio ajeno a los datos de la página.
  await ctx.route(/tablero[^/]*\.js/, async (r) => {
    const res = await r.fetch();
    const js = (await res.text()).replace("function scheduleRender(){", "window.__datos=()=>D;function scheduleRender(){");
    await r.fulfill({ response: res, body: js });
  });
  const errores = [];
  const pagina = async () => {
    const q = await ctx.newPage();
    q.setDefaultTimeout(15000);
    q.on("pageerror", (e) => errores.push(e.message));
    await q.goto(base);
    return q;
  };
  const p = await pagina();
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.getByText("Acciones tuyas").waitFor();
  const otra = await pagina();
  const enviado = [];
  p.on("request", (r) => {
    if (r.method() === "PATCH") enviado.push(r.postDataJSON().cambios.due);
  });

  const abrir = async (id) => {
    await p.reload();
    await p.getByText("Acciones tuyas").click();
    await p.locator(`.row[data-open="${id}"]`).click({ position: { x: 5, y: 5 } });
    await p.locator('[data-act="tkfechas"]').click(); // las fechas, tras su pastilla
    await p.locator('input[data-tf="due"]').click({ position: { x: 8, y: 8 } });
  };
  const cambiarDesdeOtroSitio = async (id) => {
    await otra.evaluate(
      async ([id, due]) => {
        const d = await SBN.api(`/api/datos?docs=tasks/${id}`);
        await SBN.api(`/api/tareas/${id}`, { metodo: "PATCH", cuerpo: { if_version: d.tasks[0].version, cambios: { due } } });
      },
      [id, ajena],
    );
    await p.waitForFunction(([id, due]) => window.__datos().tasks[id].due === due, [id, ajena], { timeout: 30000 });
  };

  const out = {};
  // Sin tocar el campo.
  await abrir("T-1");
  await cambiarDesdeOtroSitio("T-1");
  await p.keyboard.press("Escape");
  await dormir(800);
  out.sinTocar = enviado.splice(0);

  // Con la propia ya guardada y el cursor todavía dentro.
  await abrir("T-2");
  const [a, m, d] = propia.split("-");
  await p.keyboard.type(`${m}${d}${a}`);
  await p.keyboard.press("Enter");
  await p.waitForFunction((due) => window.__datos().tasks["T-2"].due === due, propia, { timeout: 30000 });
  await cambiarDesdeOtroSitio("T-2");
  await p.reload();
  await dormir(800);
  out.yaGuardada = enviado.splice(0);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
