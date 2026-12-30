// Los tres campos de fecha (inicio y fin de la ficha y «Otra fecha»), con el calendario de Chrome.
// Uso: node calendario_navegador.js <playwright> <url> <carpeta> <ancho> <fecha tecleada AAAA-MM-DD>.
// Una tarea por caso (`T-<campo><caso>`). Última línea: JSON con lo enviado antes de salir o recargar.
const { chromium } = require(process.argv[2]);
const [base, ancho, tecleada] = [process.argv[3], Number(process.argv[5]), process.argv[6]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: ancho, height: 844 }, locale: "en-US", serviceWorkers: "block" });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [], enviado = [];
  p.on("pageerror", (e) => errores.push(e.message));
  ctx.on("request", (r) => {
    if (r.method() === "POST" && r.url().includes("/posponer")) enviado.push(r.postDataJSON().hasta);
    if (r.method() === "PATCH") enviado.push(Object.values(r.postDataJSON().cambios)[0]);
  });
  const [anio, mes, dia] = tecleada.split("-");
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("#form-login", { state: "hidden" });
  await dormir(500);

  // Abre el campo como una persona: con su botón o su icono, y sale el calendario.
  const abrir = async (campo, tarea) => {
    await p.goto("about:blank"); // sin la ficha del caso anterior abierta
    await p.goto(base);
    await p.getByText("Acciones tuyas").first().waitFor();
    if (campo !== "otra") await p.evaluate((h) => { location.hash = h; }, tarea);
    await dormir(1200); // la real llega tras la copia y repinta
    if (campo === "otra") {
      await p.getByText("Acciones tuyas").first().click();
      const tarjeta = p.locator(`.row[data-open="${tarea}"]`);
      await tarjeta.getByRole("button", { name: "Otra fecha" }).click();
      return tarjeta.locator('input[type="date"]');
    }
    await p.locator('[data-act="tkfechas"]').click(); // las fechas, tras su pastilla
    const c = p.locator(`input[data-tf="${campo}"]`);
    await c.scrollIntoViewIfNeeded();
    const caja = await c.boundingBox();
    await c.click({ position: { x: caja.width - 14, y: caja.height / 2 } });
    return c;
  };
  const elegir = async () => { await dormir(400); await p.keyboard.press("ArrowRight"); await p.keyboard.press("Enter"); await dormir(700); };
  const teclear = async (campo, c, texto) => {
    await dormir(400);
    await p.keyboard.press("Escape"); // fuera el calendario
    if (campo !== "otra") await c.click({ position: { x: 10, y: 8 } });
    await p.keyboard.type(texto);
    await dormir(400);
  };
  const recargar = async () => { await p.reload(); await dormir(900); };

  const out = {};
  for (const campo of ["start", "due", "otra"]) {
    const t = (caso) => `T-${campo}-${caso}`.toUpperCase();
    const r = (out[campo] = {});

    await abrir(campo, t("elegir"));
    enviado.length = 0;
    await elegir();
    r.elegir = enviado.length; // antes de salir del campo y de recargar
    await recargar();

    let c = await abrir(campo, t("entera"));
    enviado.length = 0;
    await teclear(campo, c, `${mes}${dia}${anio}`);
    r.entera = enviado.length;
    await recargar();

    c = await abrir(campo, t("medias"));
    await teclear(campo, c, `${mes}${dia}${anio.slice(0, 3)}`);
    await recargar();

    await abrir(campo, t("salir"));
    await elegir();
    await p.evaluate(() => document.activeElement && document.activeElement.blur());
    await dormir(700);
    await recargar();

    if (campo === "otra") continue;
    // Calendario abierto con el teclado (Tab hasta su icono e Intro): lo elegido también se guarda ya.
    c = await abrir(campo, t("teclado"));
    await p.keyboard.press("Escape");
    await c.click({ position: { x: 10, y: 8 } });
    for (let i = 0; i < 3; i++) await p.keyboard.press("Tab");
    await p.keyboard.press("Enter");
    enviado.length = 0;
    await elegir();
    r.teclado = enviado.length;
  }
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
