// Cada estado de «Volver atrás» con respuestas fingidas: qué dice, cuánto ocupa y que los toques midan 44 px.
// Uso: node ajustes_versiones_estados_navegador.js <playwright> <url> <carpeta> <usuario> <ancho> <alto>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho, alto] = process.argv.slice(3);

const dia = (atras, h = 9, m = 15) => { const d = new Date(); d.setDate(d.getDate() - atras); d.setHours(h, m, 0, 0); return d; };
const ficha = (atras, id = "a".repeat(40), h, m) => ({ id, fecha: dia(atras, h, m).toISOString() });
const lista = (...atras) => atras.map((n, i) => ({ ...ficha(n, String(i).repeat(40)), tipo: "turno" }));
const datos = (cambios) => ({ versiones: lista(0, 1, 5), ayer: ficha(1), ayer_igual: false, vuelta: null, problema: null, web: false, copia: {}, aviso: "Vuelven textos, fotos y diseño. Lo apuntado en tu app y tus contraseñas se quedan como hoy. No tienes que hacer nada.", ...cambios });
const vuelta = (a, deshacer) => ({ a: ficha(a), deshacer: ficha(deshacer, "b".repeat(40), 18, 40) });
const ESTADOS = {
  antigua: datos({ ayer: ficha(4) }),
  vueltohoy: datos({ vuelta: vuelta(0, 0) }),
  // volvió a una de hoy y lo abre al día siguiente
  alDiaSiguiente: datos({ vuelta: vuelta(1, 1) }),
  vueltaDeOtroDia: datos({ vuelta: vuelta(3, 1), web: true }),
  cortada: datos({ vuelta: { a: null, deshacer: ficha(0) } }),
  quieto: datos({ ayer_igual: true }),
  quietoviejo: datos({ ayer_igual: true, ayer: ficha(4) }),
  soloHoy: datos({ ayer: null, versiones: lista(0, 0, 0) }),
  vacio: datos({ ayer: null, versiones: [] }),
  grande: datos({ problema: "Demasiado grande" }),
  copiamal: datos({ copia: { carpeta: "/carpeta/nube", error: "No pude escribir en la carpeta de la copia." } }),
  saltados: datos({}),
  ocupado: datos({}),
  noadmite: [404, { error: "sin_versiones" }],
  sinred: null,
};

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const errores = [], res = { estados: {} };
  for (const [nombre, d] of Object.entries(ESTADOS)) {
    const ctx = await b.newContext({ viewport: { width: Number(ancho), height: Number(alto) }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" });
    const p = await ctx.newPage();
    p.setDefaultTimeout(30000);
    p.on("pageerror", (e) => errores.push(`${nombre}: ${e.message}`));
    await p.route("**/api/proyectos/demo/versiones", (r) => (d === null ? r.abort() : Array.isArray(d) ? r.fulfill({ status: d[0], json: d[1] }) : r.fulfill({ json: d })));
    await p.route("**/api/proyectos/demo/versiones/volver", (r) => (nombre === "ocupado"
      ? r.fulfill({ status: 400, json: { detalle: "Hay una conversación trabajando en este proyecto. Espera a que acabe." } })
      : r.fulfill({ json: { ...d, hecho: { cambiados: 1, borrados: 0, saltados: ["fotos/logo.png", "notas.txt", "a", "b"] } } })));
    await p.goto(base);
    await p.fill('input[name="usuario"]', usuario);
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("[data-view]", { state: "attached" });
    // hasta que la app diga que está lista: con el equipo cargado (la batería entera) tarda bastante más
  await p.waitForSelector("html[data-sb-listo]");
    await p.evaluate(() => window.SBN.irAAjustes("versiones"));
    const bloque = '.pp [data-bloque="versiones"]';
    await p.waitForSelector(`${bloque} .pp-vv-estado`);
    if (nombre === "saltados" || nombre === "ocupado") {
      await p.click(`${bloque} .pp-vv-volver`);
      await p.waitForSelector(`${bloque} .aj-aviso`);
    }
    await p.waitForTimeout(400);
    await p.locator(bloque).scrollIntoViewIfNeeded();
    res.estados[nombre] = await p.evaluate((s) => {
      const n = document.querySelector(s);
      return {
        texto: n.textContent.replace(/\s+/g, " "),
        botones: [...n.querySelectorAll("button")].map((x) => x.textContent),
        toques: [...n.querySelectorAll("button")].map((x) => Math.round(x.getBoundingClientRect().height)),
        alto: Math.round(n.getBoundingClientRect().height),
        desborda: document.documentElement.scrollWidth > window.innerWidth,
      };
    }, bloque);
    await p.screenshot({ path: `${carpeta}/estado-${nombre}-${ancho}.png` });
    await ctx.close();
  }
  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
