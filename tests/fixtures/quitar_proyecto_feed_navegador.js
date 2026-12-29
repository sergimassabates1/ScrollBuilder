// Quitar un proyecto en Ajustes saca su pregunta del Feed sin recargar, en esta pestaña y en otra; al recuperarlo, vuelve.
// Uso: node quitar_proyecto_feed_navegador.js <playwright> <url> <carpeta> <usuario> <ancho>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, usuario, ancho] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 760;
  const res = { errores: [], cargas: 0 };
  const entrar = async () => {
    const ctx = await b.newContext({ serviceWorkers: "block", viewport: { width: Number(ancho), height: 844 }, hasTouch: movil, isMobile: movil });
    const p = await ctx.newPage();
    p.setDefaultTimeout(30000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', usuario);
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    p.on("load", () => res.cargas++); // desde aquí, ninguna
    return p;
  };
  const esta = await entrar(), otra = await entrar();
  const ver = (p, v) => p.evaluate((x) => window.SBT.setView(x), v);
  const carta = (p) => p.locator(".cj-post", { hasText: "¿Seguimos con otro?" });
  const texto = async (p) => (await carta(p).innerText()).replace(/\s+/g, " ");
  // Los segundos desde `desde` hasta que la carta está como se pide.
  const tarda = async (p, state, desde) => { await carta(p).waitFor({ state }); return (Date.now() - desde) / 1000; };
  const foto = (p, nombre) => p.screenshot({ path: `${carpeta}/feed-${nombre}-${ancho}.png` });

  await carta(otra).waitFor();
  res.antes = await texto(otra);
  await foto(esta, "antes");

  await ver(esta, "ajustes");
  await esta.click('.pp [data-proyecto="otro"]');
  await esta.click(".pp .pp-quitar");
  let desde = Date.now();
  await esta.click(".pp .pp-quitar-si");
  const enOtra = tarda(otra, "detached", desde);
  await esta.waitForSelector(".pp .pp-hecho");
  await ver(esta, "cartas");
  res.quitarEsta = await tarda(esta, "detached", desde);
  res.quitarOtra = await enOtra;
  await foto(esta, "quitado");
  await foto(otra, "quitado-otra");

  await ver(esta, "ajustes");
  await esta.waitForSelector(".pp .pp-hecho button");
  desde = Date.now();
  await esta.click(".pp .pp-hecho button");
  const vuelveOtra = tarda(otra, "attached", desde);
  await ver(esta, "cartas");
  res.volverEsta = await tarda(esta, "attached", desde);
  res.volverOtra = await vuelveOtra;
  res.despues = [await texto(esta), await texto(otra)];
  await foto(esta, "recuperado");
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e.stack); process.exit(1); });
