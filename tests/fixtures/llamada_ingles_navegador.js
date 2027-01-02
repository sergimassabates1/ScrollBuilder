// La llamada con la app en inglés: recoge el texto que enseña cada pantalla y la captura.
// Uso: node llamada_ingles_navegador.js <playwright> <url> <carpeta> <ticket>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ticket] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const contexto = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const p = await contexto.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(String(e)));
  const pantallas = {};
  // Lo que se lee: el texto visible y los rótulos (title, aria-label, placeholder) de lo visible.
  async function mirar(nombre) {
    pantallas[nombre] = await p.evaluate(() => {
      const rotulos = [...document.querySelectorAll("[title], [aria-label], [placeholder], option")]
        .filter((e) => (e.closest("select") || e).getClientRects().length)
        .flatMap((e) => [e.getAttribute("title"), e.getAttribute("aria-label"), e.getAttribute("placeholder"), e.tagName === "OPTION" ? e.textContent : null])
        .filter(Boolean);
      return [document.body.innerText, ...rotulos].join("\n");
    });
    await p.screenshot({ path: `${carpeta}/ingles-${nombre}.png` });
  }
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForFunction(() => window.SBLLAMADA && window.SBLLLIVE && window.SBLLLIVE.llamar);
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.waitForFunction(() => document.querySelectorAll(".cj-vista select.ll-modelo option").length === 3);
  await mirar("feed");
  await p.click(".cj-menu-cab .cj-menu-b");
  await p.waitForSelector(".cj-menu-voz select.ll-modelo");
  await mirar("selector");
  await p.click(".cj-menu-cab .cj-menu-b");
  // Sin clave guardada, el núcleo responde que falta.
  await p.click(".cj-vista .ll-llamar");
  await p.getByText("To call, add").waitFor();
  await mirar("aviso-sin-clave");
  // Desde aquí el token es un ticket de la voz de prueba.
  await p.route("**/api/llamada/live/token", (r) => r.fulfill({ json: { token: ticket, ws: "/api/llamada/live/falso", modelo: "falso-live", usuario: { nombre: "Ana", tipo: "usuario" } } }));
  await p.click(".cj-vista .ll-llamar");
  await p.waitForSelector('.ll-panel.ll-live[data-estado="escuchando"]');
  await mirar("flotante");
  await p.evaluate(() => window.SBLLLIVE.ponerModo("completa"));
  await p.waitForSelector(".ll-live-encargo", { timeout: 20000 });
  await p.waitForFunction(() => document.querySelectorAll(".ll-live-linea").length >= 2);
  await mirar("llamada");
  await p.evaluate(() => window.SBLLAMADA.colgar());
  await p.waitForSelector(".ll-live-guardada");
  await mirar("llamada-terminada");
  await p.evaluate(() => window.SBLLLIVE.cerrar());
  await p.evaluate(() => window.SBT.setView("integraciones"));
  await p.getByText("Call voice (Gemini Live)").first().waitFor();
  await mirar("integraciones");
  // La ficha de cada proveedor de voz: sus pasos y la casilla del sí.
  for (const nombre of ["gemini", "qwen", "openrouter-voz"]) {
    await p.evaluate(() => window.SBT.setView("chat"));
    await p.evaluate(() => window.SBT.setView("integraciones"));
    await p.locator(`.in-card[data-id="${nombre}"]`).click();
    await p.waitForTimeout(600);
    await mirar(`clave-${nombre}`);
    await p.keyboard.press("Escape");
  }
  await p.evaluate(() => window.SBT.setView("reunion"));
  await p.getByRole("tab", { name: "Calls" }).click();
  await p.locator('[data-registro="llamadas"] .rn-filas button').first().click();
  await p.locator('[data-registro="llamadas"] .rn-det').waitFor();
  await p.waitForTimeout(500);
  await mirar("registro");
  await p.goto(`${base}#llamadas-afinar`);
  await p.waitForSelector(".llv-item");
  await p.locator(".llv-item").first().click();
  await p.waitForTimeout(800);
  await mirar("afinar");
  await b.close();
  console.log(JSON.stringify({ pantallas, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
