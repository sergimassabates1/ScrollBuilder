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
  // La hoja vieja relee lo guardado (con «Probar») sin soltar lo que tenía a medias; luego guarda otra cosa.
  await vieja.click('.in-hoja .in-acts button:text-is("Probar")');
  await vieja.waitForFunction(() => /tienes que dar tu sí|No conecta/.test((document.querySelector(".in-res") || {}).textContent || ""));
  const casillaDespues = await casilla.isChecked();
  await vieja.fill(".in-tope", "17");
  await vieja.click(".in-guardar");
  await guardado(vieja);
  const trasGuardar = await dado(otra);
  await vieja.locator(".in-consiente").evaluate((e) => e.scrollIntoView({ block: "center" }));
  await vieja.screenshot({ path: `${carpeta}/consentimiento-hoja-vieja.png` });
  // Marcarla a propósito sí vale.
  await casilla.check();
  await vieja.click(".in-guardar");
  await guardado(vieja);
  const trasMarcar = await dado(otra);
  await b.close();
  console.log(JSON.stringify({ marcada, casillaDespues, trasGuardar, trasMarcar, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
