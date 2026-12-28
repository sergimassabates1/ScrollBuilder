// El cursor y lo escrito frente a los repintados: el buscador del tablero, «Otra fecha» de la Bandeja y
// una «Nota opcional» olvidada con el cursor dentro.
// Uso: node repintado_campos_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.clock.install();
  // Lo que «llega de nuevas» en la Bandeja: cambia el título de la acción y obliga a repintar la lista.
  let cambio = 0;
  await p.route("**/api/bandeja", async (ruta) => {
    const r = await ruta.fetch();
    const j = await r.json();
    if (cambio) for (const t of j.acciones_tuyas) t.title += ` (cambio ${cambio})`;
    await ruta.fulfill({ response: r, json: j });
  });
  const llegaAlgo = async () => {
    cambio += 1;
    await p.evaluate(() => window.SBN.cambios([["tasks", "T-1"]]));
    await dormir(600);
  };
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-pregunta="q1"]', { timeout: 10000 });
  await dormir(500);
  const out = {};
  const pintado = () => p.evaluate(() => (document.body.textContent.match(/\(cambio (\d)\)/) || [])[1] || "");

  // «Otra fecha»: el campo sigue siendo el mismo aunque llegue algo a media fecha.
  await p.getByText("Acciones tuyas").click();
  await p.getByRole("button", { name: "Otra fecha" }).first().click();
  const fecha = await p.$("input.dc-fecha");
  await llegaAlgo();
  out.fecha = await fecha.evaluate((e) => [e.isConnected, e === document.activeElement]);
  await p.evaluate(() => document.activeElement.blur());
  await p.clock.fastForward(1000);
  await dormir(300);
  out.trasSalir = await pintado();

  // Una fecha a medias y olvidada no se vacía: su campo guarda solo, así que no se rehace.
  await p.getByRole("button", { name: "Otra fecha" }).first().click();
  await p.keyboard.press("Escape"); // el calendario que abre el botón
  await p.keyboard.type("12"); // un tramo de la fecha puesto y el resto no
  const media = await p.$("input.dc-fecha");
  await llegaAlgo();
  await p.clock.fastForward(31000);
  await dormir(300);
  out.fechaMedia = await media.evaluate((e) => [e.isConnected, e === document.activeElement, e.validity.badInput]);
  await p.evaluate(() => document.activeElement.blur());
  await p.clock.fastForward(1000);
  await dormir(300);

  // Una nota olvidada: a los 30 s se pone al día la vista y el cursor vuelve donde estaba.
  const nota = p.locator('[data-pregunta="q1"] .pq-nota');
  await nota.click();
  await p.keyboard.type("hola");
  await p.keyboard.press("ArrowLeft");
  await p.keyboard.press("ArrowLeft");
  await llegaAlgo();
  out.antes = await pintado();
  await p.clock.fastForward(31000);
  await dormir(300);
  out.despues = await pintado();
  out.nota = await p.evaluate(() => {
    const a = document.activeElement;
    return [a.className, a.value, a.selectionStart];
  });
  await p.screenshot({ path: `${carpeta}/repintado-nota.png` });
  await p.evaluate(() => document.activeElement.blur());

  // Un acento a medias (composición) no se rompe aunque se pasen los 30 s.
  const cdp = await p.context().newCDPSession(p);
  const acento = async () => cdp.send("Input.imeSetComposition", { text: "´", selectionStart: 1, selectionEnd: 1 });
  const rematar = async () => cdp.send("Input.insertText", { text: "é" });
  await nota.fill("");
  await nota.click();
  await p.keyboard.type("caf");
  await acento();
  await llegaAlgo();
  await p.clock.fastForward(31000);
  await dormir(300);
  await rematar();
  out.acentoNota = await nota.inputValue();
  await p.evaluate(() => document.activeElement.blur());

  // El buscador del tablero: un repintado del sondeo no lo quita, y al teclear sigue filtrando.
  await p.evaluate(() => window.BandejaExt.irA("todas"));
  await p.locator("#q").click();
  const q = await p.$("#q");
  await p.evaluate(() => window.SBT.render());
  out.buscador = await q.evaluate((e) => [e.isConnected, e === document.activeElement]);
  await p.keyboard.type("caf");
  await acento();
  await rematar();
  out.acentoBuscador = await p.locator("#q").inputValue();
  await p.locator("#q").fill("");
  await p.locator("#q").click();
  await p.keyboard.type("zzzz");
  await dormir(300);
  out.filtra = await p.evaluate(() => [document.activeElement.id, document.activeElement.value,
    document.querySelector("#content").textContent.includes("Llamar al proveedor")]);
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
