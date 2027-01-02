// Ajustes › «Volver atrás» con clics de verdad: volver a ayer y a hoy, la lista, la copia y el buscador.
// Uso: node ajustes_versiones_navegador.js <playwright> <url> <carpeta> <usuario> <ancho> <alto>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho, alto] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const ctx = await b.newContext({ viewport: { width: Number(ancho), height: Number(alto) }, hasTouch: movil, isMobile: movil });
  const p = await ctx.newPage();
  p.setDefaultTimeout(30000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', usuario);
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  // hasta que la app diga que está lista: con el equipo cargado (la batería entera) tarda bastante más
  await p.waitForSelector("html[data-sb-listo]");
  await p.evaluate(() => window.SBN.irAAjustes("versiones"));
  const bloque = '.pp [data-bloque="versiones"]';
  await p.waitForSelector(`${bloque} .pp-vv-volver`);
  await p.waitForTimeout(600);
  const res = { medidas: {} };
  const ver = async (nombre) => {
    await p.locator(bloque).scrollIntoViewIfNeeded();
    res.medidas[nombre] = await p.evaluate((s) => {
      const n = document.querySelector(s);
      return {
        alto: Math.round(n.getBoundingClientRect().height),
        desborda: document.documentElement.scrollWidth > window.innerWidth,
        toques: [...n.querySelectorAll("button")].map((x) => Math.round(x.getBoundingClientRect().height)),
      };
    }, bloque);
    await p.screenshot({ path: `${carpeta}/${nombre}-${ancho}.png` });
    return (await p.textContent(bloque)).replace(/\s+/g, " ");
  };
  const volver = async (titulo) => {
    await p.click(`${bloque} .pp-vv-volver`);
    await p.waitForFunction(([s, t]) => document.querySelector(`${s} .pp-vv-estado`)?.textContent.startsWith(t), [bloque, titulo]);
  };

  res.normal = await ver("normal");
  await volver("Estás viendo");
  res.vuelto = await ver("vuelto");
  await volver("Tu proyecto");
  res.recuperado = await ver("recuperado");
  await volver("Estás viendo");
  res.otraVez = await ver("otra-vez");
  await volver("Tu proyecto");

  // desde la lista, a la más antigua: deshacer lleva a hoy
  await p.click(`${bloque} .pp-vv-fila:has-text("Ver versiones")`);
  await p.waitForSelector(".pp-hoja[open] button.pp-vv-fila");
  res.lista = (await p.textContent(".pp-hoja")).replace(/\s+/g, " ");
  await p.screenshot({ path: `${carpeta}/versiones-${ancho}.png` });
  await p.locator(".pp-hoja button.pp-vv-fila", { hasText: "Primera versión" }).click();
  await p.waitForFunction((s) => document.querySelector(`${s} .pp-vv-estado`)?.textContent.startsWith("Estás viendo la versión del"), bloque);
  res.vieja = await ver("vueltoviejo");
  await volver("Tu proyecto");

  // la copia: hasta el sí, no se manda nada
  await p.click(`${bloque} .pp-vv-fila:has-text("Copia en otra carpeta")`);
  await p.click('.pp-hoja button:has-text("Elegir carpeta")');
  await p.click('.pp-hoja button.pp-vv-fila:has-text("nube")');
  await p.click('.pp-hoja button:has-text("Usar esta")');
  res.confirma = (await p.textContent(".pp-hoja")).replace(/\s+/g, " ");
  await p.screenshot({ path: `${carpeta}/copiasi-${ancho}.png` });
  res.antesDelSi = (await p.textContent(bloque)).includes("No ›");
  await p.click('.pp-hoja button:has-text("Sí, copiar ahí")');
  await p.waitForSelector('.pp-hoja button:has-text("Dejar de copiar")');
  res.copiada = (await p.textContent(".pp-hoja")).replace(/\s+/g, " ");
  await p.click(".pp-hoja-x");
  res.trasCopia = await ver("copiapuesta");

  // «volver» en el buscador de «Más»
  await p.evaluate(() => window.SBT.setView("cartas"));
  if (movil) await p.locator('[data-act="mas"]:visible').first().click(); else await p.keyboard.press("Control+k");
  await p.fill("#mas-q", "volver");
  await p.click('.mas-fila[data-id="versiones"]');
  await p.waitForSelector(bloque);
  await p.waitForTimeout(800);
  res.desdeMas = await p.evaluate((s) => { const r = document.querySelector(s).getBoundingClientRect(); return r.top >= 0 && r.top < window.innerHeight; }, bloque);

  res.errores = errores;
  console.log(JSON.stringify(res));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
