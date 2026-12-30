// Los textos y entradas del modo simple (SB-660). Uso: node textos_simple_navegador.js <playwright> <url> <carpeta> <es|en> <caso>.
// Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma, caso] = process.argv.slice(3);
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  for (const [ancho, opciones] of [[375, { viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true }], [1280, { viewport: { width: 1280, height: 800 } }]]) {
    const p = await (await b.newContext(opciones)).newPage();
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector(".cj-cab", { timeout: 15000 });
    await dormir(1500);
    const texto = async (sel) => ((await p.locator(sel).filter({ visible: true }).allTextContents()).join(" ")).trim();
    const foto = (n) => p.screenshot({ path: `${carpeta}/${n}-${ancho}-${idioma}.png` });
    const r = (out[ancho] = {
      cabecera: `${await texto(".cj-t")} ${await texto(".cj-num-feed")}`.trim(),
      vacio: await texto(".cj-feed-vacio"),
      // la cabecera entera cabe: ni se recorta el número ni se sale la barra
      cabe: await p.evaluate(() => { const c = document.querySelector(".cj-cab"), n = document.querySelector(".cj-num-feed"); return c.scrollWidth <= c.clientWidth && n.scrollWidth <= n.clientWidth; }),
    });
    await foto(`feed-${caso}`);
    if (caso !== "preguntas") continue;
    const mas = ancho === 375 ? ".bbar .bb-mas" : ".side .nav-mas";
    const abrir = async (sitio) => {
      let toques = 0;
      await p.click(mas); toques++;
      await p.waitForSelector("#mas-host .mas-fila", { timeout: 5000 }).catch(async () => { await p.screenshot({ path: `${carpeta}/fallo-${ancho}-${sitio}.png` }); throw new Error(`sin Más a ${ancho} ${sitio}`); });
      await p.click(`#mas-host [data-act="ajsec"][data-id="${sitio}"]`, { timeout: 5000 }).catch(async () => { await p.screenshot({ path: `${carpeta}/fallo-${ancho}-${sitio}.png` }); throw new Error(`sin fila a ${ancho} ${sitio}: ${await p.locator("#mas-host .mf-t").allTextContents()}`); }); toques++;
      await dormir(2000);
      // dónde queda el título del bloque, contado desde arriba de la vista
      const arriba = await p.evaluate((s) => {
        const n = document.querySelector(s === "permisos" ? "#aj-permisos h2" : ".aj-sec-cuerpo h2");
        const v = document.getElementById("content").getBoundingClientRect();
        return n && n.getClientRects().length ? Math.round(n.getBoundingClientRect().top - v.top) : null;
      }, sitio);
      const alto = await p.evaluate(() => document.getElementById("content").getBoundingClientRect().height);
      const titulo = await texto(sitio === "permisos" ? "#aj-permisos h2" : ".aj-sec-cuerpo h2:first-of-type");
      await foto(sitio);
      return { toques, arriba, alto: Math.round(alto), titulo };
    };
    await p.click(mas);
    await p.waitForSelector("#mas-host .mas-fila");
    r.avanzado = await p.locator("#mas-host .mas-avanzado .mf-t").allTextContents();
    await foto("mas");
    await p.click("#mas-host .mas-x");
    await dormir(400);
    r.permisos = await abrir("permisos");
    r.modelos = await abrir("modelos");
    // de Ajustes a Ajustes no queda una entrada repetida: un solo «atrás» vuelve al Feed
    await p.goBack();
    await dormir(600);
    r.atras = await p.evaluate(() => window.SBT.vista());
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
