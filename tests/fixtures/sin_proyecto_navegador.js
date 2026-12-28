// Conversación sin proyecto: se elige en «Ver más», sobre la caja; su texto y el envío.
// Uso: node sin_proyecto_navegador.js <ruta de playwright> <url> <carpeta de capturas>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, pregunta = "hola", espera = ""] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  const errores = [];
  p.on("pageerror", (e) => errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector('[data-view="chat"]:visible', { timeout: 10000 });
  await p.locator('[data-view="chat"]:visible').first().click();
  await p.locator("button:visible", { hasText: /^Nueva$/ }).first().click();
  await p.waitForSelector(".c-empresas .chip");
  const out = { chips: await p.locator(".c-empresas .chip").allTextContents() };
  await p.locator(".c-proy-mas").click();
  out.enVerMas = await p.locator(".c-proy-menu button").allTextContents();
  await p.locator(".c-proy-menu button", { hasText: "Sin proyecto" }).click();
  out.marcados = await p.locator('.c-empresas .chip[aria-pressed="true"]').allTextContents();
  out.texto = await p.locator(".empty:visible").first().textContent();
  await p.screenshot({ path: `${carpeta}/sin-proyecto-nueva.png` });
  await p.fill(".c-componer textarea", pregunta);
  const peticion = p.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/sesiones"));
  await p.locator(".c-componer textarea").press("Control+Enter").catch(() => null);
  const enviado = await Promise.race([peticion, new Promise((r) => setTimeout(r, 1500, null))]);
  if (!enviado) await p.locator('.c-componer button[type="submit"], .c-componer .c-enviar').first().click();
  out.cuerpo = (enviado || (await peticion)).postDataJSON();
  await p.waitForSelector(".turno", { timeout: 10000 });
  if (espera) await p.waitForFunction((t) => document.querySelector(".turno").innerText.includes(t), espera, { timeout: 45000 });
  await p.waitForTimeout(700);
  out.hilo = await p.locator(".turno").first().innerText();
  await p.screenshot({ path: `${carpeta}/sin-proyecto-hilo.png` });
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
