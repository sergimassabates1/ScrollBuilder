// El carrusel de imágenes (preguntas con imagen en cada opción e imágenes de `imaginar`), en un
// navegador real. Uso: node carrusel_navegador.js <ruta de playwright> <url> <carpeta de capturas>.
// Última línea de la salida: JSON con las medidas.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const out = {};
  const entrar = async (p) => {
    await p.addInitScript(() => localStorage.setItem("sb.bandeja.vista", "lista"));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click('#form-login button[type=submit]');
    await p.waitForSelector("#root:not([hidden])");
    await p.waitForSelector('[data-view="bandeja"]', { state: "attached" }); // el tablero ya pintó
  };
  const medir = (sel) => (root) => root.evaluate((s) => {
    const c = document.querySelector(s);
    const pista = c.querySelector(".carr-pista");
    const r = pista.getBoundingClientRect();
    const diapos = [...pista.children];
    const visibles = diapos.filter((d) => { const x = d.getBoundingClientRect(); return x.left >= r.left - 1 && x.right <= r.right + 1; });
    return {
      n: diapos.length, visibles: visibles.length, scrollLeft: Math.round(pista.scrollLeft), ancho: Math.round(r.width),
      alto: Math.round(r.height), letras: [...c.querySelectorAll(".carr-letra")].map((x) => x.textContent),
      actual: (c.querySelector('.carr-letra[aria-current="true"]') || {}).textContent || null,
      filasOpcion: [...((c.closest(".pq-q, .pq") || document.createElement("p")).querySelectorAll(".pq-op .pq-letra"))].map((x) => x.textContent),
      pie: (c.querySelector(".pq-carr-nombre") || {}).textContent || null,
      elegir: (c.querySelector(".pq-elegir") || {}).textContent || null,
      desborde: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
    };
  }, sel);

  for (const [nombre, w, h, movil, esquema] of [["pc", 1280, 1000, false, "light"], ["movil", 390, 844, true, "dark"]]) {
    const opciones = { viewport: { width: w, height: h }, isMobile: movil, hasTouch: movil, colorScheme: esquema };
    let ctx = await b.newContext(opciones);
    let p = await ctx.newPage();
    await entrar(p);
    const r = (out[nombre] = {});

    // --- Bandeja: la pregunta pendiente con imágenes ---
    await p.waitForSelector('[data-pregunta="t-preg"] .carr-pista img', { state: "attached", timeout: 15000 });
    await p.waitForTimeout(700);
    const tarj = '[data-pregunta="t-preg"] .carr';
    r.bandeja = await medir(tarj)(p);
    await p.locator('[data-pregunta="t-preg"]').evaluate((e) => e.scrollIntoView({ block: "center" }));
    await p.screenshot({ path: `${carpeta}/${nombre}-bandeja-1.png` });
    // Flecha «siguiente»: pasa a la B sin marcar nada.
    await p.click(`${tarj} .carr-flecha.sig`);
    await p.waitForTimeout(700);
    r.tras_flecha = await medir(tarj)(p);
    r.marcadas_tras_flecha = await p.evaluate(() => document.querySelectorAll('[data-pregunta="t-preg"] .pq-op input:checked').length);
    // Letra D: va a la D.
    await p.click(`${tarj} .carr-letra:nth-child(4)`);
    await p.waitForTimeout(700);
    r.tras_letra = await medir(tarj)(p);
    // «Elegir la D» marca la opción D y lo dice.
    await p.click(`${tarj} .pq-elegir`);
    r.tras_elegir = await p.evaluate(() => ({
      marcada: [...document.querySelectorAll('[data-pregunta="t-preg"] .pq-op input')].findIndex((i) => i.checked),
      boton: document.querySelector('[data-pregunta="t-preg"] .pq-elegir').textContent,
      letraElegida: [...document.querySelectorAll('[data-pregunta="t-preg"] .carr-letra')].findIndex((l) => l.classList.contains("elegida")),
    }));
    await p.screenshot({ path: `${carpeta}/${nombre}-bandeja-2.png` });
    // Marcar la opción B de la lista (abajo) lleva el carrusel a la B.
    await p.click('[data-pregunta="t-preg"] .pq-op:nth-child(2)');
    await p.waitForTimeout(700);
    r.tras_opcion = await medir(tarj)(p);
    r.marcada_tras_opcion = await p.evaluate(() => [...document.querySelectorAll('[data-pregunta="t-preg"] .pq-op input')].findIndex((i) => i.checked));
    // Tocar la imagen la abre en grande sin marcar otra cosa.
    await p.click(`${tarj} .carr-diapo .pq-img`);
    await p.waitForSelector(".vis-full");
    r.visorAbierto = true;
    await p.keyboard.press("Escape");
    await p.waitForTimeout(300);

    // --- Bandeja: los visuales que cuelgan de una tarea con pregunta ---
    await p.waitForSelector("#card-PRJ-200 .carr-pista img", { state: "attached", timeout: 15000 }).catch(async (e) => { console.error(await p.evaluate(() => JSON.stringify([...document.querySelectorAll(".dcard")].map((c) => [c.id, c.className, c.querySelector(".dc-vis") ? c.querySelector(".dc-vis").innerHTML.slice(0, 300) : null])))); throw e; });
    await p.waitForTimeout(500);
    r.tarea = await medir("#card-PRJ-200 .carr")(p);
    await p.locator("#card-PRJ-200").evaluate((e) => e.scrollIntoView({ block: "center" }));
    await p.screenshot({ path: `${carpeta}/${nombre}-bandeja-tarea.png` });

    // --- Chat: la misma pregunta y las imágenes de imaginar ---
    for (const [clave, titulo] of [["chat_pregunta", "Charla preg"], ["chat_imaginar", "Charla imag"]]) {
      await ctx.close(); // una sesión nueva por conversación: la lista de chats se ve entera
      ctx = await b.newContext(opciones);
      p = await ctx.newPage();
      await entrar(p);
      await p.waitForSelector('[data-view="chat"]', { state: "attached" });
      await p.evaluate(() => document.querySelector('[data-view="chat"]').click());
      await p.waitForSelector(".c-ses");
      await p.locator(".c-ses", { hasText: titulo }).first().click();
      await p.waitForSelector(".carr-pista img", { state: "attached", timeout: 15000 });
      await p.waitForTimeout(900);
      const sel = clave === "chat_pregunta" ? ".turno .pq .carr" : ".turno .vis-grupo .carr";
      await p.waitForSelector(sel);
      r[clave] = await medir(sel)(p);
      if (clave === "chat_imaginar") {
        r.imaginar_sin_grid = await p.evaluate(() => getComputedStyle(document.querySelector(".vis-grupo")).display !== "grid");
        // Deslizar con el dedo / rueda: la pista pasa a la 2.ª.
        await p.evaluate(() => { const pi = document.querySelector(".vis-grupo .carr-pista"); pi.scrollTo({ left: pi.clientWidth, behavior: "instant" }); });
        await p.waitForTimeout(500);
        r.imaginar_tras_deslizar = await medir(sel)(p);
        // El visor grande pasa de una a otra sin volver al chat, y «atrás» sale de las imágenes.
        const hist0 = await p.evaluate(() => history.length);
        await p.click(".vis-grupo .carr-diapo[data-actual] .vis-medio");
        await p.waitForSelector(".vis-full");
        const cuenta = () => p.evaluate(() => (document.querySelector(".vis-full .vis-cuenta") || {}).textContent || null);
        r.visor_cuenta_0 = await cuenta();
        await p.keyboard.press("ArrowRight");
        r.visor_cuenta_1 = await cuenta();
        // El dedo: deslizar a la izquierda pasa a la siguiente (con el dedo no hay evento de teclado).
        await p.evaluate(() => {
          const c = document.querySelector(".vis-full-cuerpo");
          const t = (tipo, x) => c.dispatchEvent(new PointerEvent(tipo, { bubbles: true, pointerId: 1, pointerType: "touch", clientX: x, clientY: 200 }));
          t("pointerdown", 300); t("pointermove", 200); t("pointerup", 100);
        });
        await p.waitForTimeout(400); // la tira se desliza antes de repintar
        r.visor_cuenta_2 = await cuenta();
        // A tamaño real, con la imagen más ancha que la pantalla, deslizar es desplazarse (no pasa de imagen).
        r.visor_historial = (await p.evaluate(() => history.length)) - hist0;
        await p.goBack();
        await p.waitForTimeout(300);
        r.visor_cerrado_con_atras = await p.evaluate(() => !document.querySelector(".vis-full"));
        r.visor_chat_sigue = await p.evaluate(() => !!document.querySelector(".c-turnos .vis-grupo"));
      }
      await p.locator(sel).first().evaluate((e) => e.scrollIntoView({ block: "center" }));
      await p.screenshot({ path: `${carpeta}/${nombre}-${clave}.png` });
    }
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
