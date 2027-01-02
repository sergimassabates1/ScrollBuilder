// Crear un proyecto hablando: la pregunta, lo que sale de lo contado, corregir, recargar, fallos y «Crear proyecto».
// Uso: node proyecto_nuevo_navegador.js <playwright> <url> <carpeta de capturas> <ancho> <tema> <idioma>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar, unaVez } = require("./rutas");
const [base, carpeta, ancho, tema, idioma, modo] = process.argv.slice(3);

(async () => {
  const voz = modo === "dictado"; // con un micro de mentira
  const b = await chromium.launch(voz ? { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] } : {});
  const movil = Number(ancho) < 761;
  const alto = { 390: 844, 375: 667 }[ancho] || 800;
  const contexto = await b.newContext({ viewport: { width: Number(ancho), height: alto }, hasTouch: movil, isMobile: movil, colorScheme: tema, permissions: voz ? ["microphone"] : [] });
  const p = await contexto.newPage();
  // Con la batería entera corriendo, un paso bueno puede pasar de 15 s: el margen solo se gasta si algo falla.
  p.setDefaultTimeout(45000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const out = { errores };
  const es = idioma === "es";
  const foto = async (n) => { await p.waitForTimeout(350); await p.screenshot({ path: `${carpeta}/proyecto-nuevo-${ancho}-${tema}-${idioma}-${n}.png` }); };
  // Cabe sin desplazarse y lo que se pulsa está dentro de la ventana.
  const cabe = (sel) => p.evaluate((s) => {
    const c = document.querySelector(".pn-cuerpo"), x = document.querySelector(s).getBoundingClientRect();
    return c.scrollHeight <= c.clientHeight + 1 && x.top >= 0 && x.left >= 0 && x.bottom <= innerHeight && x.right <= innerWidth && document.documentElement.scrollWidth <= innerWidth;
  }, sel);
  // Lo que se pulsa y no llega a 44 px de alto o de ancho (los selectores van sobre su píldora).
  const pequenos = () => p.evaluate(() => [...document.querySelectorAll(".pn button, .pn label.chip, .pn label.pn-muestra")]
    .map((n) => [n.className, n.getBoundingClientRect()]).filter(([, r]) => r.width && (r.width < 43.5 || r.height < 43.5))
    .map(([c, r]) => `${c} ${Math.round(r.width)}x${Math.round(r.height)}`));
  const enviar = async (texto) => { await p.fill(".pn-texto", texto); await p.click(".pn-enviar"); };
  const boton = (sel, t) => p.locator(sel, { hasText: t });

  // Solo en la página: el marco aislado de la web no tiene almacenamiento.
  await p.addInitScript(() => { if (window === top) localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]");
  await p.evaluate(() => document.fonts.ready);

  // Se entra desde el «+» de la barra de proyectos de una conversación nueva.
  await p.locator('[data-view="chat"]:visible').first().click();
  if (!movil) await p.mouse.move(900, 500);
  await p.locator("button:visible", { hasText: es ? /^Nueva( conversación)?$/ : /^New( conversation)?$/ }).first().click();
  if (modo === "recien") { // creado sin marca ni objetivo: la app se repinta sola y la tarjeta no se mueve
    let pedidas = 0;
    const envios = [];
    p.on("request", (r) => {
      if (r.url().includes("/api/proyecto-nuevo/tarjeta/")) pedidas += 1;
      if (r.method() === "POST" && new URL(r.url()).pathname === "/api/sesiones") envios.push(r.postDataJSON());
    });
    await p.locator(".c-empresas .chip", { hasText: "Faro" }).first().click();
    await p.waitForSelector(".pn-tarjeta");
    await foto("3-recien-sin-nada");
    out.texto = await p.locator(".pn-tarjeta").innerText();
    await p.focus(".pn-tarjeta .pn-crear");
    const antes = pedidas;
    out.quieta = await p.evaluate(async () => {
      const suya = document.querySelector(".pn-tarjeta"), en = document.activeElement;
      for (let i = 0; i < 3; i += 1) { window.SBT.render(); await new Promise((r) => setTimeout(r, 100)); }
      return document.querySelector(".pn-tarjeta") === suya && document.activeElement === en;
    });
    out.pedidas = pedidas - antes;
    // Lo que cambia mientras se está en otra vista sale al volver.
    await p.evaluate(() => window.SBT.setView("ajustes"));
    await p.waitForSelector(".pn-tarjeta", { state: "detached" });
    await p.route("**/api/proyecto-nuevo/tarjeta/*", async (r) => {
      const res = await r.fetch(), c = await res.json();
      c.recien.objetivo = "abrir en mayo";
      await r.fulfill({ response: res, json: c });
    });
    await p.evaluate(() => window.SBT.setView("chat"));
    out.vuelta = await p.locator(".pn-tarjeta", { hasText: "abrir en mayo" }).waitFor({ timeout: 5000 }).then(() => true, () => false);
    // Un repintado con el envío en marcha no deja enviar otra vez.
    let soltar;
    const suelto = new Promise((r) => { soltar = r; });
    await p.route("**/api/sesiones", async (r) => { if (r.request().method() === "POST") await suelto; await r.continue(); });
    await p.click(".pn-tarjeta .pn-crear");
    await p.waitForFunction(() => document.querySelector(".pn-tarjeta .pn-crear").disabled);
    await p.evaluate(() => { window.SBT.render(); document.querySelector(".pn-tarjeta .pn-crear").click(); });
    await p.waitForTimeout(300);
    soltar();
    await p.waitForSelector(".pn-tarjeta", { state: "detached" });
    out.envios = envios;
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  await p.click(".c-proy-nuevo");
  await p.waitForSelector(".pn-pregunta");
  await p.waitForSelector(".pn-texto");
  if (voz) {
    const micro = () => p.locator(".pn-caja .voz-btn").evaluate((n) => getComputedStyle(n).backgroundColor);
    const enviarVisible = () => p.locator(".pn-enviar").isVisible();
    const reposo = () => p.waitForSelector('.pn-caja .voz-caja[data-voz="reposo"]');
    const oir = (trozo) => p.waitForFunction((t) => document.querySelector(".pn-texto").value.includes(t), trozo);
    out.acento = await p.evaluate(() => { const i = document.createElement("i"); i.style.color = "var(--accent)"; document.body.append(i); const c = getComputedStyle(i).color; i.remove(); return c; });
    await p.mouse.move(5, 300);
    out.sinTexto = { micro: await micro(), enviar: await enviarVisible() };
    await p.click(".pn-caja .voz-btn");
    await oir("Hola, equipo.");
    // Grabando, lo dicho se lee a lo ancho de la caja.
    out.anchoGrabando = await p.evaluate(() => document.querySelector(".pn-texto").getBoundingClientRect().width / document.querySelector(".pn-caja").getBoundingClientRect().width);
    await p.click(".pn-caja .voz-btn");
    await reposo();
    await p.mouse.move(5, 300);
    await p.waitForTimeout(400);
    out.dictado = await p.inputValue(".pn-texto");
    out.conTexto = { micro: await micro(), enviar: await enviarVisible() };
    await p.click(".pn-enviar");
    await p.waitForSelector(".pn-nombre");
    await p.mouse.move(5, 300);
    await p.waitForTimeout(400);
    out.paso2Micro = await micro();
    await p.click(".pn-caja .voz-btn");
    await oir("ola equipo");
    await p.click(".pn-caja .voz-btn");
    await reposo();
    out.paso2Dictado = await p.inputValue(".pn-texto");
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "largo") { // un dictado largo ya parado: se repasa en la caja, en el paso 1 y en el 2
    const LARGO = "Quiero montar Taller Norte, una empresa de bicis hechas a mano en el barrio. Empiezo de cero y va unido a Tienda. Lo primero es vender veinte bicis al mes.";
    // Líneas que la caja enseña a medias: arriba o abajo, al principio y al final del texto.
    const medir = () => p.evaluate(() => {
      const t = document.querySelector(".pn-texto"), c = document.querySelector(".pn-cuerpo"), s = getComputedStyle(t);
      const linea = parseFloat(s.lineHeight), relleno = parseFloat(s.paddingTop) + parseFloat(s.paddingBottom);
      const entera = (x) => Math.abs(x / linea - Math.round(x / linea)) * linea <= 1;
      t.scrollTop = t.scrollHeight;
      const abajo = t.scrollTop;
      return { lineasEnteras: relleno === 0 && entera(t.clientHeight) && entera(abajo), lineas: Math.round(t.clientHeight / linea),
        entero: t.scrollHeight <= t.clientHeight + 1, sobra: c.scrollHeight - c.clientHeight };
    });
    await p.fill(".pn-texto", LARGO);
    await p.waitForTimeout(200);
    out.paso1 = await medir();
    await foto("2j-largo-1");
    await p.click(".pn-enviar");
    await p.waitForSelector(".pn-opciones");
    await p.fill(".pn-texto", LARGO);
    await p.waitForTimeout(200);
    out.paso2 = await medir();
    out.cabe = await cabe('[data-f="crear"]');
    await foto("2k-largo-2");
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "atascos") { // nada claro que sacar, y después sin sesión en Claude
    await enviar("veces");
    await p.waitForSelector(".pn-fallo");
    out.sinDatos = { reintentar: await p.locator('[data-f="reintentar"]').count() };
    await enviar("un taller de bicis");
    await p.waitForSelector(".pn-fallo code");
    out.sinSesion = { texto: await p.locator(".pn-fallo").innerText(), orden: await p.locator(".pn-fallo code").innerText(), reintentar: await p.locator('[data-f="reintentar"]').count() };
    out.cabe = await cabe('[data-f="reintentar"]');
    await foto("2i-sin-sesion");
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "sesion") { // dos objetivos y, al contar más, sin sesión en Claude
    await enviar(es ? "Quiero montar Taller Norte, bicis hechas a mano en el barrio" : "I want to start North Workshop, handmade bikes for the neighbourhood");
    await p.waitForSelector(".pn-nombre");
    await enviar(es ? "y que la gente del barrio pueda reservar la revisión por la web sin tener que llamar por teléfono" : "and people in the neighbourhood should be able to book a check-up on the web without having to phone");
    await p.waitForSelector(".pn-fallo code");
    const sobra = () => p.locator(".pn-cuerpo").evaluate((n) => n.scrollHeight - n.clientHeight);
    out.objetivos = await p.locator(".pn-p-objetivo").count();
    out.sobra = await sobra();
    out.cabe = await cabe('[data-f="reintentar"]');
    await foto("2l-sin-sesion-objetivos");
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "tope") { // más objetivos de los que caben: se dice
    await enviar("Faro, un boletín con muchas metas");
    await p.waitForSelector(".pn-no-caben");
    out.dicho = await p.locator(".pn-no-caben").innerText();
    await p.locator(".pn-no-caben").scrollIntoViewIfNeeded();
    // Con un nombre corto, dónde se guarda cabe en una línea.
    out.destinoLinea = await p.locator(".pn-carpeta").evaluate((n) => new Set([...n.children].map((c) => Math.round(c.getBoundingClientRect().top))).size === 1 && n.getBoundingClientRect().height <= 46);
    await foto("2h-no-caben");
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "vuelo") { // renombrar y pulsar «Crear» antes de que el cambio llegue
    await enviar("Faro, un boletín");
    await p.waitForSelector(".pn-nombre");
    await p.route("**/api/proyecto-nuevo/cambiar", async (r) => { await new Promise((ok) => setTimeout(ok, 900)); await r.continue(); });
    await p.click(".pn-nombre");
    await p.fill("input.pn-editar", "Marea");
    await p.click('[data-f="sin-logo"]');
    await p.waitForSelector(".pn", { state: "detached" });
    await p.locator('.c-empresas .chip[aria-pressed="true"]', { hasText: /Marea|Faro/ }).waitFor();
    out.elegido = await p.locator('.c-empresas .chip[aria-pressed="true"]').innerText();
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "perdida" || modo === "perdida-recarga") { // «Crear» se hace, pero la respuesta no llega
    await enviar("Faro, un boletín");
    await p.waitForSelector(".pn-nombre");
    await unaVez(p, "**/api/proyecto-nuevo/crear", async (r) => { await r.fetch(); await r.abort(); });
    // Tampoco llegan las consultas: si no, la app se recupera sola antes de verse el aviso.
    await p.route("**/api/proyecto-nuevo", (r) => r.abort());
    await p.click('[data-f="sin-logo"]');
    await p.waitForSelector(".pn-error");
    await quitar(p, "**/api/proyecto-nuevo");
    out.dicho = await p.locator(".pn-error").innerText();
    if (modo === "perdida") await p.click('[data-f="sin-logo"]'); else await p.reload();
    await p.waitForSelector(".pn", { state: "detached" });
    await p.locator('.c-empresas .chip[aria-pressed="true"]', { hasText: "Faro" }).waitFor().catch(() => null);
    out.elegido = await p.locator('.c-empresas .chip[aria-pressed="true"]').innerText();
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "pendiente") { // escrito sin enviar, y Claude que no contesta
    await enviar("Faro, un boletín");
    await p.waitForSelector(".pn-nombre");
    await p.fill(".pn-texto", "y mil suscriptores");
    await p.click('[data-f="sin-logo"]'); // primero se envía
    await p.waitForSelector(".pn-fallo");
    out.antes = { creado: !(await p.locator(".pn").count()), dicho: await p.locator(".pn-dicho").innerText(), caja: await p.inputValue(".pn-texto") };
    out.cabe = await cabe('[data-f="reintentar"]');
    out.crear = await p.locator('[data-f="crear"]').count();
    await foto("2g-sin-leer");
    await p.click('[data-f="sin"]');
    await p.waitForSelector(".pn", { state: "detached" });
    await p.locator('.c-empresas .chip[aria-pressed="true"]', { hasText: "Faro" }).waitFor().catch(() => null);
    out.elegido = await p.locator('.c-empresas .chip[aria-pressed="true"]').innerText();
    await p.click(".c-proy-nuevo");
    await p.waitForSelector(".pn-texto");
    out.siguiente = await p.inputValue(".pn-texto");
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  if (modo === "medias") { // se crea el proyecto y falla algo de lo de después
    await enviar("Taller Norte, bicis");
    await p.waitForSelector(".pn-nombre");
    await p.click('[data-f="sin-logo"]');
    await p.waitForSelector(".pn-sin-guardar");
    out.dicho = await p.locator(".pn-dentro").innerText();
    out.cabe = await cabe(".pn-crear");
    await foto("2f-a-medias");
    await p.click('[data-f="completar"]'); // sigue roto: se dice y no se pierde
    await p.waitForSelector(".pn-nota");
    out.sigue = await p.locator(".pn-dentro").innerText();
    await p.reload(); // y sigue ahí al recargar
    await p.waitForSelector(".pn-sin-guardar");
    await p.click('[data-f="completar"]');
    await p.waitForSelector(".pn", { state: "detached" });
    await p.locator('.c-empresas .chip[aria-pressed="true"]', { hasText: "Taller Norte" }).waitFor().catch(() => null);
    out.elegido = await p.locator('.c-empresas .chip[aria-pressed="true"]').innerText();
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }
  out.paso1 = await p.locator(".pn-dentro").innerText();
  out.botones1 = await p.locator(".pn-cuerpo button").count();
  out.cabe1 = await cabe(".pn-caja");
  await foto("1-pregunta");

  // Sin conexión, lo escrito sigue ahí.
  await contexto.setOffline(true);
  await enviar("Taller Norte");
  await p.waitForSelector(".pn-error");
  out.sinRed = [await p.locator(".pn-error").innerText(), await p.inputValue(".pn-texto")];
  await contexto.setOffline(false);

  await enviar(es ? "Quiero montar Taller Norte, bicis hechas a mano en el barrio" : "I want to start North Workshop, handmade bikes for the neighbourhood");
  await p.waitForSelector(".pn-estado");
  out.esperando = await p.locator(".pn-estado").innerText();
  await foto("1b-esperando");
  await p.waitForSelector(".pn-nombre");
  await p.waitForSelector(".pn-siguiente");
  out.nombre = await p.locator(".pn-nombre").innerText();
  out.muestras = await p.locator(".pn-muestra").count();
  out.pildoras = await p.locator(".pn-dentro>.pn-pildoras").first().innerText();
  out.pregunta1 = await p.locator(".pn-siguiente").innerText();
  out.movimiento = await p.locator(".pn-muestra").first().evaluate((n) => getComputedStyle(n).animationName);
  out.cabe2 = await cabe(".pn-crear");
  out.sinLogo = await cabe(".pn-sin-logo");
  out.destino = await p.locator(".pn-carpeta").textContent();
  out.destinoLinea = await p.locator(".pn-carpeta").evaluate((n) => [...n.children].every((c) => c.getClientRects().length === 1) && n.getBoundingClientRect().height <= 46);
  await foto("2-marca");

  // Con «menos movimiento», nada se anima.
  await p.emulateMedia({ reducedMotion: "reduce" });
  out.quieto = await p.locator(".pn-muestra").first().evaluate((n) => getComputedStyle(n).animationName);

  await enviar(es ? "vender veinte bicis al mes y tener web" : "sell twenty bikes a month and have a website");
  await p.waitForSelector(".pn-mas");
  await boton(".pn-siguiente", es ? "empresa" : "business").waitFor();
  out.pregunta2 = await p.locator(".pn-siguiente").innerText();
  out.cabe2b = await cabe(".pn-crear");
  out.pequenos = await pequenos();
  out.lineas = await p.locator(".pn-p-objetivo .pn-t").first().evaluate((n) => [Math.round(n.clientHeight / parseFloat(getComputedStyle(n).lineHeight)), n.scrollHeight > n.clientHeight + 1]);
  await foto("2b-objetivos");
  // Con tres largos: dos a la vista, «1 más» abre el resto y el botón principal no se va.
  out.vistos = [await p.locator(".pn-p-objetivo").count(), await p.locator(".pn-mas").innerText()];
  await p.click(".pn-mas");
  await p.waitForFunction(() => document.querySelectorAll(".pn-p-objetivo").length === 3);
  out.botonConTodos = await p.locator(".pn-crear").evaluate((n) => n.getBoundingClientRect().bottom <= innerHeight);
  // Las opciones de la pregunta quedan a la vista, enteras.
  out.opciones = await p.evaluate(() => {
    const c = document.querySelector(".pn-cuerpo").getBoundingClientRect();
    const o = [...document.querySelectorAll(".pn-opciones button")].map((n) => n.getBoundingClientRect());
    return [o.length, o.every((r) => r.top >= c.top - 1 && r.bottom <= c.bottom + 1)];
  });
  await foto("2b-todos");
  await p.locator(".pn-quitable:has(.pn-p-objetivo) .pn-quitar").nth(2).click(); // los que la persona deja
  await p.waitForFunction(() => document.querySelectorAll(".pn-p-objetivo").length === 2);
  await p.locator(".pn-quitable:has(.pn-p-objetivo) .pn-quitar").nth(1).click();
  await p.waitForFunction(() => document.querySelectorAll(".pn-quitable").length === 1);
  await boton(".pn-opciones button", es ? "Empresa" : "Company").click();
  await p.waitForSelector(".pn-siguiente", { state: "detached" }).catch(() => null);
  out.tipo = await p.locator('[data-f="tipo"]').innerText();

  // Unir a otro proyecto, a mano.
  await p.selectOption(".pn-unir select", { label: "Tienda" });
  await p.waitForSelector(".pn-unir", { state: "detached" });
  out.unido = await p.locator(".pn-dentro").innerText();
  out.centrado = await p.locator(".pn-quitable:has(span.pn-p-texto)").evaluate((n) => {
    const r = document.createRange(); r.selectNodeContents(n.querySelector("span.pn-p-texto"));
    const t = r.getBoundingClientRect(), x = n.getBoundingClientRect();
    return Math.abs((t.top + t.bottom) / 2 - (x.top + x.bottom) / 2);
  });
  out.cabeUnido = await cabe(".pn-crear");
  await foto("2b-unido");

  // Con el teclado: el nombre se cambia sin ratón y Escape deja de editar sin cerrar.
  await p.focus('[data-f="nombre-0"]');
  await p.keyboard.press("Enter");
  await p.waitForSelector("input.pn-editar:focus");
  await p.keyboard.press("Escape");
  out.sigueAbierta = await p.locator(".pn").count();
  await p.focus('[data-f="nombre-0"]');
  await p.keyboard.press("Enter");
  await p.waitForSelector("input.pn-editar:focus");
  await p.keyboard.type(es ? "Taller Sur" : "South Workshop");
  await p.keyboard.press("Enter");
  await p.waitForSelector("input.pn-editar", { state: "detached" });
  await p.waitForFunction(() => /Sur|South/.test(document.querySelector(".pn-nombre").textContent));
  await p.focus('[data-f="origen"]');
  await p.keyboard.press("Tab");
  out.foco = await p.evaluate(() => !!document.activeElement.closest(".pn"));

  // Recargar no pierde nada y vuelve a la misma pantalla.
  await p.reload();
  await p.waitForSelector(".pn-nombre");
  out.recargado = [await p.locator(".pn-nombre").innerText(), await p.locator('[data-f="tipo"]').innerText(), await p.locator(".pn-quitable").count()];

  // Un fallo de Claude se dice y se reintenta.
  await enviar(es ? "y que se pueda reservar" : "and people can book");
  await p.waitForSelector(".pn-fallo");
  out.fallo = await p.locator(".pn-fallo p:not(.pn-dicho)").innerText();
  out.cabeFallo = await cabe(".pn-crear");
  await foto("2c-fallo");
  await p.click('[data-f="reintentar"]');
  await p.waitForSelector(".pn-fallo", { state: "detached" });
  await p.waitForSelector(".pn-estado", { state: "detached" });

  // Ya empezado: hay que elegir su carpeta antes de crear.
  await p.click('[data-f="origen"]');
  await p.waitForSelector(".pn-elegir");
  out.sinCarpeta = await p.locator(".pn-crear").isDisabled();
  out.cabeElegir = await cabe(".pn-crear");
  await p.click(".pn-elegir");
  await p.waitForSelector(".pn-carpetas");
  // La ruta, plegada tras su botón: a la vista no hay nada técnico.
  out.plegada = !(await p.locator(".pn-escrita").isVisible());
  await foto("2d-carpetas");
  await p.click('[data-f="escribir"]');
  out.cabeHoja = await p.locator(".pn-escrita button").evaluate((n) => n.getBoundingClientRect().bottom <= innerHeight);
  await foto("2d-escribir");
  await p.click(`.pn-carpetas button[aria-label="${es ? "Ver dentro de" : "Look inside"} proyectos"]`);
  await boton(".pn-carpetas .bv-proyecto", "mi-tienda").click();
  await p.waitForSelector(".pn-hoja", { state: "detached" });
  out.carpeta = await p.locator(".pn-carpeta").innerText();
  out.cabe2e = await cabe(".pn-crear");
  out.pequenos.push(...(await pequenos()));
  await foto("2e-empezado");
  const nombreFinal = await p.locator(".pn-nombre").innerText();

  out.boton2 = await p.locator(".pn-crear").innerText();
  await p.click(".pn-crear");
  await p.waitForSelector('.pn[data-paso="4"] .pn-firma img');
  out.boton4 = await p.locator(".pn-crear").innerText();
  out.cabe4 = await cabe(".pn-crear");
  await foto("2i-lista");
  await p.click(".pn-crear");
  await p.waitForSelector(".pn", { state: "detached" });
  await p.waitForFunction((n) => [...document.querySelectorAll('.c-empresas .chip[aria-pressed="true"]')].some((c) => c.textContent === n), nombreFinal).catch(() => null);
  out.elegido = await p.locator('.c-empresas .chip[aria-pressed="true"]').innerText();
  out.inerte = await p.evaluate(() => document.getElementById("root").inert);
  // La conversación empieza con la tarjeta del proyecto, y «repo» no sale en ningún sitio.
  await p.waitForSelector(".pn-tarjeta .pn-web iframe");
  await p.waitForFunction(() => { const i = document.querySelector(".pn-tarjeta .pn-logo"); return i && i.complete && i.naturalWidth > 0; });
  out.tarjeta = await p.locator(".pn-tarjeta").innerText();
  out.repo = /\brepo\b/i.test(await p.locator(".c-turnos").innerText());
  out.cabeTarjeta = await p.locator(".c-turnos").evaluate((n) => n.scrollHeight - n.clientHeight);
  await foto("3-conversacion");
  await p.click(".pn-tarjeta .pn-enlace");
  out.contar = await p.evaluate(() => document.activeElement.matches(".c-form textarea"));
  // En otro proyecto no sale; de vuelta, sí. Y sobrevive a recargar.
  const otra = p.locator(".c-empresas .chip", { hasText: "Tienda" }).first();
  if (await otra.isVisible()) {
    await otra.click();
    // Se lee en la misma mirada que lo ve: un repintado de la app lo vacía mientras vuelve a pedir la tarjeta.
    out.otra = await (await p.waitForFunction(() => { const v = document.querySelector(".c-turnos>.empty"); return v && !v.querySelector(".pn-tarjeta") && v.innerText; })).jsonValue();
    await p.locator(".c-empresas .chip", { hasText: nombreFinal }).first().click();
    await p.waitForSelector(".pn-tarjeta");
  }

  // Otro, y descartarlo pide confirmación.
  await p.click(".c-proy-nuevo");
  await p.waitForSelector(".pn-pregunta");
  out.limpio = await p.locator(".pn-descartar").isHidden();
  await p.keyboard.press("Escape");
  await p.waitForSelector(".pn", { state: "detached" });
  // Al recargar sigue ahí, y no se la lleva el catálogo de modelos que llega después, con un nivel guardado.
  let soltar;
  const suelto = new Promise((r) => { soltar = r; });
  await p.route("**/api/modelos/catalogo", async (r) => { await suelto; await r.continue(); });
  await p.evaluate(() => localStorage.setItem("sb.nivel5", "medio"));
  await p.reload();
  await p.waitForSelector("html[data-sb-listo]");
  await p.locator('[data-view="chat"]:visible').first().click();
  if (!(await p.locator(".c-empresas").isVisible())) await p.locator("button:visible", { hasText: es ? /^Nueva( conversación)?$/ : /^New( conversation)?$/ }).first().click();
  await p.locator(".c-empresas .chip", { hasText: nombreFinal }).first().click();
  await p.waitForSelector(".pn-tarjeta");
  const catalogo = p.waitForResponse((r) => r.url().endsWith("/api/modelos/catalogo"));
  soltar();
  await (await catalogo).finished();
  await p.waitForTimeout(300);
  out.sigue = [await p.locator(".pn-tarjeta").count()];
  // Ni elegir otro modelo.
  await p.click(".c-opciones > summary");
  await p.click(".c-concreto > summary");
  await p.locator('.c-modelos [data-modelo="fable"]').click();
  await p.click(".c-opc-x");
  out.sigue.push(await p.locator(".pn-tarjeta").count());
  // «Empezar por aquí» envía el primer mensaje a este proyecto; con la conversación en marcha, la tarjeta ya no sale.
  const envio = p.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/sesiones");
  await p.click(".pn-tarjeta .pn-crear");
  out.envio = (await envio).postDataJSON();
  await p.waitForSelector(".pn-tarjeta", { state: "detached" });
  out.hilo = await p.locator(".c-turnos").innerText();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
