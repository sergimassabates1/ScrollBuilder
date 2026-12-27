// Codex en la web: node codex_navegador.js <playwright> <url> <carpeta>. Última línea: JSON.
// 1) una respuesta parada a medias enseña «Seguir con Codex» y lo manda; 2) en Ajustes, en un tipo
// que tiene que entregar, Codex sale desactivado con su motivo y en Conversación se puede guardar.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = [process.argv[3], process.argv[4]];

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1280, height: 900 } });
  const errores = [];
  const out = { errores };
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="bandeja"]', { timeout: 10000 });

  await p.click('[data-view="chat"]');
  await p.getByText("A medias").first().click();
  const boton = p.getByRole("button", { name: /^Seguir con/ });
  await boton.waitFor({ timeout: 10000 });
  out.boton = await boton.innerText();
  await p.screenshot({ path: `${carpeta}/codex-seguir.png` });
  const enviado = p.waitForResponse((r) => r.url().includes("/api/sesiones/sq/mensajes"), { timeout: 15000 });
  await boton.click();
  await enviado;
  // Una conversación que ya va con Codex: la caja le nombra a él.
  await p.goto(base);
  await p.click('[data-view="chat"]');
  await p.getByText("Con Codex").first().click();
  const caja = p.getByRole("textbox", { name: "Mensaje" });
  await caja.waitFor({ timeout: 10000 });
  out.cajaAbierta = await caja.getAttribute("placeholder");
  await p.screenshot({ path: `${carpeta}/codex-caja.png` });

  // Eligió Codex pero contesta Claude: ni la caja ni el selector dicen «Codex».
  await p.goto(base);
  await p.click('[data-view="chat"]');
  await p.getByText("Contesta Claude").first().click();
  await caja.waitFor({ timeout: 10000 });
  out.cajaClaude = await caja.getAttribute("placeholder");
  out.selectorClaude = await p.locator(".c-opciones-t").innerText();
  await p.screenshot({ path: `${carpeta}/codex-contesta-claude.png` });
  await p.goto(base);
  await p.click('[data-view="chat"]');
  await p.getByText("En pausa").first().click();
  const pausa = p.getByText(/pide una pausa/);
  await pausa.waitFor({ timeout: 10000 });
  out.pausa = await pausa.innerText();
  await p.screenshot({ path: `${carpeta}/codex-pausa.png` });

  // El selector por proveedor: Codex es un grupo más en una conversación nueva.
  await p.goto(base);
  await p.click('[data-view="chat"]');
  await p.getByRole("button", { name: /Nueva/ }).first().click();
  out.cajaAntes = await caja.getAttribute("placeholder");
  await p.locator(".c-opciones summary").first().click();
  await p.locator(".c-concreto > summary").click();
  const grupo = p.locator(".c-prov", { has: p.locator("summary b", { hasText: /^Codex$/ }) });
  await grupo.waitFor({ timeout: 15000 });
  await grupo.locator("summary").click();
  await grupo.locator('[data-modelo="codex/default"]').click();
  out.elegido = await p.locator(".c-opciones-t").innerText();
  out.cajaElegido = await caja.getAttribute("placeholder");
  await p.screenshot({ path: `${carpeta}/codex-selector.png` });

  await p.goto(base);
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  await p.evaluate(() => { window.SBAJ.ir("modelos"); window.SBT.setView("ajustes"); });
  const opciones = (clave) => p.locator(`[data-clave="${clave}"] optgroup[label*="Codex"]`);
  await opciones("codigo-0").waitFor({ state: "attached" });
  out.motivo = await opciones("codigo-0").getAttribute("label");
  out.desactivado = await opciones("codigo-0").evaluate((g) => g.disabled);
  out.enConversacion = await opciones("conversacion-0").evaluate((g) => g.disabled);
  out.estado = await p.locator(".mo-nota", { hasText: /^Codex:/ }).innerText();
  await p.selectOption('[data-clave="conversacion-1"]', "codex/default");
  await p.waitForFunction(() => document.querySelector(".mo-pie [role=status]").textContent.startsWith("Guardado"));
  out.secundaria = await p.$eval('[data-clave="conversacion-1"]', (s) => s.value);
  await p.screenshot({ path: `${carpeta}/codex-ajustes.png`, fullPage: true });
  console.log(JSON.stringify(out));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
