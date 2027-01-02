// De qué plugin es cada cosa: el espacio elegido antes de apuntarlo, los chats y su etiqueta.
// Uso: node plugins_origen_navegador.js <playwright> <url> <capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const p = await (await b.newContext({ viewport: { width: 1280, height: 800 }, reducedMotion: "reduce" })).newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  const lista = () => p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await lista();

  // Así quedaba el «sí» antes de apuntar el origen: solo el id.
  await p.evaluate(() => { localStorage.setItem("sb-espacio", "mio"); localStorage.removeItem("sb-espacio-origen"); });
  await p.reload();
  await lista();
  await p.waitForFunction(() => window.SBESP.activo);
  out.espacioDeAntes = await p.evaluate(() => ({ activo: window.SBESP.activo.id, origen: localStorage.getItem("sb-espacio-origen") }));

  const enviado = async (accion) => {
    const r = p.waitForResponse((x) => x.url().endsWith("/api/sesiones") && x.request().method() === "POST");
    await accion();
    return (await (await r).json()).session;
  };
  await p.evaluate(() => window.SBT.setView("chat"));
  await p.locator('button:text-is("Nueva")').first().click();
  const caja = p.locator(".c-hilo textarea, .composer textarea, textarea").last();
  await caja.fill("Hola desde la app");
  const uno = await enviado(() => p.locator('button[aria-label^="Enviar"], button:has-text("Enviar")').last().click());
  out.chatDeLaApp = uno.data.espacio_origen || null;
  await p.locator(".pl-esp").waitFor({ timeout: 5000 }).catch(() => null);
  out.etiquetaConElSuyo = await p.locator(".pl-esp").count();

  await p.evaluate(() => window.SBT.setView("p-mio"));
  // Al llegar los proyectos «Enviar» se apaga un segundo: un clic que pillara ese cambio se perdía.
  await p.locator(".pl-ac-proy option").first().waitFor({ state: "attached" });
  await p.fill(".pl-ac-campo", "Hola desde debajo del plugin");
  out.chatDeDebajo = (await enviado(() => p.click(".pl-ac-enviar"))).data.espacio_origen || null;

  // Otro plugin ocupa el id.
  await p.evaluate(async () => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const manda = async (ruta, cuerpo) => {
      const r = await fetch(ruta, { method: "POST", body: JSON.stringify(cuerpo), headers: { "x-csrf": csrf, "content-type": "application/json" } });
      if (!r.ok) throw new Error(`${ruta} ${r.status} ${await r.text()}`);
      return r.json();
    };
    await manda("/api/plugins/quitar", { id: "mio" });
    const visto = await manda("/api/plugins/mirar", { origen: "eva/b" });
    await manda("/api/plugins/instalar", { origen: "eva/b", commit: visto.commit, permisos: visto.permisos.map((x) => x.id) });
  });
  await p.reload();
  await lista();
  await p.evaluate(() => window.SBT.setView("chat"));
  await p.getByText("Hola desde la app").first().click();
  await p.locator(".c-hilo").getByText("Hola desde la app").first().waitFor();
  await p.waitForTimeout(1500); // la lista de plugins y la cabecera ya están puestas
  out.etiquetaConElSustituto = await p.locator(".pl-esp").count();
  out.espacioConElSustituto = await p.evaluate(() => (window.SBESP.activo || {}).id || null);
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
