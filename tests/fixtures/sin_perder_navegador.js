// Cuatro sitios donde una fecha o una imagen se perdían: guardar la fecha de la ficha falla; un inicio
// posterior al fin entre dos cambios ajenos; las imágenes de «Otra…» al repintar la pregunta; y «Otra fecha»
// recargada justo cuando la tarea cambió.
// Uso: node sin_perder_navegador.js <ruta de playwright> <url> <carpeta> <imagen> <año> <día al que posponer>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, imagen, anio, pospuesta] = [process.argv[3], process.argv[5], process.argv[6], process.argv[7]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const tecleo = (mes, dia) => `${mes}${dia}${anio}`;

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 }, locale: "en-US", serviceWorkers: "block" });
  // Para saber cuándo ha llegado el cambio ajeno a los datos de la página.
  await ctx.route(/tablero[^/]*\.js/, async (r) => {
    const res = await r.fetch();
    const js = (await res.text()).replace("function scheduleRender(){", "window.__datos=()=>D;function scheduleRender(){");
    await r.fulfill({ response: res, body: js });
  });
  const errores = [], out = {};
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

  const abrir = async (id, campo) => {
    await p.reload();
    await p.getByText("Acciones tuyas").click();
    await p.locator(`.row[data-open="${id}"]`).click({ position: { x: 5, y: 5 } });
    await p.locator(`input[data-tf="${campo}"]`).click({ position: { x: 8, y: 8 } });
  };
  // La ficha se cierra con `history.back()`, que tarda: recargar antes de que acabe la reabre. La abierta es
  // `history.state.o`; el «atrás» se retrasa aquí para que esperar otra cosa falle siempre, no a veces.
  const cerrarFicha = async () => {
    await p.evaluate(() => {
      const atras = history.back.bind(history);
      history.back = () => setTimeout(atras, 400);
    });
    await p.keyboard.press("Escape");
    await p.waitForFunction(() => !(history.state && history.state.o));
  };
  const cambiar = async (id, cambios) => {
    await otra.evaluate(
      async ([id, cambios]) => {
        const d = await SBN.api(`/api/datos?docs=tasks/${id}`);
        await SBN.api(`/api/tareas/${id}`, { metodo: "PATCH", cuerpo: { if_version: d.tasks[0].version, cambios } });
      },
      [id, cambios],
    );
  };
  const llega = (id, f, v) => p.waitForFunction(([id, f, v]) => window.__datos().tasks[id][f] === v, [id, f, v], { timeout: 30000 });
  const enElServidor = (id) => otra.evaluate(async (id) => (await SBN.api(`/api/datos?docs=tasks/${id}`)).tasks[0].data, id);

  // 1. Guardar falla (sin conexión): al salir del campo se vuelve a intentar.
  await abrir("T-1", "due");
  let cortar = true;
  await p.route("**/api/tareas/T-1", (r) => (cortar && r.request().method() === "PATCH" ? r.abort() : r.fallback()));
  await p.keyboard.type(tecleo("10", "31"));
  await p.keyboard.press("Enter");
  await dormir(1000);
  cortar = false;
  await p.evaluate(() => document.activeElement.blur());
  await dormir(1500);
  out.reintento = (await enElServidor("T-1")).due;
  await cerrarFicha();

  // 2. Cambio ajeno del fin, un inicio que lo pasa, otro cambio ajeno: salir no pisa el segundo.
  await abrir("T-2", "start");
  await cambiar("T-2", { start: `${anio}-03-01` });
  await llega("T-2", "start", `${anio}-03-01`);
  await p.keyboard.type(tecleo("12", "31")); // después del fin: no vale
  await p.keyboard.press("Enter");
  await dormir(500);
  await cambiar("T-2", { start: `${anio}-04-01` });
  await llega("T-2", "start", `${anio}-04-01`);
  await p.evaluate(() => document.activeElement.blur());
  await dormir(1500);
  out.inicio = (await enElServidor("T-2")).start;
  await cerrarFicha();

  // 3. La pregunta se repinta (otra tarjeta con su id): la imagen de «Otra…» sigue y se envía.
  await p.evaluate(() => {
    window.__enviado = [];
    window.__nueva = () => SBP.tarjeta({ id: "pq-1", conAdjuntos: true, enviar: async (t, r, adj) => window.__enviado.push(adj), preguntas: [{ header: "Color", question: "¿Qué color?", options: [{ label: "Azul" }, { label: "Verde" }] }] });
    const c = window.__nueva();
    c.el.id = "prueba-pq";
    document.body.prepend(c.el);
  });
  const vieja = p.locator("#prueba-pq");
  await vieja.locator(".pq-otra-op input").check();
  await vieja.locator('input[type="file"]').setInputFiles(imagen);
  await p.waitForFunction(() => document.querySelector("#prueba-pq .c-adj-item:not(.subiendo)"));
  await p.evaluate(() => { const c = window.__nueva(); c.el.id = "prueba-pq"; document.querySelector("#prueba-pq").replaceWith(c.el); });
  out.chips = await vieja.locator(".c-adj-item").count();
  await vieja.locator(".pq-acts button").last().click();
  await dormir(500);
  out.adjuntos = await p.evaluate(() => (window.__enviado[0] || []).length);

  // 4. «Otra fecha» tecleada, la tarea cambia y se recarga: la fecha no desaparece en silencio.
  await p.reload();
  await p.getByText("Acciones tuyas").click();
  await p.getByRole("button", { name: "Otra fecha" }).first().click();
  await p.keyboard.press("Escape"); // el calendario que abre el botón
  const [a, m, d] = pospuesta.split("-");
  await p.keyboard.type(`${m}${d}${a}`);
  const id = await p.locator(".row[data-open]", { has: p.locator("input.dc-fecha:not([hidden])") }).getAttribute("data-open");
  await cambiar(id, { title: "Cambiada desde otro sitio" });
  await p.reload();
  const fila = p.locator(".pend-fila", { hasText: "Posponer" }).filter({ hasText: "no se pudo enviar" }); // mientras se reenvía dice «guardado»
  const sale = await fila.waitFor({ timeout: 10000 }).then(() => true, () => false); // sin ella, el resultado dice que se perdió
  out.fila = sale ? await fila.locator(".pend-txt").textContent() : "";
  if (sale) {
    await p.screenshot({ path: `${process.argv[4]}/sin-enviar.png` });
    await fila.getByRole("button", { name: "Reenviar" }).click();
    await fila.waitFor({ state: "detached" });
  }
  out.pospuesta = [id, String((await enElServidor(id)).snoozeUntil || "").slice(0, 10)];

  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
