// Las tareas automáticas, en «En directo» («Más ajustes» y las filas de «El hilo»): un botón de pausa no espera a lo que
// se guarda, el freno no espera su turno y un fallo se ve.
// Uso: node ajustes_guardar_navegador.js <playwright> <url>.
const { chromium } = require(process.argv[2]);
const { quitar, abrirFilas } = require("./rutas");
const base = process.argv[3];
const dormir = (ms) => new Promise((ok) => setTimeout(ok, ms));

// Una petición interceptada puede seguir viva al cerrar: su error no es de la prueba
const cerrar = async (p) => { await p.unrouteAll({ behavior: "ignoreErrors" }); await p.context().close(); };

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], casos: {} };
  const MOVIL = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
  const PC = { viewport: { width: 1280, height: 900 } };
  const entrar = async (p, vista) => {
    p.on("pageerror", (e) => out.errores.push(e.message));
    p.on("dialog", (d) => d.accept()); // «Apagado total» pregunta antes
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector('[data-view="chat"]', { state: "attached", timeout: 10000 });
    await p.evaluate((v) => window.BandejaExt.irA(v), vista);
  };
  // «En directo» con «Más ajustes» abierto y las tres filas a la vista
  const abrirPanel = async (p) => {
    await abrirFilas(p);
    const boton = p.locator(".aut-abrir");
    if ((await boton.getAttribute("aria-expanded")) !== "true") await boton.click();
  };
  const abrir = async (opciones, reloj) => {
    const p = await (await b.newContext({ serviceWorkers: "block", ...opciones })).newPage();
    if (reloj) await p.clock.install();
    await entrar(p, "directo");
    await abrirPanel(p);
    const au = p.locator(".aut");
    await au.locator(".au-pct").first().waitFor();
    // Cuántas a la vez y el límite de la semana solo se cambian en las barras de «Tu equipo»
    out.repetidos = await au.locator('[aria-label="A la vez"], [aria-label="Parar al llegar a"], [aria-label="Como mucho a la vez"]').count();
    return { p, au };
  };
  const leer = (p) => p.evaluate(async () => {
    const d = await window.SBN.api("/api/automaticas");
    return { modo: d.apagado, scopes: [...d.pausa.scopes].sort() };
  });
  // Lo guardado, cuando ya cumple `vale` (o lo que haya al cabo de unos segundos)
  const hasta = async (p, vale) => {
    let d;
    for (let i = 0; i < 60; i += 1) { d = await leer(p); if (vale(d)) return true; await dormir(100); }
    return d;
  };
  const caso = (nombre, valor) => { out.casos[nombre] = valor; };
  // El Automode va plegado con la tarea encendida: se despliega si hace falta
  const modo = (p, id) => p.locator(`.dx-ap-b[data-modo="${id}"]`);
  const desplegarModo = async (p) => { if (!(await modo(p, "suave").isVisible())) await p.locator(".hilo-modo").click(); };
  const volverAEncendido = async (p, tocar) => { await desplegarModo(p); await tocar(modo(p, "encendido")); await hasta(p, (x) => x.modo === "encendido"); };
  // Cada pausa se pide desde la fila de su proyecto (abierta con un toque)
  const pausar = async (p, id, tocar) => { await tocar(p.locator(`[data-ver="${id}"]`)); await tocar(p.locator(`[data-mando="${id}"] [data-pausar="${id}"]`)); };

  // Red lenta: pausar un proyecto y luego otro pausa los dos
  {
    const { p } = await abrir(PC);
    await p.route("**/api/automaticas/pausa", async (r) => { await dormir(800); await r.continue(); });
    await pausar(p, "web", (l) => l.click());
    await dormir(200);
    await pausar(p, "blog", (l) => l.click({ force: true })); // se ve apagado, pero se puede tocar
    caso("dos pausas", await hasta(p, (x) => x.scopes.join() === "blog,web"));
    await quitar(p, "**/api/automaticas/pausa");
    await cerrar(p);
  }

  // Una pulsación sin final no frena los repintados: ni al cambiar de ventana ni pasados unos segundos
  {
    const { p } = await abrir(PC, true);
    const frenado = () => p.evaluate(() => window.SBN.escribiendo());
    await dormir(500); // lo que quede por repintar al abrir
    // Una pulsación dentro de «Más ajustes» (su sección no se repinta mientras no se suelte)
    await p.evaluate(() => document.querySelector(".aut .au-estado").scrollIntoView({ block: "center" }));
    const caja = await p.locator(".aut .au-estado").boundingBox();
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

  // Un fallo se ve junto al pulgar, se dice que no hay conexión y no lo borra el guardado de otra cosa
  {
    const { p, au } = await abrir(MOVIL);
    // Sin las pausas de los casos de antes
    await p.evaluate(() => window.SBN.api("/api/automaticas/pausa", { metodo: "PUT", cuerpo: { scopes: [] } }));
    await p.reload();
    await p.waitForSelector('[data-view="chat"]', { state: "attached" });
    await p.evaluate(() => window.BandejaExt.irA("directo"));
    await abrirFilas(p);
    await abrirPanel(p);
    await au.locator(".au-pct").first().waitFor();
    await p.route("**/api/automaticas/pausa", (r) => r.abort());
    await pausar(p, "web", (l) => l.tap());
    const aviso = au.locator(".au-aviso .pm-aviso");
    await aviso.waitFor();
    await quitar(p, "**/api/automaticas/pausa");
    await pausar(p, "blog", (l) => l.tap());
    await hasta(p, (x) => x.scopes.join() === "blog");
    await dormir(400);
    caso("aviso de otro", (await aviso.count()) === 1);
    out.aviso = await aviso.innerText();
    const caja = await au.locator(".au-aviso").boundingBox();
    caso("aviso a la vista", caja.y > 0 && caja.y + caja.height < 844 ? true : caja);
    await cerrar(p);
  }

  // Si el PC no contesta (ni al cambiar el Automode), se dice al cabo de unos segundos y el Automode no se queda mudo
  {
    const { p } = await abrir(PC, true);
    await p.route("**/api/directo/apagado**", () => {});
    await modo(p, "total").click();
    await p.clock.fastForward(21000);
    let dicho = false;
    for (let i = 0; i < 100 && !dicho; i++) { await p.clock.runFor(100); dicho = await p.evaluate(() => document.body.innerText.includes("No se pudo cambiar")); await dormir(20); }
    out.totalTrasEspera = await p.evaluate(() => ({ deshabilitado: document.querySelector('.dx-ap-b[data-modo="total"]').disabled, aviso: document.querySelector("#aviso").innerText }));
    caso("sin contestar", dicho);
    await cerrar(p);
  }

  // El freno no espera: con un «encendido» viajando se pulsa «total», y gana aunque el otro llegue después
  {
    const { p } = await abrir(PC);
    await desplegarModo(p);
    await modo(p, "suave").click();
    await p.locator('.dx-ap-b[data-modo="suave"].on').waitFor();
    let entregar;
    const retenida = new Promise((ok) => { entregar = ok; });
    await p.route("**/api/directo/apagado**", async (r) => { if (r.request().postDataJSON().modo === "encendido") await retenida; await r.continue(); });
    await modo(p, "encendido").click();
    await dormir(200);
    await modo(p, "total").click();
    caso("total no espera", await hasta(p, (x) => x.modo === "total"));
    entregar();
    await dormir(1500);
    caso("total gana", await hasta(p, (x) => x.modo === "total"));
    await quitar(p, "**/api/directo/apagado**");
    await cerrar(p);
  }

  // Si tras el freno se vuelve a encender, un «encendido» viejo que llega tarde no vuelve a frenar
  {
    const { p } = await abrir(PC);
    await desplegarModo(p);
    await modo(p, "suave").click();
    await p.locator('.dx-ap-b[data-modo="suave"].on').waitFor();
    let entregar, primero = true;
    const retenida = new Promise((ok) => { entregar = ok; });
    await p.route("**/api/directo/apagado**", async (r) => { if (primero && r.request().postDataJSON().modo === "encendido") { primero = false; await retenida; } await r.continue(); });
    await modo(p, "encendido").click();
    await dormir(200);
    await modo(p, "total").click();
    await p.locator('.dx-ap-b[data-modo="total"].on').waitFor();
    await modo(p, "encendido").click();
    await p.locator('.dx-ap-b[data-modo="encendido"].on').waitFor();
    entregar();
    await dormir(1500);
    caso("encender despues gana", await hasta(p, (x) => x.modo === "encendido"));
    await quitar(p, "**/api/directo/apagado**");
    await cerrar(p);
  }

  // Freno y después «suave», con un «encendido» viejo aún de camino: al llegar no quita el freno suave
  {
    const { p } = await abrir(PC);
    await desplegarModo(p);
    await modo(p, "suave").click();
    await p.locator('.dx-ap-b[data-modo="suave"].on').waitFor();
    let entregar, primero = true;
    const retenida = new Promise((ok) => { entregar = ok; });
    await p.route("**/api/directo/apagado**", async (r) => { if (primero && r.request().postDataJSON().modo === "encendido") { primero = false; await retenida; } await r.continue(); });
    await modo(p, "encendido").click();
    await dormir(200);
    await modo(p, "total").click();
    await p.locator('.dx-ap-b[data-modo="total"].on').waitFor();
    await modo(p, "suave").click();
    await p.locator('.dx-ap-b[data-modo="suave"].on').waitFor();
    entregar();
    await dormir(1500);
    caso("suave despues gana", await hasta(p, (x) => x.modo === "suave"));
    await quitar(p, "**/api/directo/apagado**");
    await cerrar(p);
  }

  // Una lectura que llega después de un guardado no lo pisa; con el desplegable abierto, un cambio del tablero no lo quita
  {
    const { p } = await abrir(PC);
    await p.route("**/api/automaticas", async (r) => {
      if (r.request().method() !== "GET") return r.continue();
      const res = await r.fetch();
      await dormir(900);
      await r.fulfill({ response: res }).catch(() => {});
    });
    const estado = (id) => p.locator(`[data-sw="${id}"]`).getAttribute("aria-checked");
    const antes = { web: await estado("web"), blog: await estado("blog") };
    const tocar = async (id) => {
      await p.locator(`[data-sw="${id}"]`).click();
      await p.waitForFunction(([i, v]) => document.querySelector(`[data-sw="${i}"]`).getAttribute("aria-checked") !== v, [id, antes[id]]);
    };
    await tocar("web");
    await dormir(150);
    await tocar("blog");
    let pisado = false;
    for (let i = 0; i < 30; i += 1) { await dormir(60); pisado = pisado || (await estado("blog")) === antes.blog; }
    caso("lectura vieja", !pisado);
    await quitar(p, "**/api/automaticas");
    const encendido = await p.locator('[data-sw][aria-checked="true"]').first().getAttribute("data-sw");
    await p.locator(`[data-ver="${encendido}"]`).click();
    const sel = p.locator(`.au-sel[data-orden="${encendido}"]`);
    await sel.focus();
    const nodo = await sel.elementHandle();
    await p.evaluate(() => { window.SBN_HILO.pintar(); window.SBN_AUTO.refrescar(); });
    await dormir(1500);
    caso("desplegable aguanta", await nodo.evaluate((e) => e.isConnected && document.activeElement === e));
    // Como estaban, para los casos de después
    await nodo.evaluate((e) => e.blur());
    for (const id of ["web", "blog"]) {
      if ((await estado(id)) === antes[id]) continue;
      await p.locator(`[data-sw="${id}"]`).click();
      await p.waitForFunction(([i, v]) => document.querySelector(`[data-sw="${i}"]`).getAttribute("aria-checked") === v, [id, antes[id]]);
      await dormir(300);
    }
    await cerrar(p);
  }

  // «Por proyecto» (Ajustes) no se rehace con el cursor dentro
  {
    const p = await (await b.newContext({ serviceWorkers: "block", ...PC })).newPage();
    await entrar(p, "ajustes");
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
