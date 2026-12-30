// El Feed del paquete cuando le falta una pieza y cuando su «⋯» no tiene nada: node feed_a_medias_navegador.js
// <playwright> <url> <carpeta de capturas>. Imprime en la última línea un JSON. Datos ficticios.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = {};

async function entrar(b, w, h, roto) {
  const ctx = await b.newContext({ viewport: { width: w, height: h }, hasTouch: w < 500, isMobile: w < 500 });
  await ctx.addInitScript(() => { window.__sbDeshacerMs = 500; }); // lo pospuesto sale sin esperar
  if (roto) await ctx.route(`**/${roto}*`, (r) => r.abort());
  const p = await ctx.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  return { ctx, p, errores };
}

// «Ver más» va al final del texto, en su última línea, sin nada encima y sin que el detalle ocupe sitio plegado
const verMas = async () => {
  const o = [];
  for (const post of document.querySelectorAll(".cj-post:not(.abierto)")) {
    const l = post.querySelector(".cj-lamina");
    if (!l) continue;
    post.scrollIntoView({ block: "start" });
    await new Promise((ok) => setTimeout(ok, 50));
    const t = post.querySelector(".pz-texto"), b = t && t.querySelector(".cj-post-mas");
    if (!b || b.hidden) { o.push(`sin «Ver más»: ${post.dataset.key}`); continue; }
    b.scrollIntoView({ block: "center" });
    const m = b.getBoundingClientRect(), c = t.getBoundingClientRect();
    const e = document.elementFromPoint((m.left + m.right) / 2, (m.top + m.bottom) / 2);
    const lineas = Math.round(c.height / parseFloat(getComputedStyle(t).lineHeight));
    o.push((l.offsetHeight === 0 && lineas <= 2 && Math.abs(m.bottom - c.bottom) < 4 && m.right <= c.right + 1 && e === b) || JSON.stringify([post.className, t.className, l.offsetHeight, lineas, m, c, e && e.className]));
  }
  return o;
};
// Tocar el texto despliega el detalle justo debajo; «Ver menos» lo pliega
const desplegar = async () => {
  const post = [...document.querySelectorAll(".cj-post")].find((x) => x.querySelector(".cj-lamina"));
  const l = post.querySelector(".cj-lamina"), t = post.querySelector(".pz-texto"), b = t.querySelector(".cj-post-mas");
  t.firstElementChild.click();
  const r = [l.offsetHeight > 0, l.getBoundingClientRect().top - t.getBoundingClientRect().bottom < 20, b.textContent];
  b.click();
  return [...r, l.offsetHeight, b.textContent];
};

