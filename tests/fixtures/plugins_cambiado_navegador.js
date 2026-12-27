// Se reinstala Caza Competidores desde otro aparato con su pantalla abierta.
// Uso: node plugins_cambiado_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const entrar = async (ancho) => {
    const p = await (await b.newContext({ viewport: { width: ancho, height: 844 }, reducedMotion: "reduce" })).newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    return p;
  };
  const abrir = async (p) => {
    let marcos = 0;
    p.on("request", (r) => { if (new URL(r.url()).pathname === "/api/plugins/competidores/marco") marcos++; });
    await p.evaluate(() => window.SBT.setView("p-competidores"));
    const f = p.frameLocator(".pl-abierto iframe");
    await f.locator("#f-que:enabled").waitFor();
    return { p, f, marcos: () => marcos };
  };
  const escribe = await abrir(await entrar(1280)), movil = await abrir(await entrar(390)), mira = await abrir(await entrar(1280));
  const otro = await entrar(1280);
  await otro.evaluate(async () => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const manda = async (ruta, cuerpo) => (await fetch(ruta, { method: "POST", body: JSON.stringify(cuerpo), headers: { "x-csrf": csrf, "content-type": "application/json" } })).json();
    const origen = "incluido:competidores";
    const visto = await manda("/api/plugins/mirar", { origen });
    await manda("/api/plugins/instalar", { origen, permisos: visto.permisos.map((x) => x.id) });
  });
  // Dos escriben sin haberse enterado; el tercero solo mira.
  for (const x of [escribe, movil]) await x.f.locator("#f-que").pressSequentially("Recordatorios de cita");
  for (const x of [escribe, movil]) await x.f.locator("#estado").filter({ hasText: "No se ha guardado" }).waitFor({ timeout: 8000 }).catch(() => null);
  await mira.p.evaluate(() => window.dispatchEvent(new Event("focus")));
  // Más que la vuelta de `datos.entregas` (8 s): si algo recargara en bucle o borrara lo escrito, se vería.
  await mira.p.waitForTimeout(10000);
  const lee = async (x) => ({
    escrito: await x.f.locator("#f-que").inputValue({ timeout: 3000 }).catch(() => null),
    dice: await x.f.locator("#estado").textContent({ timeout: 3000 }).catch(() => null),
    aviso: await x.p.locator(".pl-cambiado").isVisible(),
    marcos: x.marcos(),
  });
  out.escribe = await lee(escribe);
  out.movil = await lee(movil);
  out.mira = await lee(mira);
  await escribe.p.screenshot({ path: `${carpeta}/cambiado-1280.png` });
  await movil.p.screenshot({ path: `${carpeta}/cambiado-390.png` });
  out.desborda = await movil.p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
  await escribe.p.locator('.pl-barra button:has-text("Recargar")').click();
  await escribe.f.locator("#f-que:enabled").waitFor();
  await escribe.f.locator("#f-que").fill("Otra cosa");
  await escribe.p.waitForTimeout(1200);
  out.trasRecargar = await lee(escribe);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
