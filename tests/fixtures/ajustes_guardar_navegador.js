// Ajustes › «Tareas automáticas»: los topes se guardan solo con su botón (o Intro), manda el último toque, cada
// cambio se aplica sobre lo último guardado, el freno no espera su turno y un fallo se ve.
// Uso: node ajustes_guardar_navegador.js <playwright> <url>.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];
const dormir = (ms) => new Promise((ok) => setTimeout(ok, ms));

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], casos: {} };
  const MOVIL = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
  const PC = { viewport: { width: 1280, height: 900 } };
  const abrir = async (opciones, reloj) => {
    const p = await (await b.newContext({ serviceWorkers: "block", ...opciones })).newPage();
    p.on("pageerror", (e) => out.errores.push(e.message));
    if (reloj) await p.clock.install();
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
    await p.evaluate(() => window.BandejaExt.irA("ajustes"));
    const au = p.locator(".au");
    await au.locator(".au-pct").first().waitFor();
    if (!(await au.locator(".au-topes").count())) await au.getByRole("radio", { name: "Más" }).click();
    await au.getByLabel("Como mucho a la vez").waitFor();
    return { p, au, max: au.getByLabel("Como mucho a la vez"), techo: au.getByLabel("Otro tope semanal (%)"),
      guardar: au.getByRole("button", { name: "Guardar topes" }), radio: (n) => au.getByRole("radio", { name: n, exact: true }) };
  };
  const leer = (p) => p.evaluate(async () => {
    const d = await window.SBN.api("/api/automaticas");
    const c = d.concurrencia;
    return { max: c.max, techo: c.techo, aLaVez: d.aLaVez, limite: d.limite, todo: d.pausa.todo, scopes: [...d.pausa.scopes].sort() };
  });
  // Lo guardado, cuando ya cumple `vale` (o lo que haya al cabo de unos segundos)
  const hasta = async (p, vale) => {
    let d;
    for (let i = 0; i < 60; i += 1) { d = await leer(p); if (vale(d)) return true; await dormir(100); }
    return d;
  };
  const escribir = async (p, campo, texto) => { await campo.click(); await campo.fill(""); await p.keyboard.type(texto); };
  const caso = (nombre, valor) => { out.casos[nombre] = valor; };

  // Manda el último toque: un tope escrito y sin guardar no pisa el botón que se toca después
  for (const [donde, opciones, tocar] of [["movil", MOVIL, (l) => l.tap()], ["pc", PC, (l) => l.click({ delay: 90 })]]) {
    const { p, au, max, techo, guardar, radio } = await abrir(opciones);
    await escribir(p, max, "9");
    await tocar(radio("2"));
    await dormir(600);
    let d = await leer(p);
    const escrito = () => au.locator(".au-num").evaluateAll((l) => l.map((e) => e.value).join(""));
    caso(`${donde} a la vez manda`, d.max === null && d.aLaVez === 2 && (await escrito()) === "" ? true : [d, await escrito()]);
    await radio("Más").click();
    await escribir(p, techo, "60");
    await tocar(radio("90 %"));
    await dormir(600);
    d = await leer(p);
    caso(`${donde} limite manda`, d.techo === null && d.limite === 90 && (await escrito()) === "" ? true : [d, await escrito()]);
    // Salir del campo o tocar otra cosa no guarda; lo escrito sigue ahí y «Guardar topes» lo manda
    await au.getByRole("radio", { name: "Más" }).click();
    await escribir(p, max, "7");
    await tocar(au.getByRole("button", { name: "Pausar todo" }));
    await au.getByRole("button", { name: "Reanudar todo" }).waitFor();
    d = await leer(p);
    caso(`${donde} sin guardar`, d.max === null && (await max.inputValue()) === "7" && (await au.locator(".au-topes .au-mal").innerText()) === "Sin guardar" ? true : d);
    await tocar(guardar);
    caso(`${donde} boton`, await hasta(p, (x) => x.max === 7));
    await escribir(p, max, "8");
    await p.keyboard.press("Enter");
    caso(`${donde} intro`, await hasta(p, (x) => x.max === 8));
    await au.getByRole("button", { name: "Reanudar todo" }).click();
    await hasta(p, (x) => !x.todo);
    await p.context().close();
  }

  // Red lenta: pausar un proyecto y luego otro pausa los dos; «Pausar todo» va por delante de lo que no contesta
  {
    const { p, au, max, guardar } = await abrir(PC);
    const pausar = (nombre) => au.locator(".au-mando", { hasText: nombre }).getByRole("button", { name: "Pausar", exact: true });
    await p.route("**/api/automaticas/pausa", async (r) => { await dormir(800); await r.continue(); });
    await pausar("Tienda online").click();
    await dormir(200);
    await pausar("Blog de recetas").click({ force: true }); // se ve apagado, pero se puede tocar
    caso("dos pausas", await hasta(p, (x) => x.scopes.join() === "blog,web"));
    await p.unroute("**/api/automaticas/pausa");
    let soltarRuta;
    const atascada = new Promise((ok) => { soltarRuta = ok; });
    await p.route("**/api/automaticas/concurrencia", async (r) => { await atascada; await r.continue(); });
    await escribir(p, max, "5");
    await guardar.click();
    await au.getByRole("button", { name: "Pausar todo" }).click();
    caso("freno delante", await hasta(p, (x) => x.todo && x.max !== 5));
    await au.getByRole("button", { name: "Reanudar todo" }).waitFor();
    soltarRuta();
    caso("lo atascado llega", await hasta(p, (x) => x.todo && x.max === 5));
    await au.getByRole("button", { name: "Reanudar todo" }).waitFor();
    await p.context().close();
  }

  // Una pulsación sin final no frena los repintados: ni al cambiar de ventana ni pasados unos segundos
  {
    const { p, au } = await abrir(PC, true);
    const frenado = () => p.evaluate(() => window.SBN.escribiendo());
    await dormir(500); // lo que quede por repintar al abrir
    await p.evaluate(() => document.querySelector(".au h2").scrollIntoView({ block: "center" }));
    const caja = await au.locator("h2").boundingBox();
    const bajar = async (button) => { await p.mouse.move(caja.x + 5, caja.y + 5); await p.mouse.down({ button }); };
    await bajar("left");
    const abajo = await frenado();
    await p.evaluate(() => window.dispatchEvent(new Event("blur")));
    const trasVentana = await frenado();
    caso("ventana", abajo === true && trasVentana === false ? true : [abajo, trasVentana]);
    await p.mouse.up();
    await bajar("left");
    await p.clock.fastForward(5000);
    caso("tope", (await frenado()) === false);
    await p.mouse.up();
    await p.clock.fastForward(100);
    await bajar("middle");
    caso("otro boton", (await frenado()) === false);
    await p.context().close();
  }

  // Un campo olvidado se suelta a los 30 s sin guardar nada: se conserva lo escrito
  {
    const { p, max } = await abrir(MOVIL, true);
    const enCampo = () => p.evaluate(() => document.activeElement.tagName === "INPUT");
    const antes = (await leer(p)).max;
    await escribir(p, max, "1");
    await p.clock.fastForward(20000);
    await p.keyboard.type("2");
    await p.clock.fastForward(20000);
    const tecleando = await enCampo();
    await p.clock.fastForward(11000);
    await p.clock.fastForward(1000);
    const d = await leer(p);
    caso("olvidado", tecleando && !(await enCampo()) && d.max === antes && (await max.inputValue()) === "12" ? true : [tecleando, await enCampo(), d.max]);
    await p.context().close();
  }

  // Un fallo se ve junto al pulgar, se dice que no hay conexión y no lo borra el guardado de otra cosa
  {
    const { p, au } = await abrir(MOVIL);
    const pausar = (nombre) => au.locator(".au-mando", { hasText: nombre }).getByRole("button", { name: "Pausar", exact: true });
    // Sin las pausas de los casos de antes
    await p.evaluate(() => window.SBN.api("/api/automaticas/pausa", { metodo: "PUT", cuerpo: { scopes: [] } }));
    await p.reload();
    await p.waitForSelector('[data-view="chat"]', { state: "attached" });
    await p.evaluate(() => window.BandejaExt.irA("ajustes"));
    await au.locator(".au-mando").first().waitFor();
    await p.route("**/api/automaticas/pausa", (r) => r.abort());
    await pausar("Tienda online").tap();
    const aviso = au.locator(".au-aviso .pm-aviso");
    await aviso.waitFor();
    await p.unroute("**/api/automaticas/pausa");
    await pausar("Blog de recetas").tap();
    await hasta(p, (x) => x.scopes.join() === "blog");
    await dormir(400);
    caso("aviso de otro", (await aviso.count()) === 1);
    out.aviso = await aviso.innerText();
    const caja = await au.locator(".au-aviso").boundingBox();
    caso("aviso a la vista", caja.y > 0 && caja.y + caja.height < 844 ? true : caja);
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
