"use strict";
// Uso: node plugins_espacios_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const c = await b.newContext({ viewport: { width: 1280, height: 800 }, reducedMotion: "reduce", colorScheme: "light" });
  c.setDefaultTimeout(15000);
  c.on("page", (p) => p.on("pageerror", (e) => out.errores.push(e.message)));
  const lista = (p) => p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const p = await c.newPage();
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await lista(p);
  const barra = (q) => q.$$eval(".side .nav-i .nav-t", (l) => l.map((x) => x.textContent));
  const acento = () => p.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--accent").trim());
  const ver = (v) => p.evaluate((x) => window.SBT.setView(x), v);
  await p.evaluate(() => { window.SBNAV.fijas.cambiar("p-normal", true); window.SBT.setView("chat"); });
  out.antes = await barra(p);

  // Instalar «Mi Negocio» desde la app: no activa nada.
  await ver("plugins");
  await p.click('.pl-item[data-recomendado="mi-negocio"] button:has-text("Instalar")');
  await p.locator(".pl-pie .btn.pri").click();
  const usar = p.locator('[data-foco="esp-mi-negocio"]').first();
  await usar.waitFor();
  await p.screenshot({ path: `${carpeta}/espacio-instalar.png` });
  out.instalarNoActiva = await p.evaluate(() => window.SBESP.activo === null);
  await usar.click();
  const marco = p.frameLocator(".pl-abierto iframe");
  await marco.locator("#nueva").click();
  const hoy = await marco.locator('[name="fecha"]').inputValue();
  for (const [cliente, servicio, hora, eur] of [["Ana", "Corte", "10:00", "20"], ["Luis", "Barba", "11:30", "12"], ["Marta", "Color", "23:55", "55"]]) {
    if (cliente !== "Ana") await marco.locator("#nueva").click();
    await marco.locator('[name="cliente"]').fill(cliente);
    await marco.locator('[name="servicio"]').fill(servicio);
    await marco.locator('[name="fecha"]').fill(hoy);
    await marco.locator('[name="hora"]').fill(hora);
    await marco.locator('[name="importe"]').fill(eur);
    await marco.locator("#guardar").click();
  }
  await marco.locator("#lista .cobrada").or(marco.locator("#lista li").nth(2)).first().waitFor();
  await marco.locator("#lista .cobrar").first().click();
  await marco.locator("#lista .cobrada").waitFor();
  out.dentro = await barra(p);
  out.acento = await acento();
  await p.waitForTimeout(5500); // el aviso breve se va
  await p.screenshot({ path: `${carpeta}/espacio-1280.png` });

  await p.reload();
  await lista(p);
  out.recarga = await barra(p);
  await ver("p-mi-negocio");
  out.cita = await p.frameLocator(".pl-abierto iframe").locator("#lista b").first().textContent();
  await p.setViewportSize({ width: 390, height: 844 });
  await p.evaluate(() => window.SBT.render());
  out.movil = await p.$$eval(".bbar .bb-t", (l) => l.map((x) => x.textContent));
  out.franja = await p.$$eval(".pl-barra > span:first-child, .pl-barra > button", (l) => l.map((x) => x.textContent));
  await p.waitForTimeout(400);
  await p.screenshot({ path: `${carpeta}/espacio-390.png` });
  // El formulario, el más alto de sus estados, cabe en un móvil pequeño.
  await p.setViewportSize({ width: 375, height: 667 });
  const enMovil = p.frameLocator(".pl-abierto iframe");
  await enMovil.locator("#nueva").click();
  out.cabeFormulario = await enMovil.locator("main").evaluate(() => document.documentElement.scrollHeight <= window.innerHeight);
  await p.screenshot({ path: `${carpeta}/espacio-375-formulario.png` });
  await enMovil.locator("#cerrar").click();
  await p.setViewportSize({ width: 390, height: 844 });
  await p.emulateMedia({ colorScheme: "dark" });
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${carpeta}/espacio-390-oscuro.png` });
  await p.emulateMedia({ colorScheme: "light" });
  await p.setViewportSize({ width: 1280, height: 800 });

  // La agenda abierta en dos sitios a la vez: ninguno pisa al otro.
  await ver("p-mi-negocio");
  const otra = await c.newPage();
  await otra.goto(base);
  await lista(otra);
  await otra.evaluate(() => window.SBT.setView("p-mi-negocio"));
  for (const [q, nombre] of [[otra, "Eva"], [p, "Noa"]]) {
    const f = q.frameLocator(".pl-abierto iframe");
    await f.locator("#lista li").first().waitFor();
    await f.locator("#nueva").click();
    await f.locator('[name="cliente"]').fill(nombre);
    await f.locator('[name="hora"]').fill("09:00");
    await f.locator("#guardar").click();
    await f.locator(`#lista b:text-is("${nombre}")`).waitFor();
  }
  out.dosPantallas = (await p.frameLocator(".pl-abierto iframe").locator("#lista b").allTextContents()).sort();

  // `/#normal` en una pestaña que ya estaba abierta.
  await Promise.all([otra.waitForEvent("load"), otra.goto(`${base}#normal`)]);
  await lista(otra);
  out.normalMismaPestana = await otra.evaluate(() => window.SBESP.activo === null && window.SBESP.elegido() === null);
  await otra.evaluate(() => window.localStorage.setItem("sb-espacio", "mi-negocio"));
  await otra.close();

  // Un plugin de los de siempre se abre igual con el espacio puesto.
  await ver("p-normal");
  out.normalDentro = await p.frameLocator(".pl-abierto iframe").locator("p").textContent();

  // Un chat abierto aquí lo recuerda; se lee qué instrucciones lleva y se quitan.
  const hablar = async (texto, propuesto) => {
    const caja = p.locator(".c-hilo textarea, .composer textarea, textarea").last();
    if (propuesto) await p.evaluate((t) => window.BandejaExt.borrador(t), texto);
    else { await ver("chat"); await p.locator('button:text-is("Nueva")').first().click(); await caja.fill(texto); }
    await caja.waitFor();
    const r = p.waitForResponse((x) => x.url().endsWith("/api/sesiones") && x.request().method() === "POST");
    await p.locator('button[aria-label^="Enviar"], button:has-text("Enviar")').last().click();
    return (await (await r).json()).session;
  };
  out.guiaDentro = await p.locator(".pu").count();
  const uno = await hablar("Hola desde el espacio");
  const etiqueta = p.locator(".pl-esp");
  await etiqueta.locator("summary").click();
  out.etiqueta = await etiqueta.locator("pre").textContent();
  await p.screenshot({ path: `${carpeta}/espacio-chat.png` });
  await etiqueta.locator("button").click();
  await etiqueta.waitFor({ state: "detached" });
  out.trasQuitarla = await p.evaluate(async (id) => (await (await fetch("/api/sesiones")).json()).find((s) => s.id === id).data.espacio ?? null, uno.id);

  // Un encargo propuesto («Crear uno», una investigación) sí va a un proyecto: sin él, Claude no puede hacerlo.
  const encargo = await hablar("Crea un plugin", true);
  await ver("cartas");
  out.tituloDentro = await p.locator(".cj-vista .cj-t").textContent();
  // Salir deja la app como estaba.
  await p.hover(".side");
  await p.click('.side [data-act="espaciosalir"]');
  await ver("chat");
  out.fuera = await barra(p);
  out.acentoFuera = await acento();
  const dos = await hablar("Hola desde fuera");
  out.sesiones = [uno.data.espacio ?? null, dos.data.espacio ?? null];
  out.proyectos = [!!uno.data.scope, !!encargo.data.scope, !!dos.data.scope]; // dentro, sin proyecto: ahí Claude ve los datos del plugin

  // `/#normal` lo quita al abrir.
  const entrar = (id) => p.evaluate((x) => { window.localStorage.setItem("sb-espacio", x); }, id);
  await entrar("mi-negocio");
  const q = await c.newPage();
  await q.goto(`${base}#normal`);
  await lista(q);
  await q.evaluate(() => window.SBT.setView("chat"));
  out.conHashNormal = await barra(q);
  await q.close();

  // Desinstalar el que está puesto.
  await entrar("mi-negocio");
  await p.reload();
  await lista(p);
  await ver("plugins");
  await p.click('.pl-tab:has-text("Instalados")');
  await p.locator('[data-foco="quitar-mi-negocio"]').click();
  await p.locator('[data-foco="si-mi-negocio"]').click();
  await p.locator('.pl-item[data-id="mi-negocio"]').waitFor({ state: "detached" });
  await ver("chat");
  out.trasDesinstalar = await barra(p);

  // Uno que cuelga la página: o el botón sigue vivo (el navegador lo aísla) o la siguiente carga arranca normal.
  await ver("plugins");
  await p.locator('[data-foco="esp-bucle"]').click();
  await p.waitForTimeout(3000);
  const vivo = await Promise.race([p.evaluate(() => true), new Promise((ok) => setTimeout(() => ok(false), 3000))]);
  out.seCuelga = !vivo;
  if (vivo) {
    await p.click('.side [data-act="espaciosalir"]');
    out.trasColgarse = await p.evaluate(() => window.SBESP.activo === null);
  } else {
    await new Promise((ok) => setTimeout(ok, 6000));
    const r = await c.newPage();
    await r.goto(base);
    await lista(r);
    out.trasColgarse = await r.evaluate(() => window.SBESP.activo === null && window.SBESP.elegido() === null);
  }
  console.log(JSON.stringify(out));
  process.exit(0); // una página colgada no deja cerrar el navegador
})().catch((e) => { console.error(e); process.exit(1); });
