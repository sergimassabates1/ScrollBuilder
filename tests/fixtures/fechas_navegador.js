// Una fecha tecleada entera, en «Otra fecha» de la Bandeja y en la ficha de una tarea: se envía una
// sola vez, al salir o con Intro, y la que no vale se dice en pantalla.
// Uso: node fechas_navegador.js <ruta de playwright> <url> <carpeta> <fecha AAAA-MM-DD> <fin nuevo de la ficha>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, manana, nuevoFin] = [process.argv[3], process.argv[5], process.argv[6]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 }, locale: "en-US" })).newPage();
  p.setDefaultTimeout(15000);
  const errores = [], enviado = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("request", (r) => {
    if (r.method() === "POST" && r.url().includes("/posponer")) enviado.push(["posponer", r.postDataJSON().hasta.slice(0, 10)]);
    if (r.method() === "PATCH") enviado.push(["ficha", Object.values(r.postDataJSON().cambios)[0]]);
  });
  const [anio, mes, dia] = manana.split("-");
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.getByText("Acciones tuyas").click();
  const out = {};
  const otraFecha = async (texto) => {
    await p.getByRole("button", { name: "Otra fecha" }).first().click();
    await p.keyboard.press("Escape"); // el calendario que abre el botón
    await p.keyboard.type(texto);
    await dormir(400);
  };

  // Una pasada: ni se envía ni se deja sin explicar.
  await otraFecha("12312020");
  out.tecleando = enviado.splice(0);
  await p.keyboard.press("Enter");
  await dormir(400);
  out.pasada = enviado.splice(0);
  out.aviso = await p.locator("#aviso").textContent();
  await p.evaluate(() => document.activeElement.blur());
  await dormir(600);
  enviado.splice(0);

  // La ficha de la tarea, con un fin ya puesto: ningún paso intermedio se guarda; al salir, una vez.
  await p.locator('.row[data-open="T-1"]').click({ position: { x: 5, y: 5 } });
  await p.locator('[data-act="tkfechas"]').click(); // las fechas, tras su pastilla
  const fin = p.locator('input[data-tf="due"]');
  await fin.click({ position: { x: 8, y: 8 } });
  const [a2, m2, d2] = nuevoFin.split("-");
  await p.keyboard.type(`${m2}${d2}${a2}`);
  await dormir(600);
  out.fichaTecleando = enviado.splice(0);
  await p.keyboard.press("Enter");
  await dormir(600);
  await p.evaluate(() => document.activeElement.blur());
  await dormir(600);
  out.ficha = enviado.splice(0);
  await p.keyboard.press("Escape");
  await p.reload(); // la tarea, con la versión que dejó la ficha
  await p.getByText("Acciones tuyas").click();

  // La buena, en «Otra fecha»: nada hasta salir, y entonces una sola vez y con el año entero.
  await otraFecha(`${mes}${dia}${anio}`);
  out.sinSalir = enviado.splice(0);
  await p.evaluate(() => document.activeElement.blur());
  await dormir(1000);
  out.alSalir = enviado.splice(0);
  out.bandeja = await p.evaluate(async () => {
    const r = await fetch("/api/bandeja");
    return [r.status, ((await r.json()).pospuestas || []).map((t) => t.id)];
  });
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
