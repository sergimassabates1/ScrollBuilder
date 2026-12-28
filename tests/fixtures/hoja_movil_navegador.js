// La hoja móvil de la pregunta con contexto, en un navegador real. Uso: node
// hoja_movil_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];
const CASOS = ["sin", "img", "html"].flatMap((a) => [2, 3, 4].map((n) => `o${n}-${a}`));

(async () => {
  const b = await chromium.launch();
  const out = {};
  const entrar = async (p) => {
    await p.addInitScript(() => localStorage.setItem("sb.bandeja.vista", "lista")); // Estas filas están en la lista
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click('#form-login button[type=submit]');
    await p.waitForSelector("#root:not([hidden])");
    await p.waitForSelector("[data-pregunta]");
    await p.waitForTimeout(700);
  };
  const abrir = async (p, caso) => {
    const fila = await p.$(`[data-pregunta="t-${caso}"] .pq-abrir`);
    await fila.scrollIntoViewIfNeeded();
    await fila.click();
    await p.waitForSelector(".pq-hoja");
    await p.waitForTimeout(600); // emerge y ajusta
  };
  const medir = (p) => p.evaluate(() => {
    const hoja = document.querySelector(".pq-hoja");
    const vp = { w: innerWidth, h: innerHeight };
    const dentro = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.top >= -0.5 && r.bottom <= vp.h + 0.5 && r.left >= -0.5 && r.right <= vp.w + 0.5; };
    const slide = hoja.querySelector(".pq-slides > .pq-q");
    const sr = slide.getBoundingClientRect();
    const enSlide = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.bottom <= sr.bottom + 0.5 && r.top >= sr.top - 0.5; };
    const ver = hoja.querySelector(".ph-ver");
    return {
      docSinScroll: document.documentElement.scrollHeight <= innerHeight,
      hojaSinScroll: [...hoja.querySelectorAll(".pq-slides > .pq-q")].every((s) => s.scrollHeight <= s.clientHeight + 1),
      enviarVisible: dentro(hoja.querySelector(".pq-acts .btn.pri")),
      tituloVisible: enSlide(slide.querySelector(".pq-t")) && slide.querySelector(".pq-t").getBoundingClientRect().height > 0,
      etiquetasVisibles: [...slide.querySelectorAll(".pq-lbl")].every(enSlide) && slide.querySelectorAll(".pq-lbl").length >= 3,
      recomendadaVisible: enSlide(slide.querySelector(".pill.rec")),
      // «Que decida el equipo» siempre a la vista y, desde la cesión 4, en la misma fila que «Otra…».
      tuVisible: !!hoja.querySelector(".pq-tu") && enSlide(hoja.querySelector(".pq-tu")) && dentro(hoja.querySelector(".pq-tu")),
      tuConOtra: Math.abs(hoja.querySelector(".pq-tu").getBoundingClientRect().top - hoja.querySelector(".pq-otra-op").getBoundingClientRect().top) < 2,
      // «Que decida el equipo» en una línea y fila ≤ 46 px; la nota vacía solo cede si no cabe.
      tuLineas: (() => { const l = hoja.querySelector(".pq-tu .pq-lbl"); return Math.round(l.getBoundingClientRect().height / parseFloat(getComputedStyle(l).lineHeight)); })(),
      filaAlto: Math.round(hoja.querySelector(".pq-tu").getBoundingClientRect().height * 10) / 10,
      notaVisible: (() => { const n = slide.querySelector(".pq-nota"); return getComputedStyle(n).display !== "none" && n.getBoundingClientRect().width > 0 && enSlide(n); })(),
      sobraConNota: (() => { const q = slide; const t = q.classList.contains("sin-nota"); q.classList.remove("sin-nota"); const v = q.scrollHeight - q.clientHeight; if (t) q.classList.add("sin-nota"); return v; })(),
      ultimaYOtraVisibles: enSlide([...slide.querySelectorAll(".pq-op")].pop()) && (!slide.querySelector(".pq-otra") || slide.querySelector(".pq-otra").hidden || enSlide(slide.querySelector(".pq-otra"))),
      ultimaOpcionCompleta: [...slide.querySelectorAll(".pq-op .pq-lbl")].every((l) => l.scrollHeight <= l.clientHeight + 1),
      sinDesborde: document.documentElement.scrollWidth <= innerWidth,
      ceder: Number(hoja.dataset.ceder),
      // Lo que sobra (px) en cada nivel de cesión: para ver cuánto falta cuando no cabe.
      sobra: [0, 1, 2, 3, 4, 5, 6, 7, 8].map((n) => { const antes = Number(hoja.dataset.ceder); for (let k = 1; k <= 8; k++) hoja.classList.toggle(`c${k}`, k <= n); const v = Math.max(...[...hoja.querySelectorAll(".pq-slides > .pq-q")].map((x) => x.scrollHeight - x.clientHeight)); for (let k = 1; k <= 8; k++) hoja.classList.toggle(`c${k}`, k <= antes); return v; }),
      botonVer: getComputedStyle(ver).display !== "none" ? ver.textContent : null,
      miniOculta: !slide.querySelector(".pq-adj-mini") || getComputedStyle(slide.querySelector(".pq-adj-mini")).display === "none",
    };
  });
  for (const [w, h] of [[390, 844], [375, 667]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await entrar(p);
    const r = (out[`${w}x${h}`] = {});
    for (const caso of CASOS) {
      await abrir(p, caso);
      r[caso] = await medir(p);
      await p.screenshot({ path: `${carpeta}/hoja-${w}x${h}-${caso}.png` });
      await p.click(".ph-x");
      await p.waitForSelector(".pq-hoja", { state: "detached" });
    }
    for (const caso of ["largo", "extremo"]) {
      await abrir(p, caso);
      r[caso] = await medir(p);
      await p.screenshot({ path: `${carpeta}/hoja-${w}x${h}-${caso}.png` });
      await p.click(".ph-x");
      await p.waitForSelector(".pq-hoja", { state: "detached" });
    }
    // «Otra…» elegida (con su texto y el control de imágenes): la página no se desborda y «Enviar» sigue a la vista.
    await abrir(p, "o3-sin");
    await p.click(".pq-hoja .pq-otra-in, .pq-hoja .pq-op:last-of-type input").catch(() => null);
    await p.click(".pq-hoja .pq-ops > .pq-otra-op").catch(() => null);
    await p.waitForTimeout(400);
    r.otraElegida = await p.evaluate(() => {
      const hoja = document.querySelector(".pq-hoja");
      const b = hoja.querySelector(".pq-acts .btn.pri").getBoundingClientRect();
      const adj = hoja.querySelector(".pq-adjuntar");
      return { docSinScroll: document.documentElement.scrollHeight <= innerHeight, enviarVisible: b.bottom <= innerHeight + 0.5 && b.top >= 0, hayAdjuntar: !!adj, adjuntarVisible: !!adj && adj.getBoundingClientRect().width > 0, otraAbierta: !!hoja.querySelector(".pq-otra:not([hidden])") };
    });
    await p.screenshot({ path: `${carpeta}/hoja-${w}x${h}-otra.png` });
    await p.click(".ph-x");
    await p.waitForSelector(".pq-hoja", { state: "detached" });
    // Una nota con texto nunca se esconde: escribirla y luego marcar «Otra…» la deja a la vista, sin scroll.
    // (casos no tocados antes: la hoja recuerda lo marcado)
    for (const caso of ["o2-sin", "o3-img", "o4-img"]) {
      await abrir(p, caso);
      // Si la nota ya nace escondida (vacía y sin sitio), el usuario no puede escribir en ella: no hay caso.
      if (!(await p.isVisible(".pq-hoja .pq-nota"))) {
        r[`nota-${caso}`] = { omitido: true };
        await p.click(".ph-x");
        await p.waitForSelector(".pq-hoja", { state: "detached" });
        continue;
      }
      await p.fill(".pq-hoja .pq-nota", "sin gastar más de 20 €");
      await p.click(".pq-hoja .pq-ops > .pq-otra-op");
      await p.waitForTimeout(500);
      r[`nota-${caso}`] = await p.evaluate(() => {
        const hoja = document.querySelector(".pq-hoja");
        const n = hoja.querySelector(".pq-nota");
        const sr = hoja.querySelector(".pq-slides > .pq-q").getBoundingClientRect();
        const nr = n.getBoundingClientRect();
        const e = hoja.querySelector(".pq-acts .btn.pri").getBoundingClientRect();
        return { valor: n.value, mostrada: getComputedStyle(n).display !== "none" && nr.width > 0, visible: getComputedStyle(n).display !== "none" && nr.width > 0 && nr.top >= sr.top - 0.5 && nr.bottom <= sr.bottom + 0.5,
          docSinScroll: document.documentElement.scrollHeight <= innerHeight, hojaSinScroll: [...hoja.querySelectorAll(".pq-slides > .pq-q")].every((x) => x.scrollHeight <= x.clientHeight + 1),
          enviarVisible: e.bottom <= innerHeight + 0.5 && e.top >= 0, ceder: Number(hoja.dataset.ceder) };
      });
      await p.screenshot({ path: `${carpeta}/hoja-${w}x${h}-nota-${caso}.png` });
      await p.click(".ph-x");
      await p.waitForSelector(".pq-hoja", { state: "detached" });
    }
    // Con una imagen adjunta a «Otra…», la fila [Otra…] [Que decida el equipo] no se deshace.
    for (const caso of ["o2-html", "o3-html"]) {
      await abrir(p, caso);
      await p.click(".pq-hoja .pq-ops > .pq-otra-op");
      const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
      await p.setInputFiles(".pq-hoja input[type=file]", { name: "a.png", mimeType: "image/png", buffer: png });
      await p.waitForSelector(".pq-hoja .pq-adj-chips:not([hidden])", { timeout: 4000 }).catch(() => null);
      await p.waitForTimeout(500);
      r[`adj-${caso}`] = await p.evaluate(() => {
        const hoja = document.querySelector(".pq-hoja");
        const q = hoja.querySelector(".pq-slides > .pq-q");
        const tu = hoja.querySelector(".pq-tu"), otra = hoja.querySelector(".pq-otra-op");
        const cr = (e) => e.getBoundingClientRect();
        const l = tu.querySelector(".pq-lbl");
        return { chips: hoja.querySelectorAll(".pq-adj-chips > *").length, ceder: Number(hoja.dataset.ceder),
          tuLineas: Math.round(cr(l).height / parseFloat(getComputedStyle(l).lineHeight)), tuAncho: Math.round(cr(tu).width),
          tuEnPantalla: cr(tu).right <= innerWidth + 0.5 && cr(tu).left >= 0, tuConOtra: Math.abs(cr(tu).top - cr(otra).top) < 2,
          docSinScroll: document.documentElement.scrollHeight <= innerHeight };
      });
      await p.screenshot({ path: `${carpeta}/hoja-${w}x${h}-adj-${caso}.png` });
      await p.click(".ph-x");
      await p.waitForSelector(".pq-hoja", { state: "detached" });
    }
    // Tarjeta mixta (una pregunta con contexto y otra sin él): la de sin contexto no se toca.
    await abrir(p, "mixta");
    await p.evaluate(() => { const s = document.querySelector(".pq-hoja .pq-slides"); s.scrollTo({ left: s.clientWidth, behavior: "instant" }); });
    await p.waitForTimeout(300);
    r.mixta = await p.evaluate(() => {
      const hoja = document.querySelector(".pq-hoja");
      const [a, b] = [...hoja.querySelectorAll(".pq-slides > .pq-q")];
      const ops = b.querySelector(".pq-ops");
      const cr = (e) => e.getBoundingClientRect();
      return { ceder: Number(hoja.dataset.ceder), conCtx: a.classList.contains("con-ctx"), sinCtx: !b.classList.contains("con-ctx"),
        opsDisplay: getComputedStyle(ops).display, otraAncho: Math.round(cr(b.querySelector(".pq-otra-op")).width), opsAncho: Math.round(cr(ops).width),
        sinTu: !b.querySelector(".pq-tu"), notaVisible: getComputedStyle(b.querySelector(".pq-nota")).display !== "none",
        tuConOtra1: Math.abs(cr(a.querySelector(".pq-tu")).top - cr(a.querySelector(".pq-otra-op")).top) < 2 };
    });
    await p.click(".ph-x");
    await p.waitForSelector(".pq-hoja", { state: "detached" });
    if (w === 375) {
      // El botón de arriba abre el adjunto en el visor.
      await abrir(p, "o4-img");
      await p.click(".ph-ver");
      await p.waitForSelector(".vis-full", { timeout: 3000 }).catch(() => null);
      out.adjuntoAbre = !!(await p.$(".vis-full"));
      await p.keyboard.press("Escape");
      await p.waitForTimeout(300);
      // Escape cierra solo el visor y no la hoja.
      out.hojaSigue = !!(await p.$(".pq-hoja"));
      await p.keyboard.press("Escape");
      await p.waitForSelector(".pq-hoja", { state: "detached" });
    }
    await ctx.close();
  }
  {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await entrar(p);
    // La fila corta de la lista.
    out.fila = {};
    for (const caso of ["o3-img", "antigua"]) {
      const sel = `[data-pregunta="t-${caso}"]`;
      await p.locator(sel).evaluate((e) => e.scrollIntoView({ block: "center" }));
      out.fila[caso] = await p.evaluate((s) => {
        const c = document.querySelector(s);
        const t = (q) => (c.querySelector(q) || {}).textContent || null;
        return { meta: t(".pq-cm"), titulo: t(".pq-ct"), desbloquea: t(".pq-cd"), recomendada: t(".pq-cr"), alto: Math.round(c.querySelector(".pq-abrir") ? c.querySelector(".pq-abrir").getBoundingClientRect().height : 0), hayTarjeta: !!c.querySelector(".pq .pq-op") };
      }, sel);
    }
    await p.locator('[data-pregunta="t-o3-img"]').evaluate((e) => e.scrollIntoView({ block: "center" }));
    await p.screenshot({ path: `${carpeta}/lista-fila-corta.png` });
    await p.screenshot({ path: `${carpeta}/lista-390x844.png` });
    // Varias preguntas: «1 de 3», deslizar, Siguiente → Enviar, y el error salta a la que falta.
    await abrir(p, "multi");
    const cuenta = () => p.evaluate(() => document.querySelector(".pq-hoja .ph-n").textContent);
    const boton = () => p.evaluate(() => document.querySelector(".pq-hoja .pq-acts .btn.pri").textContent);
    const m = (out.multi = { cuentas: [], botones: [] });
    m.cuentas.push(await cuenta()); m.botones.push(await boton());
    await p.screenshot({ path: `${carpeta}/hoja-multi-1.png` });
    // Deslizar con el dedo de verdad (scroll horizontal del contenedor).
    await p.evaluate(() => document.querySelector(".pq-hoja .pq-slides").scrollTo({ left: document.querySelector(".pq-hoja .pq-slides").clientWidth, behavior: "instant" }));
    await p.waitForTimeout(300);
    m.cuentas.push(await cuenta()); m.botones.push(await boton());
    await p.click(".pq-hoja .pq-acts .btn.pri"); // Siguiente
    await p.waitForTimeout(600);
    m.cuentas.push(await cuenta()); m.botones.push(await boton());
    await p.screenshot({ path: `${carpeta}/hoja-multi-3.png` });
    await p.click(".pq-hoja .pq-acts .btn.pri"); // Enviar sin responder la 1.ª: salta a ella con el error
    await p.waitForTimeout(700);
    m.errorSalta = { aviso: await p.evaluate(() => document.querySelector(".pq-hoja .pq-aviso").textContent), cuenta: await cuenta() };
    m.cabeCadaUna = await p.evaluate(() => [...document.querySelectorAll(".pq-slides > .pq-q")].every((s) => s.scrollHeight <= s.clientHeight + 1) && document.documentElement.scrollHeight <= innerHeight);
    await p.keyboard.press("Escape");
    await p.waitForSelector(".pq-hoja", { state: "detached" });
    // Cierre: Escape devuelve el foco a la fila; Enviar (con la respuesta simulada) cierra la hoja.
    const cierre = (out.cierre = {});
    await abrir(p, "o2-sin");
    await p.keyboard.press("Escape");
    cierre.escape = !(await p.$(".pq-hoja"));
    // El foco vuelve tras history.back() (popstate o, como mucho, 400 ms): se espera, no se lee de golpe.
    cierre.foco = await p
      .waitForFunction(() => document.activeElement && document.activeElement.classList.contains("pq-abrir"), null, { timeout: 3000 })
      .then(() => true, () => false);
    // Atrás (el gesto del iPhone) solo cierra la hoja y la Bandeja sigue montada.
    const atras = (out.atras = {});
    await abrir(p, "o2-sin");
    await p.goBack();
    await p.waitForSelector(".pq-hoja", { state: "detached", timeout: 3000 }).catch(() => null);
    await p.waitForSelector("[data-pregunta]", { timeout: 3000 }).catch(() => null);
    atras.cierra = !(await p.$(".pq-hoja"));
    atras.bandejaSigue = !!(await p.$('[data-pregunta="t-o2-sin"] .pq-abrir'));
    atras.rootLibre = await p.evaluate(() => !document.getElementById("root").inert);
    // Con el visor del adjunto encima, atrás cierra el visor y la hoja sigue.
    await abrir(p, "o2-img");
    await p.click(".pq-hoja .pq-adj-mini");
    await p.waitForSelector(".vis-full", { timeout: 3000 });
    await p.goBack();
    await p.waitForSelector(".vis-full", { state: "detached", timeout: 3000 }).catch(() => null);
    atras.visorCierraYHojaSigue = !(await p.$(".vis-full")) && !!(await p.$(".pq-hoja"));
    await p.keyboard.press("Escape");
    await p.waitForSelector(".pq-hoja", { state: "detached" });
    // Tocar el bloque de una tarea: la hoja se cierra y la ficha de la tarea queda a la vista.
    // La entrada del historial de la hoja no se queda: la ficha la sustituye, y un solo atrás
    // sale de la ficha a la Bandeja (antes hacía falta un atrás de más que no hacía nada visible).
    const estadoHistoria = () => p.evaluate(() => ({ d: history.state && history.state.d, o: history.state && history.state.o, hoja: !!(history.state && history.state.sbHoja), huerfana: !!(history.state && history.state.sbHojaHuerfana), len: history.length }));
    const fichaAbierta = () => p.evaluate(() => document.getElementById("sheet-host").children.length > 0);
    const antes = await estadoHistoria();
    await abrir(p, "o3-sin");
    await p.click(".pq-hoja .pq-bloque >> nth=0");
    await p.waitForTimeout(500);
    atras.bloqueAbreFicha = !(await p.$(".pq-hoja")) && (await fichaAbierta());
    const conFicha = await estadoHistoria();
    atras.fichaSinEntradaDeHoja = { antes, conFicha, ok: conFicha.d === antes.d + 1 && !conFicha.hoja && !conFicha.huerfana && !!conFicha.o };
    await p.goBack(); // un solo atrás: cierra la ficha y deja la Bandeja
    await p.waitForFunction(() => document.getElementById("sheet-host").children.length === 0, null, { timeout: 3000 }).catch(() => null);
    const trasAtras = await estadoHistoria();
    atras.unAtrasBasta = !(await fichaAbierta()) && trasAtras.d === antes.d && !trasAtras.o && !trasAtras.hoja && !!(await p.$('[data-pregunta="t-o3-sin"] .pq-abrir'));
    atras.fichaSinEntradaDeHoja.trasAtras = trasAtras;
    await p.keyboard.press("Escape"); // por si acaso
    await p.waitForFunction(() => document.getElementById("sheet-host").children.length === 0, null, { timeout: 3000 }).catch(() => null);
    let cuerpo = null;
    await p.route("**/api/sesiones/*/mensajes", async (ruta) => {
      cuerpo = JSON.parse(ruta.request().postData() || "{}");
      await ruta.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ run: { id: "r1", data: { status: "running", prompt: "x", createdAt: new Date().toISOString() } } }) });
    });
    await abrir(p, "o2-sin");
    await p.click(".pq-hoja .pq-op >> nth=0");
    await p.click(".pq-hoja .pq-acts .btn.pri");
    await p.waitForSelector(".pq-hoja", { state: "detached", timeout: 4000 }).catch(() => null);
    cierre.trasEnviar = !(await p.$(".pq-hoja"));
    cierre.body = cuerpo && cuerpo.texto;
    // «Que decida el equipo» manda la misma delegación que la tarea (la etiqueta en `elegidas` y la frase para Claude).
    cuerpo = null;
    await abrir(p, "o3-sin");
    await p.click(".pq-hoja .pq-tu");
    await p.click(".pq-hoja .pq-acts .btn.pri");
    await p.waitForSelector(".pq-hoja", { state: "detached", timeout: 4000 }).catch(() => null);
    out.delegar = { cierra: !(await p.$(".pq-hoja")), texto: cuerpo && cuerpo.texto, respuestas: cuerpo && cuerpo.respuestas };
    await ctx.close();
  }
  await b.close();
  require("fs").writeFileSync(`${carpeta}/medidas.json`, JSON.stringify(out, null, 1));
  console.log(JSON.stringify(out));
})();
