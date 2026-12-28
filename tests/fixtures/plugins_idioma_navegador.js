// Abre la pantalla de cada plugin incluido, la usa y devuelve lo que se lee (ADR-045).
// Uso: node plugins_idioma_navegador.js <playwright> <url> <capturas> <idioma> <reloj ISO>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma, reloj] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const contexto = await b.newContext({ viewport: { width: 1280, height: 800 }, timezoneId: "UTC" });
  // La fecha del navegador (marcos de los plugins incluidos) no se mueve; los temporizadores, sí.
  await contexto.clock.setFixedTime(reloj);
  const p = await contexto.newPage();
  p.setDefaultTimeout(15000);
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  const vistas = {};
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("[data-view]", { state: "attached" });
  await p.waitForTimeout(1200);
  await p.evaluate(() => document.querySelectorAll(".bv").forEach((e) => e.remove()));

  const marco = p.frameLocator(".pl-abierto iframe");
  const leer = async (nombre) => {
    await p.waitForTimeout(500);
    vistas[nombre] = await marco.locator("body").evaluate((body) => {
      const out = new Set();
      const visible = (el) => el && el.checkVisibility && el.checkVisibility({ visibilityProperty: true });
      const w = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const t = n.textContent.trim();
        if (t && visible(n.parentElement) && !n.parentElement.closest("script,style")) out.add(t);
      }
      for (const el of body.querySelectorAll("[aria-label],[title],[placeholder]")) {
        if (!visible(el)) continue;
        for (const a of ["aria-label", "title", "placeholder"]) if (el.getAttribute(a)) out.add(el.getAttribute(a));
      }
      return [...out];
    });
    await p.screenshot({ path: `${carpeta}/plugin-${idioma}-${nombre}.png` });
  };
  const abrir = async (id, listo) => {
    await p.evaluate((v) => window.SBT.setView(v), `p-${id}`);
    await marco.locator(listo).first().waitFor();
  };
  const pulsar = async (css) => { await marco.locator(css).first().click(); };

  await abrir("competidores", "#tabs button");
  const n = await marco.locator("#tabs button").count();
  for (let i = 0; i < n; i++) { await marco.locator("#tabs button").nth(i).click(); await leer(`competidores-${i}`); }

  await abrir("planifica-tu-semana", "#acciones li");
  await leer("planifica");

  await abrir("mi-negocio", "#nueva");
  await leer("negocio-hoy");
  await pulsar("#nueva");
  await leer("negocio-nueva");
  await marco.locator('[name="cliente"]').fill("Ana");
  await marco.locator('[name="hora"]').fill("17:00");
  await pulsar("#guardar");
  await leer("negocio-con-cita");
  await pulsar("#t-cli");
  await leer("negocio-clientes");

  // Lanza tu Marca: lo que se elige y se escribe aquí tiene que guardarse igual en los dos idiomas.
  await abrir("lanza-tu-marca", ".vacio button");
  await leer("lanza-vacio");
  await pulsar(".vacio button");
  await marco.locator('input[maxlength="40"]').fill("Demo");
  await marco.locator('input[maxlength="40"]').press("Enter");
  await marco.locator(".monta").waitFor();
  await leer("lanza-marca");
  // El mensaje, a mano: con él aparece el bloque de la voz.
  await marco.locator(".monta button").nth(1).click();
  await marco.locator(".ficha textarea, .ficha input").first().waitFor();
  await leer("lanza-mensaje");
  await marco.locator(".ficha input, .ficha textarea").nth(1).fill("Lema");
  await marco.locator(".ficha input, .ficha textarea").nth(1).blur();
  await marco.locator(".ficha header button").click();
  await marco.locator(".bloque").last().locator("button.enlace").first().click();
  await marco.locator(".ficha textarea").first().fill("uno\ndos");
  await marco.locator(".ficha textarea").first().blur();
  await leer("lanza-voz");
  await marco.locator(".ficha header button").click();
  await leer("lanza-marca-voz");
  const tabs = await marco.locator('.cab [role="tab"]').count();
  for (let i = 0; i < tabs; i++) {
    await marco.locator('.cab [role="tab"]').nth(i).click();
    await leer(`lanza-tab-${i}`);
  }
  await marco.locator('.cab [role="tab"]').first().click();
  // El foco de la semana y el del mes, y una publicación nueva marcada como lista.
  await marco.locator("#foco").fill("Foco");
  await marco.locator("#foco").press("Enter");
  await marco.locator(".nav .seg button[aria-pressed=\"false\"]").click();
  await marco.locator("#foco").fill("Foco2");
  await marco.locator("#foco").press("Enter");
  await leer("lanza-mes");
  await marco.locator(".dia").nth(6).dblclick();
  await marco.locator(".ficha").waitFor();
  await leer("lanza-publicacion");
  await marco.locator('.ficha select').last().selectOption({ index: 1 });
  await p.waitForTimeout(1500);

  console.log(JSON.stringify({ vistas, errores }));
  await b.close();
})().catch((e) => { console.error(e.stack); process.exit(1); });
