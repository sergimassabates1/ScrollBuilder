// El chat de debajo de un plugin: una actualización lo conserva; otro plugin con su id empieza vacío.
// Uso: node plugins_cambio_chat_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch(), out = { errores: [] };
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  const sesiones = () => p.evaluate(async () => (await (await fetch("/api/sesiones")).json()).length);
  // Como lo dejó la versión anterior: apuntado solo por el id.
  await p.evaluate(() => {
    localStorage.setItem("sb-acoplado-mio/uno", JSON.stringify({ scope: "" }));
    localStorage.setItem("sb-acoplado-ido", JSON.stringify({ sesion: "x" }));
  });
  // `waitForFunction` con una función asíncrona da la promesa por buena aunque resuelva `false`: se lee desde Node.
  const unPlugin = async () => {
    let hay;
    for (let i = 0; i < 150; i += 1) {
      hay = await p.evaluate(async () => (await (await fetch("/api/plugins")).json()).plugins.length);
      if (hay === 1) return;
      await p.waitForTimeout(100);
    }
    throw new Error(`se esperaba 1 plugin y hay ${hay}`);
  };
  const abrir = async (texto) => {
    await p.reload();
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    await unPlugin();
    await p.evaluate(() => window.SBT.setView("p-mio"));
    await p.frameLocator(".pl-abierto iframe").getByText(texto).waitFor();
    await p.locator(".pl-ac-proy option").first().waitFor({ state: "attached" });
    await p.waitForTimeout(1500);
  };
  const cambia = (quitar, origen) => p.evaluate(async ([quitar, origen]) => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const manda = async (ruta, cuerpo) => {
      const r = await fetch(ruta, { method: "POST", body: JSON.stringify(cuerpo), headers: { "x-csrf": csrf, "content-type": "application/json" } });
      if (!r.ok) throw new Error(`${ruta} ${r.status} ${await r.text()}`);
      return r.json();
    };
    if (quitar) await manda("/api/plugins/quitar", { id: "mio" });
    const visto = await manda("/api/plugins/mirar", { origen });
    await manda("/api/plugins/instalar", { origen, commit: visto.commit, permisos: visto.permisos.map((x) => x.id) });
  }, [quitar, origen]);
  const chat = async () => ({ sigue: await p.locator(".pl-ac-estado").isVisible(), campo: await p.inputValue(".pl-ac-campo") });
  const manda = async (t) => {
    await p.fill(".pl-ac-campo", t);
    await p.click(".pl-ac-enviar");
    await p.locator(".pl-ac-estado[data-e=ok]").waitFor();
  };

  await abrir("Soy A");
  out.viejas = await p.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("sb-acoplado-")).map((k) => k.replace(/@[0-9a-f]{16}/, "@H")));
  await manda("para A");
  await cambia(false, "eva/a"); // actualización
  await abrir("Soy A2");
  out.actualizado = await chat();
  await cambia(true, "eva/b"); // otro plugin en el mismo id
  await abrir("Soy B");
  out.sustituto = await chat();
  await p.screenshot({ path: `${carpeta}/sustituto-390.png` });
  await manda("para B");
  out.sesiones = await sesiones();
  await cambia(true, "eva/a"); // vuelve el primero
  await abrir("Soy A2");
  out.vuelta = await chat();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
