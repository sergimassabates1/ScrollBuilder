// Integraciones abierta en una pestaña mientras el sí se quita en otra: guardar en la primera, sin
// tocar la casilla, no lo devuelve. Uso: node … <ruta de playwright> <url> <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const contexto = await b.newContext({ viewport: { width: 390, height: 1100 } });
  const errores = [];
  const entrar = async () => {
    const p = await contexto.newPage();
    p.on("pageerror", (e) => errores.push(String(e)));
    await p.goto(base);
    await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
    if (await p.$("#login:not([hidden])")) {
      await p.fill('input[name="usuario"]', "ana");
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
    }
    await p.waitForSelector("html[data-sb-listo]");
    return p;
  };
  const integrar = (p, cuerpo) => p.evaluate((c) => window.BandejaExt.api("/api/integraciones/gemini", { metodo: "POST", cuerpo: c }), cuerpo);
  const dado = (p) => p.evaluate(async () => (await window.BandejaExt.api("/api/integraciones")).proveedores.find((x) => x.id === "gemini").consentimiento.dado);
  const guardado = (p) => p.waitForFunction(() => /Guardado|No hay nada/.test((document.querySelector(".in-res") || {}).textContent || ""));

  const vieja = await entrar();
  await integrar(vieja, { clave: "clave-de-prueba-4321", consentimiento: true });
  await vieja.evaluate(() => window.SBT.setView("integraciones"));
  await vieja.click('.in-card[data-id="gemini"]');
  const casilla = vieja.locator(".in-consiente input");
  const marcada = await casilla.isChecked();
  const otra = await entrar();
  await integrar(otra, { consentimiento: false });
  // Primer guardar: la hoja aún cree que el sí está dado. Segundo: ya releyó que no.
  await vieja.click(".in-guardar");
  await guardado(vieja);
  const trasGuardar = await dado(otra);
  await vieja.fill(".in-tope", "17");
  await vieja.click(".in-guardar");
  await vieja.waitForFunction(() => /Guardado/.test((document.querySelector(".in-res") || {}).textContent || ""));
  const trasOtroGuardar = await dado(otra);
  const casillaDespues = await casilla.isChecked();
  await vieja.locator(".in-consiente").evaluate((e) => e.scrollIntoView({ block: "center" }));
  await vieja.screenshot({ path: `${carpeta}/consentimiento-hoja-vieja.png` });
  // Marcarla a propósito sí vale.
  await casilla.check();
  await vieja.click(".in-guardar");
  await vieja.waitForFunction(() => /Guardado/.test((document.querySelector(".in-res") || {}).textContent || ""));
  const trasMarcar = await dado(otra);
  await b.close();
  console.log(JSON.stringify({ marcada, trasGuardar, trasOtroGuardar, casillaDespues, trasMarcar, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
