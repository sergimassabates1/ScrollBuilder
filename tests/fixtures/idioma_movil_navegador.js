// La línea que ofrece el idioma del navegador (SB-938). Uso: node idioma_movil_navegador.js <playwright> <url>
// <carpeta> <ancho> <idioma de la app> <alto>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho, app, alto] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761 || Number(alto) <= 500; // también el móvil tumbado
  const errores = [];
  const res = { errores };
  const suyo = app === "en" ? "es" : "en";

  const abrir = async (locale) => {
    const c = await b.newContext({ locale, viewport: { width: Number(ancho), height: Number(alto) }, hasTouch: movil, isMobile: movil });
    const p = await c.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errores.push(e.message));
    await p.goto(base);
    await p.waitForSelector("#form-login");
    const antes = await p.locator(".oi").count(); // en la entrada no sale
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await listo(p);
    return { p, antes };
  };
  const listo = async (p) => { await p.waitForSelector("html[data-sb-listo]"); await p.waitForTimeout(500); };
  const lineas = (p) => p.locator(".oi").count();
  // Dónde queda: dentro de la ventana, sin pisar el contenido ni la barra del móvil.
  const huecos = (p) => p.evaluate(() => {
    const caja = (s) => { const e = document.querySelector(s); return e && e.getClientRects().length ? e.getBoundingClientRect() : null; };
    const l = caja(".oi"), c = caja("#content"), barra = caja(".bbar"), lado = caja(".side");
    return {
      pisaContenido: c.bottom > l.top + 0.5, pisaBarra: !!barra && l.bottom > barra.top + 0.5,
      fuera: l.left < 0 || l.right > innerWidth + 0.5 || l.bottom > innerHeight + 0.5,
      pisaLado: !!lado && lado.right > 0 && l.left < lado.right - 0.5,
      pisaMic: ((m) => !!m && m.bottom > l.top + 0.5 && m.right > l.left && m.left < l.right)(caja(".mic-suelto .bb-mic")),
      sencilla: !!document.querySelector(".app.simple"),
      desborda: document.documentElement.scrollWidth > innerWidth,
      // Nada flotante encima (el micrófono de la barra asoma por arriba de ella).
      tapada: [...document.querySelectorAll(".oi b, .oi small:not(:empty), .oi button")].some((e) => {
        const r = e.getBoundingClientRect(), m = caja(".bbar .bb-mic");
        return !!m && r.left < m.right && r.right > m.left && r.top < m.bottom && r.bottom > m.top;
      }),
      // Los dos botones se pueden tocar: en su centro no hay otra cosa.
      intocable: [...document.querySelectorAll(".oi button")].some((e) => {
        const r = e.getBoundingClientRect();
        return !e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
      }),
      arriba: c.top,
    };
  });

  // «No, gracias»: se va y no vuelve al recargar.
  {
    const { p, antes } = await abrir(`${suyo}-${suyo.toUpperCase()}`);
    res.antes = antes;
    await p.waitForSelector(".oi");
    res.texto = await p.locator(".oi").innerText();
    res.lang = await p.getAttribute(".oi", "lang");
    const con = await huecos(p);
    await p.screenshot({ path: `${carpeta}/${suyo}-${ancho}-linea.png` });
    await p.locator(".oi-botones button").nth(1).click();
    res.trasNo = await lineas(p);
    const sin = await huecos(p).catch(() => null);
    res.sitio = { ...con, movido: sin ? null : await p.evaluate(() => document.querySelector("#content").getBoundingClientRect().top) };
    res.sitio.movido = Math.abs(res.sitio.movido - con.arriba);
    await p.screenshot({ path: `${carpeta}/${suyo}-${ancho}-despues.png` });
    await p.reload();
    await listo(p);
    res.trasRecargar = await lineas(p);
    await p.context().close();
  }
  // Otro idioma o el mismo: nada.
  for (const [clave, locale] of [["frances", "fr-FR"], ["mismo", `${app}-${app.toUpperCase()}`]]) {
    const { p } = await abrir(locale);
    res[clave] = await lineas(p);
    await p.context().close();
  }
  // Con la bienvenida abierta no sale; al cerrarla, sí.
  {
    const { p } = await abrir(`${suyo}-${suyo.toUpperCase()}`);
    await p.goto(`${base}?bienvenida`);
    await listo(p);
    await p.waitForSelector(".bv");
    const abierta = await lineas(p);
    await p.evaluate(() => window.SBBV.cerrar());
    await p.waitForTimeout(300);
    res.bienvenida = [abierta, await lineas(p)];
    await p.context().close();
  }
  // «Cambiar»: si falla se dice y sigue; si va, la app queda en ese idioma y no vuelve.
  {
    const { p } = await abrir(`${suyo}-${suyo.toUpperCase()}`);
    await p.waitForSelector(".oi");
    await p.route("**/api/idioma", (r) => r.fulfill({ status: 409, contentType: "application/json", body: "{}" }));
    await p.locator(".oi-botones button").first().click();
    await p.waitForSelector(".oi-fallo:not(:empty)");
    res.fallo = await p.locator(".oi-fallo").innerText();
    await quitar(p, "**/api/idioma");
    await Promise.all([p.waitForEvent("load"), p.locator(".oi-botones button").first().click()]);
    await listo(p);
    res.trasCambiar = { lang: await p.getAttribute("html", "lang"), lineas: await lineas(p) };
    await p.screenshot({ path: `${carpeta}/${suyo}-${ancho}-cambiada.png` });
    await p.context().close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
