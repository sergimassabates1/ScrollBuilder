// El «recorrido» en la app de verdad: su carta en el Feed, abierto a pantalla completa y la tarjeta del chat.
// node recorrido_navegador.js <playwright> <url> <carpeta de capturas>. Última línea: JSON con lo visto.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], vistas: {} };

(async () => {
  const b = await chromium.launch();
  for (const tema of ["light", "dark"]) {
    for (const [w, h] of [[390, 844], [1280, 800], [320, 640]]) {
      const ctx = await b.newContext({ viewport: { width: w, height: h }, colorScheme: tema, serviceWorkers: "block", hasTouch: w < 500, isMobile: w < 500 });
      const p = await ctx.newPage();
      p.setDefaultTimeout(15000);
      // El error del service worker es del propio Playwright al bloquearlo dentro del marco aislado.
      p.on("pageerror", (e) => { if (!/Service worker is disabled/.test(e.message)) res.errores.push(e.message); });
      p.on("console", (m) => { if (m.type() === "error" && !/401/.test(m.text())) res.errores.push(m.text()); });
      await p.goto(URL);
      await p.fill("input[name=usuario]", "ana");
      await p.fill("input[name=password]", "una-contraseña-larga");
      await p.click("button[type=submit]");
      const v = (res.vistas[`${w}-${tema}`] = {});
      const sobra = (donde) => donde.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      const foto = async (nombre) => { await p.waitForTimeout(500); if (w !== 320) await p.screenshot({ path: `${OUT}/${nombre}-${w}-${tema}.png` }); };
      const listas = (sitio) => sitio.locator(".rec-caja img").evaluateAll((im) => Promise.all(im.map((i) => i.decode().then(() => i.naturalWidth > 0))));

      const post = p.locator(".cj-post").first();
      await post.locator(".rec-caja").waitFor();
      v.cartas = await p.locator(".cj-post").count();
      v.marcosEnElPost = await post.locator("iframe").count();
      v.etiqueta = await post.locator(".cj-post-rec").textContent();
      v.cuenta = await post.locator(".rec-cuenta").textContent();
      v.tira = (await listas(post)).length;
      // la última asoma cortada: hay más pasos que capturas enteras
      v.cortada = await post.locator(".rec-tira").evaluate((t) => t.lastElementChild.getBoundingClientRect().right > t.getBoundingClientRect().right + 8);
      v.alto = await post.evaluate((el) => el.getBoundingClientRect().height / window.innerHeight);
      v.sobraFeed = await sobra(p);
      await foto("1-feed");

      for (const boton of [".rec-tira", ".rec-ver"]) {
        await post.locator(boton).click();
        await p.locator(".vis-full iframe").waitFor();
        if (boton === ".rec-tira") await p.locator(".vis-full .vis-cerrar").click();
      }
      const doc = p.frameLocator(".vis-full iframe");
      await doc.locator("h1").waitFor();
      const marco = p.frames().find((f) => f !== p.mainFrame() && f.url().includes("/api/visuales/"));
      v.titulo = await doc.locator("h1").innerText();
      v.pasos = await doc.locator("figure").count();
      v.porFila = await doc.locator(".g").first().evaluate((g) => { const t = [...g.children].map((f) => Math.round(f.getBoundingClientRect().top)); return t.filter((x) => x === t[0]).length; });
      v.sobraDoc = await sobra(marco);
      await foto("2-recorrido");
      if (w !== 320) await marco.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await foto("2b-recorrido-final");
      await marco.evaluate(() => window.scrollTo(0, 0));
      // una captura se ve en grande al tocarla y se cierra al tocarla otra vez, sin dejar historial
      const antes = await p.evaluate(() => history.length);
      const primera = doc.locator("summary").first();
      const ancho = async () => (await primera.boundingBox()).width;
      const [chica, enMarco] = [await ancho(), await marco.evaluate(() => window.innerWidth)];
      await primera.click();
      v.grande = Math.round(await ancho()) === enMarco && chica < enMarco * 0.8;
      await foto("3-captura-grande");
      await primera.click();
      v.vuelve = Math.abs((await ancho()) - chica) < 1;
      v.historial = (await p.evaluate(() => history.length)) - antes;
      await p.goBack();
      await p.locator(".vis-full").waitFor({ state: "detached" });
      v.atrasCierra = true;

      await post.locator(".cj-menu-post").first().click();
      await p.getByRole("button", { name: "Ir a la conversación" }).locator("visible=true").first().click();
      const tarjeta = p.locator('.vis[data-clase="recorrido"]').first();
      await tarjeta.locator(".rec-ver").waitFor();
      await listas(tarjeta);
      await tarjeta.scrollIntoViewIfNeeded();
      v.chat = { marcos: await tarjeta.locator("iframe").count(), sueltas: await p.locator(".vis").count(), cuenta: await tarjeta.locator(".rec-cuenta").innerText() };
      v.sobraChat = await sobra(p);
      await foto("4-chat");
      await tarjeta.locator(".rec-ver").click();
      await p.locator(".vis-full iframe").waitFor();
      await ctx.close();
    }
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
