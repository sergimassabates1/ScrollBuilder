// «Crear logo y marca»: la página en grande con otra pieza en marcha, repintar sin volver a pedirla, lo que falla
// sin desbordar la pantalla y «Crear» cuando no llega o se pierde la respuesta.
// Uso: node marca_vuelta_navegador.js <playwright> <url> <carpeta de capturas> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar } = require("./rutas");
const [base, carpeta, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  // A 390, con ratón: es donde la consulta periódica lleva el foco a la caja.
  const dedo = ancho === "375";
  const contexto = await b.newContext({ viewport: { width: Number(ancho), height: { 390: 844, 375: 667 }[ancho] }, hasTouch: dedo, isMobile: dedo });
  const p = await contexto.newPage();
  p.setDefaultTimeout(20000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const out = { errores };
  await p.addInitScript(() => { if (window === top) localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]");
  await p.locator('[data-view="chat"]:visible').first().click();
  await p.locator("button:visible", { hasText: /^Nueva( conversación)?$/ }).first().click();
  await p.click(".c-proy-nuevo");
  await p.fill(".pn-texto", "Taller Norte, bicis");
  await p.click(".pn-enviar");
  await p.waitForSelector('.pn[data-paso="2"]');
  await p.click(".pn-crear");
  await p.click('[data-f="seguir"]');
  await p.waitForSelector('.pn[data-paso="4"] .pn-web iframe[style]');

  // La página en grande, con el logo aún en marcha: la consulta periódica no se lleva el foco.
  await p.locator(".pn-web button").focus();
  await p.keyboard.press("Enter");
  await p.waitForSelector(".vis-full");
  await p.waitForTimeout(3500);
  await p.keyboard.type("hola");
  out.visor = await p.evaluate(() => [!!document.activeElement.closest(".vis-full"), document.querySelector(".pn-texto").value]);
  await p.keyboard.press("Escape");
  await p.waitForSelector(".vis-full", { state: "detached" });

  // Repintar no vuelve a pedir la página.
  await p.waitForTimeout(500);
  let pedidas = 0;
  const contar = (r) => { if (r.url().includes("/api/proyecto-nuevo/web")) pedidas += 1; };
  p.on("request", contar);
  await p.click(".pn-ideas");
  await p.locator(".pn-propuesto").first().click();
  await p.waitForSelector('.pn-propuesto[aria-pressed="true"]');
  await p.click(".pn-ideas");
  await p.waitForTimeout(500);
  out.pedidas = pedidas;
  p.off("request", contar);

  // Con las tres piezas falladas y el motivo más largo, cabe y hay un solo «Reintentar».
  const visto = await p.evaluate(() => fetch("/api/proyecto-nuevo").then((r) => r.json()));
  const marca = visto.borrador.marca;
  const tres = ["colores", "logo", "web"].map((id) => ({ id, estado: "fallo", motivo: "sin_sesion" }));
  let falsa;
  await p.route("**/api/proyecto-nuevo", (r) => r.fulfill({ json: { ...visto, borrador: { ...visto.borrador, marca: { ...marca, ...falsa } } } }));
  const medir = async (paso, cambios) => {
    falsa = cambios;
    await p.reload();
    await p.waitForSelector(`.pn[data-paso="${paso}"]`);
    await p.waitForTimeout(700);
    await p.screenshot({ path: `${carpeta}/vuelta-${ancho}-${paso}-fallan.png` });
    return p.evaluate(() => {
      const c = document.querySelector(".pn-cuerpo"), bajo = document.querySelector(".pn-bajo").getBoundingClientRect();
      return {
        desborda: c.scrollHeight - c.clientHeight,
        fuera: bajo.bottom > innerHeight,
        reintentar: [...document.querySelectorAll(".pn button")].filter((x) => x.getBoundingClientRect().width && x.textContent.startsWith("Reintentar")).length,
        dicho: [...document.querySelectorAll(".pn-error, .pn-motivo")].map((x) => x.textContent),
      };
    });
  };
  out.paso4 = await medir(4, { piezas: tres, seguida: true, web: marca.web });
  out.paso3 = await medir(3, { piezas: tres, seguida: false, web: null });
  await quitar(p, "**/api/proyecto-nuevo");
  await p.reload();
  await p.waitForSelector('.pn[data-paso="4"]');

  // «Crear» no llega: el aviso se queda aunque las consultas sí lleguen.
  // Una sola ruta para todo: quitarla (`times`) a la vez que la app vuelve a preguntar pierde esa petición.
  let crear = "no llega";
  await p.route("**/api/proyecto-nuevo/crear", async (r) => {
    if (crear === "bien") return r.continue();
    if (crear === "se pierde") { crear = "bien"; await r.fetch(); }
    return r.abort();
  });
  await p.click(".pn-crear");
  await p.waitForSelector(".pn-error");
  await p.waitForTimeout(3500);
  out.sigue = await p.locator(".pn-error").count();

  // Se hace pero la respuesta se pierde, ya sin nada en marcha (no hay consulta periódica que lo arregle): se
  // vuelve a cargar y se lleva a lo creado, sin recargar la página.
  await p.waitForSelector(".pn-firma img", { timeout: 40000 });
  crear = "se pierde";
  await p.click(".pn-crear");
  out.creado = await p.waitForSelector(".pn", { state: "detached", timeout: 15000 }).then(() => true, () => false);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
