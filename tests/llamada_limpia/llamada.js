// Una llamada entera contra una instalación ya en marcha (`instalar.py`), sin rutas inyectadas.
// Uso: node llamada.js <playwright> <url> <capturas> <gemini|qwen> <falsa|real> [voz.wav] [segundos]
// falsa: comprueba que sin la casilla no sale nada, pone una clave de mentira y espera al guion de la nube.
// real: la clave y la casilla ya las puso la persona; habla el WAV por el micro y cuelga a los `segundos`.
const { chromium } = require(process.argv[2]);
const [base, carpeta, modelo, modo, wav, segundos = "90"] = process.argv.slice(3);
const args = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"];
if (wav) args.push(`--use-file-for-fake-audio-capture=${wav}%noloop`);

(async () => {
  const b = await chromium.launch({ args });
  const c = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const p = await c.newPage();
  const errores = [], audios = [], fuera = [];
  const foto = (n) => p.screenshot({ path: `${carpeta}/${modelo}-${modo}-${n}.png` });
  const propio = base.replace(/^http/, "ws");
  p.on("pageerror", (e) => errores.push(String(e)));
  // Solo el sitio: la dirección de Google lleva el permiso de un solo uso.
  p.on("websocket", (w) => { if (!w.url().startsWith(propio)) fuera.push(new URL(w.url()).host); });
  p.on("response", async (r) => { if (r.url().includes("/api/llamada/live/audio")) audios.push(await r.json().catch(() => null)); });
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForFunction(() => window.SBLLAMADA && window.SBLLLIVE && window.SBLLLIVE.llamar);
  await p.evaluate((m) => localStorage.setItem("sb.llamada.modelo", m), modelo);
  const api = (ruta, op) => p.evaluate(([r, o]) => window.BandejaExt.api(r, o), [ruta, op]);
  const res = { modelo, modo };
  const llamar = async () => {
    await p.evaluate(() => window.SBT.setView("cartas"));
    await p.waitForSelector(".cj-vista .ll-llamar");
    await p.click(".cj-vista .ll-llamar");
  };
  if (modo === "falsa") {
    await api(`/api/integraciones/${modelo}`, { metodo: "POST", cuerpo: { clave: "clave-de-prueba-4321" } });
    await llamar();
    await p.waitForFunction(() => /tienes que dar tu sí/.test(document.body.innerText));
    await foto("0-sin-si");
    res.sinSi = await p.locator(".ll-live").innerText();
    await p.evaluate(() => window.SBLLLIVE.cerrar());
    await p.keyboard.press("Escape");
    await p.evaluate(() => window.SBT.setView("integraciones"));
    await p.click(`.in-card[data-id="${modelo}"]`);
    const casilla = p.locator(".in-consiente input");
    res.marcadaDeSerie = await casilla.isChecked();
    await casilla.check();
    await p.click(".in-guardar");
    await p.waitForFunction(() => /Guardado/.test((document.querySelector(".in-res") || {}).textContent || ""));
    await p.locator(".in-consiente").evaluate((e) => e.scrollIntoView({ block: "center" }));
    await foto("1-casilla");
    await p.keyboard.press("Escape");
  }
  await llamar();
  await p.waitForSelector('.ll-panel.ll-live[data-estado="escuchando"], .ll-panel.ll-live[data-estado="hablando"]', { timeout: 30000 });
  await p.evaluate(() => window.SBLLLIVE.ponerModo("completa"));
  await foto("2-conectada");
  if (modo === "falsa") await p.waitForFunction(() => [...document.querySelectorAll(".ll-live-linea")].some((x) => x.textContent.includes("Listo.")), null, { timeout: 60000 });
  else await p.waitForTimeout(Number(segundos) * 1000);
  await foto("3-en-directo");
  res.transcripcion = await p.$$eval(".ll-live-linea", (l) => l.map((x) => x.innerText.replace(/\s+/g, " ")));
  await p.evaluate(() => window.SBLLAMADA.colgar());
  await p.waitForSelector(".ll-live-guardada", { timeout: 20000 });
  await foto("4-colgada");
  await p.waitForTimeout(1500);
  await p.evaluate(() => window.SBLLLIVE.cerrar());
  await p.keyboard.press("Escape");
  await p.evaluate(() => window.SBT.setView("reunion"));
  await p.getByRole("tab", { name: "Llamadas" }).click();
  await p.locator('[data-registro="llamadas"] .rn-filas button').first().click();
  await p.getByRole("heading", { name: "Conversación" }).waitFor();
  res.registro = await p.locator('[data-registro="llamadas"] .rn-det').innerText();
  await foto("5-registro");
  // Lo encargado: su tarea en el tablero y su conversación en la lista de chats.
  for (const [vista, clave] of [["tasks", "tablero"], ["chats", "conversaciones"]]) {
    await p.evaluate((v) => window.SBT.setView(v), vista);
    await p.waitForTimeout(1500);
    res[clave] = (await p.evaluate(() => document.body.innerText)).split("\n").filter((l) => /portada/i.test(l));
    await foto(clave);
  }
  await b.close();
  console.log(JSON.stringify({ ...res, audios, fuera, errores }, null, 1));
})().catch((e) => { console.error(e); process.exit(1); });
