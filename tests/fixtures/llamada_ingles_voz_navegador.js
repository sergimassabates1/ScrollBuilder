// La llamada en inglés toca dos cartas del Feed: responde una y descarta otra, confirmando de palabra. Apunta todo lo que se
// va pintando (los avisos duran poco). Uso: node … <playwright> <url> <carpeta> <ticket>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, ticket] = [process.argv[3], process.argv[4], process.argv[5]];

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const contexto = await b.newContext({ viewport: { width: 390, height: 844 }, permissions: ["microphone"] });
  const p = await contexto.newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(String(e)));
  await p.goto(base);
  await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]");
  if (await p.$("#login:not([hidden])")) {
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
  }
  await p.waitForFunction(() => window.SBLLAMADA && window.SBLLLIVE && window.SBLLLIVE.llamar && window.SBCARTAS);
  await p.evaluate(() => window.SBT.setView("cartas"));
  await p.waitForSelector(".cj-vista .ll-llamar");
  await p.route("**/api/llamada/live/token", (r) => r.fulfill({ json: { token: ticket, ws: "/api/llamada/live/falso", modelo: "falso-live", usuario: { nombre: "The user", tipo: "usuario" } } }));
  // Todo lo que se va pintando: el aviso sobre la carta, su pie («Sent: …») y lo demás.
  await p.evaluate(() => {
    window.__avisos = [];
    const apuntar = (n) => {
      const t = String((n.nodeType === 3 ? n.data : n.innerText) || "").trim();
      if (t) window.__avisos.push(t);
    };
    new MutationObserver((ms) => ms.forEach((m) => (m.type === "characterData" ? apuntar(m.target) : m.addedNodes.forEach(apuntar))))
      .observe(document.body, { childList: true, subtree: true, characterData: true });
  });
  await p.click(".cj-vista .ll-llamar");
  const visto = async (trozo, nombre) => {
    await p.waitForFunction((t) => window.__avisos.some((a) => a.includes(t)), trozo, { timeout: 30000 });
    await p.screenshot({ path: `${carpeta}/ingles-${nombre}.png` });
  };
  await visto("Should I?", "voz-pregunta");
  await visto("Answered", "voz-respondida");
  await visto("Dismiss it without answering?", "voz-descartar");
  await visto("Dismissed", "voz-descartada");
  // A pantalla completa, la carta que queda dice cómo contestarla de palabra.
  await p.evaluate(() => window.SBLLLIVE.ponerModo("completa"));
  await visto("Say it out loud", "voz-completa");
  const avisos = await p.evaluate(() => window.__avisos);
  await b.close();
  console.log(JSON.stringify({ avisos, errores }));
})().catch((e) => { console.error(e); process.exit(1); });
