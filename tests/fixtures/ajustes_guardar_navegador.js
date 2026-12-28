// Ajustes › «Tareas automáticas»: los topes se guardan solo con su botón (o Intro), manda el último toque, cada
// cambio se aplica sobre lo último guardado, el freno no espera su turno y un fallo se ve.
// Uso: node ajustes_guardar_navegador.js <playwright> <url>.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const base = process.argv[3];
const dormir = (ms) => new Promise((ok) => setTimeout(ok, ms));

// Una petición interceptada puede seguir viva al cerrar: su error no es de la prueba
const cerrar = async (p) => { await p.unrouteAll({ behavior: "ignoreErrors" }); await p.context().close(); };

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
    caso(`${donde} sin guardar`, d.max === null && (await max.inputValue()) === "7" && (await au.locator(".au-topes [role=status].au-mal").innerText()) === "Sin guardar" ? true : d);
    await tocar(guardar);
    caso(`${donde} boton`, await hasta(p, (x) => x.max === 7));
    await escribir(p, max, "8");
    await p.keyboard.press("Enter");
    caso(`${donde} intro`, await hasta(p, (x) => x.max === 8));
    await au.getByRole("button", { name: "Reanudar todo" }).click();
    await hasta(p, (x) => !x.todo);
    await cerrar(p);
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
    await quitar(p, "**/api/automaticas/pausa");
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
    await cerrar(p);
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
    await cerrar(p);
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
    await cerrar(p);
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
    await quitar(p, "**/api/automaticas/pausa");
    await pausar("Blog de recetas").tap();
    await hasta(p, (x) => x.scopes.join() === "blog");
    await dormir(400);
    caso("aviso de otro", (await aviso.count()) === 1);
    out.aviso = await aviso.innerText();
    const caja = await au.locator(".au-aviso").boundingBox();
    caso("aviso a la vista", caja.y > 0 && caja.y + caja.height < 844 ? true : caja);
    await cerrar(p);
  }
  // Si el PC no contesta (ni sí ni no), «Pausar todo» lo dice aunque tampoco conteste la relectura
  {
    const { p, au } = await abrir(PC, true);
    // Sin lo que dejaron frenado los casos de antes
    await p.evaluate(() => window.SBN.api("/api/automaticas/pausa", { metodo: "PUT", cuerpo: { todo: false, scopes: [] } }));
    await p.reload();
    await p.waitForSelector('[data-view="chat"]', { state: "attached" });
    await p.evaluate(() => window.BandejaExt.irA("ajustes"));
    await au.getByRole("button", { name: "Pausar todo" }).waitFor();
    await p.route("**/api/automaticas**", () => {});
    await au.getByRole("button", { name: "Pausar todo" }).click();
    await p.clock.fastForward(21000);
    await au.locator(".au-aviso .pm-aviso").waitFor({ timeout: 5000 });
    caso("sin contestar", true);
    await cerrar(p);
  }

  // «Parar también eso» gana a un «Reanudar todo» que la red entrega después
  {
    const { p, au } = await abrir(PC);
    await p.route("**/api/automaticas**", async (r) => { // como si hubiera algo en marcha
      if (r.request().method() === "PUT" && r.request().postDataJSON().todo === false) await retenida;
      const res = await r.fetch();
      await r.fulfill({ response: res, json: { ...(await res.json()), trabajando: 1 } });
    });
    let entregar;
    const retenida = new Promise((ok) => { entregar = ok; });
    await au.getByRole("button", { name: "Pausar todo" }).click();
    await au.getByRole("button", { name: "Parar también eso" }).waitFor();
    await au.getByRole("button", { name: "Reanudar todo" }).click();
    await dormir(200);
    await au.getByRole("button", { name: "Parar también eso" }).click({ force: true });
    await dormir(500);
    entregar();
    await dormir(1500);
    const d = await leer(p);
    caso("parar gana", d.todo === true ? true : d);
    await p.evaluate(() => window.SBN.api("/api/automaticas/apagado", { metodo: "PUT", cuerpo: { modo: "encendido" } }));
    await cerrar(p);
  }

  // Un «Reanudar todo» tocado después de «Parar también eso» no se descarta porque el primero aún viajara
  {
    const { p, au } = await abrir(PC);
    let primero = true;
    await p.route("**/api/automaticas**", async (r) => {
      if (r.request().method() === "PUT" && r.request().postDataJSON().todo === false && primero) { primero = false; await retenida; }
      const res = await r.fetch();
      await r.fulfill({ response: res, json: { ...(await res.json()), trabajando: 1 } });
    });
    let entregar;
    const retenida = new Promise((ok) => { entregar = ok; });
    await au.getByRole("button", { name: "Pausar todo" }).click();
    await au.getByRole("button", { name: "Parar también eso" }).waitFor();
    await au.getByRole("button", { name: "Reanudar todo" }).click();
    await dormir(200);
    await au.getByRole("button", { name: "Parar también eso" }).click({ force: true });
    await dormir(500);
    await au.getByRole("button", { name: "Reanudar todo" }).click({ force: true });
    await dormir(200);
    entregar();
    await dormir(1500);
    const d = await leer(p);
    caso("reanudar despues", d.todo === false ? true : d);
    await p.evaluate(() => window.SBN.api("/api/automaticas/apagado", { metodo: "PUT", cuerpo: { modo: "encendido" } }));
    await cerrar(p);
  }

  // Vaciar un tope mientras se guarda queda «Sin guardar», junto al campo; y en el móvil el botón mide 44 px
  {
    const { p, au, max, guardar } = await abrir(MOVIL);
    await p.route("**/api/automaticas/concurrencia", async (r) => { await dormir(1500); await r.continue(); });
    await escribir(p, max, "4");
    caso("alto del boton", (await guardar.boundingBox()).height >= 44);
    await guardar.tap();
    await max.tap();
    await max.fill("");
    await dormir(100);
    const marca = () => au.locator(".au-campo", { hasText: "Como mucho a la vez" }).locator(".au-mal").innerText();
    const mientras = await marca();
    await hasta(p, (x) => x.max === 4);
    await dormir(500);
    caso("vaciar mientras guarda", mientras === "Sin guardar" && (await marca()) === "Sin guardar" && (await max.inputValue()) === "" ? true : [mientras, await marca(), await max.inputValue()]);
    await cerrar(p);
  }

  // «Por proyecto» no se rehace con el cursor dentro
  {
    const { p } = await abrir(PC);
    const remoto = p.locator('.pp input[aria-label="Remoto de git"]');
    await remoto.click();
    await p.keyboard.type("copia");
    const campo = await remoto.elementHandle();
    await p.evaluate(() => { window.SBPP.bloque({ id: "prueba", pintar: () => null }); window.BandejaExt.repintar(); });
    await dormir(300);
    const sigue = await campo.evaluate((e) => [e.isConnected && document.activeElement === e, e.value]);
    caso("por proyecto", sigue[0] && sigue[1] === "copia" ? true : sigue);
    await cerrar(p);
  }
  await b.close();
  console.log(JSON.stringify(out));
})();
