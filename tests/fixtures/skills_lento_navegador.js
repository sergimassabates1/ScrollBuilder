// El menú «/» mientras Claude Code aún no ha dicho las skills del proyecto.
// Uso: node skills_lento_navegador.js <playwright> <url> <capturas> <fichero que lo suelta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, suelta] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [] };
  const p = await (await b.newContext({ viewport: { width: 1280, height: 860 } })).newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  // Con el cursor quieto en la barra lateral, esta se abre y tapa la lista: se sale de ella, como haría una persona.
  const abrirCharla = async () => {
    await p.locator('[data-view="chat"]:visible').first().click();
    await p.mouse.move(900, 400);
    await p.locator(".side:not(.abierta)").waitFor();
    await p.locator(".c-ses", { hasText: "Charla" }).click();
  };
  await abrirCharla();
  const ta = p.locator(".c-componer textarea"), nota = p.locator(".sk-nota");
  const nombres = async () => { await p.waitForTimeout(200); return p.locator(".sk-fila b").allInnerTexts(); };
  await ta.click();
  await ta.pressSequentially("/");
  await p.locator(".sk-fila").first().waitFor();
  out.antes = { filas: await nombres(), nota: await nota.innerText() };
  await p.screenshot({ path: `${carpeta}/skills-cargando.png` });
  await ta.pressSequentially("diseno"); // de las que hay, ninguna: no dice que no exista
  out.sinCoincidir = { filas: await nombres(), nota: await nota.innerText() };
  await ta.fill("/");
  await ta.press("ArrowDown");
  require("fs").writeFileSync(suelta, "");
  await p.waitForFunction(() => !/Buscando/.test(document.querySelector(".sk-menu").textContent));
  out.despues = { filas: await nombres(), nota: await nota.allInnerTexts(), elegida: await p.locator(".sk-fila.on b").innerText() };
  await p.screenshot({ path: `${carpeta}/skills-despues.png` });
  await ta.fill("/l");
  out.alSeguir = await nombres();
  // Solo la descripción de una de plugin dice «tus»: con la lista a medias, Enter no la pone.
  await ta.fill("/tus");
  await p.locator(".sk-fila").first().waitFor();
  await ta.press("Enter");
  await p.waitForFunction(() => document.querySelector(".c-componer textarea").value !== "/tus");
  out.trasEnter = await ta.inputValue();
  await ta.fill("");
  // Sin respuesta a la petición entera, lo que ya se veía se queda.
  await p.route((u) => u.pathname === "/api/skills" && !u.searchParams.has("ya"), (r) => r.abort());
  await p.reload();
  await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
  if (!(await ta.isVisible())) await abrirCharla();
  await ta.click();
  await ta.pressSequentially("/");
  await p.waitForFunction(() => document.querySelector(".sk-fila") && !/Buscando/.test(document.querySelector(".sk-menu").textContent));
  out.sinRed = { filas: await nombres(), nota: await nota.allInnerTexts() };
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
