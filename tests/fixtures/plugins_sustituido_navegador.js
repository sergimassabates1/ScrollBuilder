// La pantalla de un plugin sigue abierta y en otro aparato se quita y se pone otro con su id.
// Uso: node plugins_sustituido_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], pedidas: [] };
  const entrar = async () => {
    const p = await (await b.newContext({ viewport: { width: 1280, height: 860 }, reducedMotion: "reduce" })).newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    return p;
  };
  const p = await entrar(), otro = await entrar();
  p.on("response", (r) => {
    const u = new URL(r.url());
    const m = /^\/api\/plugins\/notas\/(llamar|medios\/.+|marco)$/.exec(u.pathname);
    if (m) out.pedidas.push([m[1], r.status()]);
  });
  await p.evaluate(() => window.SBT.setView("p-notas"));
  const marco = p.frameLocator(".pl-abierto iframe");
  await marco.locator("#pedir").waitFor();

  // El otro aparato: quita A, pone B y le sube un fichero suyo.
  await otro.evaluate(async () => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const manda = async (ruta, cuerpo, tipo) => {
      const r = await fetch(ruta, { method: "POST", body: tipo ? cuerpo : JSON.stringify(cuerpo), headers: { "x-csrf": csrf, "content-type": tipo || "application/json" } });
      if (!r.ok) throw new Error(`${ruta} ${r.status} ${await r.text()}`);
      return r.json();
    };
    await manda("/api/plugins/quitar", { id: "notas" });
    const origen = "eva/notas";
    const visto = await manda("/api/plugins/mirar", { origen });
    await manda("/api/plugins/instalar", { origen, commit: visto.commit, permisos: visto.permisos.map((x) => x.id) });
    const sello = (await (await fetch("/api/plugins")).json()).plugins[0].sello;
    const png = Uint8Array.from(atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="), (c) => c.charCodeAt(0));
    await manda(`/api/plugins/notas/medios/de_b.png?sello=${sello}`, png, "image/png");
  });

  // Sin dar tiempo a que la lista se ponga al día sola: pide la pantalla de A.
  await marco.locator("#pedir").click();
  // Ha pulsado dentro, así que no se recarga sola: lo dice y la persona pulsa «Recargar».
  await p.locator(".pl-cambiado").waitFor({ timeout: 10000 });
  await p.locator('.pl-barra button:has-text("Recargar")').click();
  out.cargaElNuevo = await marco.locator("#soy-b").waitFor({ timeout: 10000 }).then(() => true, () => false);
  await p.screenshot({ path: `${carpeta}/sustituido.png` });

  // Otra pantalla con la lista ya vieja al abrir el plugin: el marco recibe 409 y aun así acaba en el nuevo.
  const tarde = await entrar();
  await otro.evaluate(async () => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const manda = async (ruta, cuerpo) => (await fetch(ruta, { method: "POST", body: JSON.stringify(cuerpo), headers: { "x-csrf": csrf, "content-type": "application/json" } })).json();
    await manda("/api/plugins/quitar", { id: "notas" });
    const origen = "eva/otras";
    const visto = await manda("/api/plugins/mirar", { origen });
    await manda("/api/plugins/instalar", { origen, commit: visto.commit, permisos: visto.permisos.map((x) => x.id) });
  });
  await tarde.evaluate(() => window.SBT.setView("p-notas"));
  out.listaVieja = await tarde.frameLocator(".pl-abierto iframe").locator("#soy-c").waitFor({ timeout: 10000 }).then(() => true, () => false);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
