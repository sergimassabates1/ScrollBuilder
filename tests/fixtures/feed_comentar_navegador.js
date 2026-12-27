// Lo que se escribe o se dicta al comentar en el Feed no se pierde: node feed_comentar_navegador.js <playwright> <url> <capturas>
// Última línea: JSON con lo visto. Datos ficticios de test_web_feed_comentar_navegador.py.
const [, , PW, URL] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  // `completo`: si el dictado acaba (su final llega a los 400 ms) o se queda esperando al PC
  const abrir = async (completo) => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    p.envios = [];
    p.on("request", (r) => { if (r.method() === "POST" && /valoraciones|mazo\/registrar|mensajes|responder/.test(r.url())) p.envios.push([new globalThis.URL(r.url()).pathname, r.postData() || ""]); });
    // el dictado, de mentira: el micro abre y al parar añade « dictado»
    await p.route("**/mazo/cartas.js*", async (r) => {
      const real = await r.fetch();
      await r.fulfill({ response: real, body: (await real.text()).replace("E.c.dictado(ta, o.sesion)", "window.__dictado(E.c, ta)") });
    });
    await p.addInitScript((acaba) => {
      window.__sbDeshacerMs = 900;
      window.__dictado = ({ h }, ta) => {
        // como el de verdad: al hablar escribe un trozo provisional y al acabar lo cambia por el texto entero
        let activo = false, falta = false;
        const pon = (t) => { ta.value = t; ta.dispatchEvent(new Event("input", { bubbles: true })); };
        const empieza = () => { activo = falta = true; pon(`${ta.value} dic`); };
        const fin = () => { pon(ta.value.replace(/ dic(?!tado)/, " dictado")); falta = false; ta.dispatchEvent(new CustomEvent("sb-dictado-fin", { detail: "dictado" })); };
        const caja = h("div", { class: "voz-caja con-voz", "data-voz": "reposo" }, h("div", { class: "voz-texto" }, ta), h("button", { class: "voz-btn", type: "button", onclick: empieza }, "mic"));
        return { caja, activo: () => activo, vivo: () => falta, acabar: () => new Promise((ok) => { activo = false; setTimeout(() => { if (acaba) fin(); ok(acaba); }, 400); }) };
      };
    }, completo);
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    return p;
  };
  const post = (p, t) => p.locator(".cj-post:not(.sale)", { hasText: t }).first();
  const TA = ".cj-hoja textarea";
  const escribir = async (p, t, texto) => { await post(p, t).locator(".cj-comentar").click(); await p.fill(TA, texto); };
  const leer = async (p, t) => { await post(p, t).locator(".cj-comentar").click(); const v = await p.inputValue(TA); await p.click(".cj-hoja-x"); return v; };
  const envio = (p, parte) => p.waitForRequest((r) => r.method() === "POST" && r.url().includes(parte), { timeout: 15000 });

  let p = await abrir(true);
  // cerrar con la ✕ mientras se dicta: el final llega después y se guarda; y si ya se reabrió, cae en el cuadro nuevo
  await escribir(p, "¿Qué color?", "Escrito");
  await p.click(".cj-hoja .voz-btn");
  await p.click(".cj-hoja-x");
  await p.waitForTimeout(900);
  res.cerrado = await leer(p, "¿Qué color?");
  await escribir(p, "¿Qué color?", "Otra");
  await p.click(".cj-hoja .voz-btn");
  await p.click(".cj-hoja-x");
  await post(p, "¿Qué color?").locator(".cj-comentar").click();
  await p.locator(TA).pressSequentially(" y más"); // se puede seguir escribiendo mientras acaba
  await p.waitForTimeout(900);
  res.reabierto = await p.inputValue(TA);
  await p.click(".cj-hoja-x");
  // «Visto» y 👍 con un comentario escrito lo mandan
  await escribir(p, "Aviso uno", "Comentario uno");
  await p.click(".cj-hoja-x");
  res.boton = await post(p, "Aviso uno").locator('[data-resp="visto"]').textContent();
  p.envios = [];
  await post(p, "Aviso uno").locator('[data-resp="visto"]').click();
  await p.waitForTimeout(2000);
  res.visto = p.envios.some(([, c]) => c.includes("Comentario uno"));
  await escribir(p, "Aviso dos", "Comentario dos");
  await p.click(".cj-hoja-x");
  const like = envio(p, "/api/valoraciones");
  await post(p, "Aviso dos").locator('[data-voto="like"]').click();
  const cuerpo = (await like).postDataJSON();
  res.like = [cuerpo.voto, cuerpo.comentario];
  // con el dictado a medias, «Visto» y 👍 no contestan: lo dicen, y en cuanto acaba sale entero
  await escribir(p, "Aviso tres", "Comentario tres");
  await p.click(".cj-hoja .voz-btn");
  await p.click(".cj-hoja-x");
  p.envios = [];
  await post(p, "Aviso tres").locator('[data-resp="visto"]').click();
  await post(p, "Aviso tres").locator('[data-voto="like"]').click();
  res.pronto = { aviso: await p.getByText("Tu dictado aún se está escribiendo").count(), sigue: await post(p, "Aviso tres").count(), pulgar: await post(p, "Aviso tres").locator('[data-voto="like"]').getAttribute("aria-pressed") };
  await p.waitForTimeout(700);
  await post(p, "Aviso tres").locator('[data-resp="visto"]').click();
  await p.waitForTimeout(2000);
  res.pronto.envios = p.envios.filter(([, c]) => c.includes("Comentario tres")).map(([, c]) => c.includes("Comentario tres dictado"));
  // llega otra entrega con el cuadro abierto: lo escrito sigue
  let nueva = false;
  await p.route("**/api/bandeja*", async (r) => {
    const real = await r.fetch(), j = await real.json();
    if (nueva) for (const x of j.resultados || []) Object.assign(x, { key: `${x.key}+`, entrega: `${x.entrega}+` });
    await r.fulfill({ response: real, json: j });
  });
  await escribir(p, "Informe de ventas", "Falta el gráfico");
  const antes = await post(p, "Informe de ventas").getAttribute("data-key");
  nueva = true;
  // el sondeo ve un cambio en las tareas y la app vuelve a pedir las cartas
  await p.route("**/api/cambios*", async (r) => {
    const real = await r.fetch(), j = await real.json();
    await r.fulfill({ response: real, json: { ...j, cambios: [...(j.cambios || []), ["tasks", "PRJ-1"]] } });
  });
  await p.waitForFunction((k) => ![...document.querySelectorAll(".cj-post:not(.sale)")].some((x) => x.dataset.key === k), antes, { timeout: 30000 }).catch(() => null);
  res.cambio = antes !== await post(p, "Informe de ventas").getAttribute("data-key");
  if (await p.locator(".cj-hoja").count()) await p.click(".cj-hoja-x");
  res.entrega = await leer(p, "Informe de ventas");

  // imagen y dictado en el Feed, y la carta se sigue a pantalla completa: salen el texto entero y la imagen
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
  await escribir(p, "¿Qué tamaño?", "Con foto");
  await p.locator(".cj-hoja input[type=file]").setInputFiles({ name: "a.png", mimeType: "image/png", buffer: png });
  await p.waitForTimeout(500);
  await p.click(".cj-hoja .voz-btn");
  await p.click(".cj-hoja-x");
  await p.evaluate((k) => window.SBCARTAS.abrir(k), await post(p, "¿Qué tamaño?").getAttribute("data-key"));
  await p.locator(".cj-juego .cj-comentar").click();
  await p.waitForTimeout(900);
  await p.click(".cj-hoja-x"); // y de vuelta en el Feed, igual
  await p.keyboard.press("Escape");
  await p.locator(".cj-juego").waitFor({ state: "detached" });
  await post(p, "¿Qué tamaño?").locator(".cj-comentar").click();
  const respuesta = envio(p, "/responder");
  await p.click(".cj-hoja .c-enviar");
  const mandado = (await respuesta).postDataJSON();
  res.foto = [mandado.texto, (mandado.adjuntos || []).length];

  // enviar dictando sin el texto aún: no sale a medias y el cuadro lo dice
  p = await abrir(false);
  await escribir(p, "¿Qué color?", "A medias");
  await p.click(".cj-hoja .voz-btn");
  p.envios = [];
  await p.click(".cj-hoja .c-enviar");
  await p.waitForTimeout(2200);
  await p.click(".cj-hoja-x"); // ni al reabrirlo
  await post(p, "¿Qué color?").locator(".cj-comentar").click();
  await p.click(".cj-hoja .c-enviar");
  await p.waitForTimeout(1500);
  res.aMedias = { envios: p.envios.length, aviso: await p.locator(".cj-hoja .cj-ta-aviso").textContent() };
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