(async () => {
  const b = await chromium.launch();
  // 1) sin nada apartado ni llamada, el «⋯» de la barra no se ve; al dejar una carta para luego, sí
  for (const [w, h] of [[390, 844], [1280, 800]]) {
    const { ctx, p, errores } = await entrar(b, w, h);
    await p.waitForSelector(".cj-post");
    await p.waitForTimeout(500);
    const r = (res[`menu_${w}`] = { errores, vacio: await p.locator(".cj-menu-cab").isVisible() });
    // el «⋯» de un post pegado al borde de abajo se ve entero; también a media altura en una pantalla baja (móvil tumbado), donde no cabe ni arriba ni abajo
    r.cabe = [];
    for (const [alto, hueco] of [[h, 30], [400, 150]]) {
      await p.setViewportSize({ width: w, height: alto });
      await p.waitForTimeout(300);
      r.cabe.push(await p.evaluate(async (hueco) => {
        const c = document.querySelector("#content"), post = document.querySelector(".cj-post"), boton = post.querySelector(".cj-menu-b");
        post.style.marginTop = "900px"; // sitio para bajarlo hasta el borde
        c.scrollTop += boton.getBoundingClientRect().bottom - (c.getBoundingClientRect().bottom - hueco);
        await new Promise((ok) => setTimeout(ok, 200));
        const antes = Math.round(c.getBoundingClientRect().bottom - boton.getBoundingClientRect().bottom);
        boton.click();
        await new Promise((ok) => setTimeout(ok, 200));
        const l = post.querySelector(".cj-menu-l").getBoundingClientRect(), v = c.getBoundingClientRect(), techo = document.querySelector(".cj-cab").getBoundingClientRect().bottom;
        boton.click();
        post.style.marginTop = "";
        c.scrollTop = 0;
        return { pegado: Math.abs(antes - hueco) <= 5, dentro: l.height > 0 && l.top >= techo - 1 && l.bottom <= v.bottom + 1 };
      }, hueco));
    }
    await p.setViewportSize({ width: w, height: h });
    await p.waitForTimeout(300);
    // en una pantalla baja, un post plegado no se sale de su alto: el siguiente taparía «Comentar»
    r.seSalen = []; r.verMas = [];
    for (const [an, al] of w < 500 ? [[390, 568], [375, 568]] : [[844, 390], [1280, 390]]) {
      await p.setViewportSize({ width: an, height: al });
      await p.waitForTimeout(500);
      r.seSalen.push(...await p.evaluate(async (t) => {
        const o = [];
        for (const x of document.querySelectorAll(".cj-post:not(.abierto)")) {
          x.scrollIntoView(); // fuera de la vista no se maqueta
          await new Promise((ok) => setTimeout(ok, 50));
          if (x.scrollHeight > x.clientHeight + 1) o.push(`${t} ${x.dataset.key}: ${x.scrollHeight - x.clientHeight}`);
        }
        return o;
      }, `${an}x${al}`));
      r.verMas.push(...await p.evaluate(verMas));
      await p.screenshot({ path: `${OUT}/ver-mas-${an}x${al}.png` });
    }
    await p.setViewportSize({ width: w, height: h });
    await p.waitForTimeout(500);
    await p.screenshot({ path: `${OUT}/ver-mas-${w}.png` });
    r.verMas.push(...await p.evaluate(verMas));
    r.desplegar = await p.evaluate(desplegar);
    if (w < 500) { // una sola vez: la carta pospuesta ya lo está para la otra pasada
      await p.locator(".cj-post .cj-menu-b").first().click();
      await p.locator(".cj-post .cj-menu-l > .cj-bar-b:visible", { hasText: "Más tarde" }).first().click();
      await p.locator(".cj-hoja .cj-horas button").first().click();
      await p.locator(".cj-menu-cab").waitFor();
      r.conPospuesta = true;
    }
    await ctx.close();
  }
  // 2) si una lógica del Feed no llega, «Bandeja» vuelve y ahí se puede contestar
  for (const pieza of ["mazo-puro.js", "cartas-puro.js"]) {
    const { ctx, p, errores } = await entrar(b, 390, 844, pieza);
    await p.locator('.bbar [data-act="mas"]').click();
    await p.locator('.mas-fila[data-view="bandeja"]').click();
    await p.waitForSelector("[data-pregunta], .dcard");
    await p.screenshot({ path: `${OUT}/sin-${pieza}.png` });
    res[pieza] = { errores, vista: await p.evaluate(() => window.SBT.vista()), preguntas: await p.locator(".dcard").count() };
    // el aviso con la app cerrada entra por `?abrir=mazo:…` (una carta, o "" si eran varias)
    const vista = () => p.evaluate(() => window.SBT.vista());
    res[pieza].avisos = [];
    for (const clave of ["", "t:PRJ-1:x"]) {
      await p.goto(`${URL}?abrir=mazo:${encodeURIComponent(clave)}`);
      await p.waitForSelector(".dcard");
      res[pieza].avisos.push(await vista());
    }
    // con la app abierta en otra vista, el aviso agrupado llega como mensaje del service worker
    await p.evaluate(() => window.SBT.setView("chat"));
    await p.waitForTimeout(800);
    await p.evaluate(() => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data: { tipo: "abrir", mazo: "" } })));
    await p.waitForTimeout(500);
    res[pieza].avisos.push(await vista());
    await ctx.close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
