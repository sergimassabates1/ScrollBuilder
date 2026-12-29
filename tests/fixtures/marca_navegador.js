// «Crear logo y marca»: la espera, recargar a mitad, fallar y reintentar, «Otra marca», seguir sin esperar y crear
// mientras dibuja con la respuesta perdida.
// Uso: node marca_navegador.js <playwright> <url> <carpeta de capturas> <ancho> <tema> <idioma> <modo>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho, tema, idioma, modo] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const alto = { 390: 844, 375: 667 }[ancho] || 800;
  const contexto = await b.newContext({ viewport: { width: Number(ancho), height: alto }, hasTouch: movil, isMobile: movil, colorScheme: tema });
  const p = await contexto.newPage();
  p.setDefaultTimeout(20000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const out = { errores, mal: [] };
  const es = idioma === "es";
  const foto = async (n) => { await p.waitForTimeout(700); await p.screenshot({ path: `${carpeta}/marca-${modo}-${ancho}-${tema}-${idioma}-${n}.png` }); };
  // En cada pantalla: cabe sin desplazarse, el pie se ve, un solo botón principal y nada pulsable por debajo de 44 px.
  const revisar = async (n) => {
    const mal = await p.evaluate(() => {
      const c = document.querySelector(".pn-cuerpo"), fallos = [];
      if (c.scrollHeight > c.clientHeight + 1) fallos.push(`se desplaza ${c.scrollHeight - c.clientHeight}`);
      if (document.documentElement.scrollWidth > innerWidth) fallos.push("ancho");
      for (const x of document.querySelectorAll(".pn button, .pn label.chip, .pn label.pn-muestra")) {
        const r = x.getBoundingClientRect();
        if (!r.width) continue;
        if (r.width < 43.5 || r.height < 43.5) fallos.push(`${x.className} ${Math.round(r.width)}x${Math.round(r.height)}`);
        if (x.closest(".pn-bajo") && r.bottom > innerHeight) fallos.push(`fuera ${x.className}`);
      }
      const principales = [...document.querySelectorAll(".pn .btn.pri")].filter((x) => x.getBoundingClientRect().width);
      if (principales.length > 1) fallos.push("dos principales");
      return fallos;
    });
    out.mal.push(...mal.map((m) => `${n}: ${m}`));
    await foto(n);
  };
  const enPaso = (n) => p.waitForSelector(`.pn[data-paso="${n}"]`);
  const piezas = () => p.locator(".pn-pieza").evaluateAll((l) => l.map((n) => `${n.dataset.pieza}:${n.dataset.estado}`));
  const src = () => p.locator(".pn-firma img").getAttribute("src");

  // Solo en la página: el marco aislado de la web no tiene almacenamiento.
  await p.addInitScript(() => { if (window === top) localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]");
  await p.evaluate(() => document.fonts.ready);
  await p.locator('[data-view="chat"]:visible').first().click();
  if (!movil) await p.mouse.move(900, 500);
  await p.locator("button:visible", { hasText: es ? /^Nueva( conversación)?$/ : /^New( conversation)?$/ }).first().click();
  await p.click(".c-proy-nuevo");
  await p.fill(".pn-texto", "Taller Norte, bicis");
  await p.click(".pn-enviar");
  await enPaso(2);
  out.botones2 = [await p.locator(".pn-crear").innerText(), await p.locator(".pn-sin-logo").innerText()];
  await revisar("2");
  await p.click(".pn-crear");
  await enPaso(3);
  await p.waitForSelector(".pn-tiempo");
  out.titulo3 = await p.locator(".pn-dentro h1").innerText();
  out.tiempo = await p.locator(".pn-tiempo").innerText();

  if (modo === "tarde" || modo === "personal") { // el logo tarda: se sigue sin él y se crea mientras dibuja
    await p.waitForSelector('[data-f="seguir"]');
    out.tardando = await p.locator(".pn-tiempo").innerText();
    await revisar("3-tarda");
    await p.click('[data-f="seguir"]');
    await enPaso(4);
    out.falta = await p.locator(".pn-estado").innerText();
    await revisar("4-sin-logo");
    if (modo === "personal") {
      await p.waitForSelector(".pn-firma img");
      out.muestras = await p.locator(".pn-muestra").count();
      await revisar("4-icono");
    }
    // «Crear» se hace pero la respuesta no llega; al recargar se lleva a lo creado.
    await p.route("**/api/proyecto-nuevo/crear", async (r) => { await r.fetch(); await r.abort(); }, { times: 1 });
    // Tampoco llegan las consultas: si no, la app se recupera sola antes de verse el aviso.
    await p.route("**/api/proyecto-nuevo", (r) => r.abort());
    await p.click(".pn-crear");
    await p.waitForSelector(".pn-error");
    await quitar(p, "**/api/proyecto-nuevo");
    await p.reload();
    await p.waitForSelector(".pn", { state: "detached" });
    await p.locator('.c-empresas .chip[aria-pressed="true"]', { hasText: "Taller Norte" }).waitFor().catch(() => null);
    out.elegido = await p.locator('.c-empresas .chip[aria-pressed="true"]').innerText();
    await p.waitForTimeout(Number(process.env.ESPERA || 6000)); // lo que tarda en llegar
    await b.close();
    console.log(JSON.stringify(out));
    return;
  }

  out.enMarcha = await piezas();
  await revisar("3-creando");
  await p.reload(); // a mitad: sigue donde estaba
  await enPaso(3);
  out.recargado = await piezas();
  await p.waitForSelector('.pn-pieza[data-estado="fallo"]');
  await p.waitForSelector('[data-f="reintentar-marca"]');
  out.fallo = [await piezas(), await p.locator('[data-f="reintentar-marca"]').innerText()];
  await revisar("3-fallo");
  await p.click('[data-f="reintentar-marca"]');
  await enPaso(4);
  await p.waitForSelector(".pn-firma img");
  out.animado = await p.locator(".pn-firma img").evaluate((n) => getComputedStyle(n).animationName);
  const primero = await src();
  await revisar("4-lista");

  // Los propuestos, plegados: se ven los dichos y una línea que los abre.
  out.plegadas = [await p.locator(".pn-propuesto").count(), await p.locator(".pn-ideas").innerText(), await p.locator(".pn-objetivo").count()];
  // La página web, a escala entre los colores y los objetivos; tocarla la enseña en grande.
  await p.waitForSelector(".pn-web iframe[style]");
  out.vista = await p.locator(".pn-web").evaluate((n) => [n.offsetHeight, n.querySelector("iframe").getBoundingClientRect().width / n.querySelector("iframe").offsetWidth]);
  await p.click(".pn-web button");
  await p.frameLocator(".vis-full iframe").locator("h1").waitFor();
  await foto("4-web");
  const botones = await p.locator(".vis-full button:visible").count(), caja = await p.locator(".vis-full iframe").getAttribute("sandbox");
  await p.keyboard.press("Escape");
  await p.waitForSelector(".vis-full", { state: "detached" });
  out.grande = [botones, caja, await p.locator('.pn[data-paso="4"]').count() === 1];
  out.huecos = await p.evaluate(() => {
    const l = [...document.querySelector(".pn-dentro").children].map((n) => n.getBoundingClientRect());
    return l.slice(1).map((r, i) => Math.round(r.top - l[i].bottom));
  });
  await p.click(".pn-ideas");
  await p.locator(".pn-propuesto").nth(1).waitFor();
  await foto("4-ideas");
  // Abiertas se leen enteras, también donde no cabe todo y lo dicho se queda en una línea.
  out.recorte = await p.locator(".pn-propuesto .pn-t").evaluateAll((l) => l.map((n) => getComputedStyle(n).webkitLineClamp));
  out.relleno = await p.locator(".pn-objetivo .pn-t").evaluateAll((l) => l.map((n) => {
    const fila = n.closest(".pn-objetivo").getBoundingClientRect(), b = n.closest("button").getBoundingClientRect(), t = n.getBoundingClientRect();
    return [Math.round(t.top - fila.top), Math.round(fila.bottom - t.bottom)];
  }));
  await p.locator(".pn-propuesto").first().click();
  await p.waitForSelector('.pn-propuesto[aria-pressed="true"]');
  await p.locator(".pn-objetivo:has(.pn-propuesto) .pn-quitar").nth(1).click();
  await p.waitForFunction(() => document.querySelectorAll(".pn-propuesto").length === 1);
  await foto("4-aceptado"); // con las ideas abiertas, en pantallas bajas se desplaza
  await p.reload();
  await enPaso(4);
  out.plegadasDespues = await p.locator(".pn-ideas").innerText();
  await p.click(".pn-ideas");
  out.propuestos = await p.locator('.pn-propuesto[aria-pressed="true"]').count();
  await p.click(".pn-ideas");

  // «Otra marca», con menos movimiento: la de antes sigue, y el logo nuevo no se dibuja.
  await p.emulateMedia({ reducedMotion: "reduce" });
  await p.click('[data-f="otra"]');
  await enPaso(3);
  out.otra = [await p.locator(".pn-dentro h1").innerText(), await p.locator("img.pn-logo").getAttribute("src") === primero];
  await p.waitForSelector('[data-f="seguir"]');
  await p.click('[data-f="seguir"]');
  await enPaso(4);
  out.mientras = [await src() === primero, await p.locator('[data-f="otra"]').isDisabled()];
  await p.waitForFunction((s) => document.querySelector(".pn-firma img").getAttribute("src") !== s, primero);
  out.quieto = await p.locator(".pn-firma img").evaluate((n) => getComputedStyle(n).animationName);
  await revisar("4-otra");
  await p.click(".pn-crear");
  await p.waitForSelector(".pn", { state: "detached" });
  await p.locator('.c-empresas .chip[aria-pressed="true"]', { hasText: "Taller Norte" }).waitFor().catch(() => null);
  out.elegido = await p.locator('.c-empresas .chip[aria-pressed="true"]').innerText();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
