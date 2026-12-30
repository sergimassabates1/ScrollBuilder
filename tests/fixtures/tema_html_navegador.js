// Día y noche, y descargar, en el visor. Uso: node tema_html_navegador.js <playwright> <url> <carpeta> <light|dark> <nombre=id>… Última línea: JSON.
const [, , PW, URL, OUT, EQUIPO, ...DOCS] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, colorScheme: EQUIPO, acceptDownloads: true });
  const p = await ctx.newPage();
  const res = { equipo: EQUIPO === "dark" ? "oscuro" : "claro", errores: [], luz: {}, bajados: [] };
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForFunction(() => window.SBV && window.SBZ);
  await p.locator("input[name=password]").waitFor({ state: "hidden" });
  const ids = Object.fromEntries(DOCS.map((d) => d.split("=")));
  const abrir = (n, clase) => p.evaluate(([id, titulo, c]) => window.SBV.abrir({ id, clase: c, titulo, nombre: `${titulo}.${c === "html" ? "html" : "png"}` }), [ids[n], n, clase]);
  const tema = () => p.evaluate(() => document.querySelector(".vis-full").dataset.tema);
  const esperar = (t) => p.waitForFunction((x) => document.querySelector(".vis-full").dataset.tema === x, t);
  // La luz del píxel (4, 800) de la pantalla: lo pintado, con filtros y todo.
  const luz = async (foto) => p.evaluate(async (u) => {
    const i = new Image(); i.src = u; await i.decode();
    const c = document.createElement("canvas"); c.width = i.width; c.height = i.height;
    const x = c.getContext("2d"); x.drawImage(i, 0, 0);
    const [r, g, a] = x.getImageData(4, 800, 1, 1).data;
    return (r * 299 + g * 587 + a * 114) / 1000;
  }, `data:image/png;base64,${foto.toString("base64")}`);
  const cerrar = async () => { await p.click(".vis-cerrar"); await p.locator(".vis-full").waitFor({ state: "detached" }); await p.waitForTimeout(150); };
  for (const n of Object.keys(ids).filter((x) => x !== "foto" && x !== "mudo")) {
    await p.evaluate(() => localStorage.removeItem("sb-tema-html"));
    await abrir(n, "html");
    await p.waitForFunction(() => document.querySelector(".vis-full").dataset.tema);
    const r = { cabecera: [] };
    for (const t of ["claro", "oscuro"]) {
      if ((await tema()) !== t) await p.click(".vis-luz");
      await esperar(t);
      await p.mouse.move(200, 500);
      await p.waitForTimeout(300);
      r[t] = await luz(await p.screenshot({ path: `${OUT}/tema-${EQUIPO}-${n}-${t}.png` }));
      r.cabecera.push(await tema());
    }
    res.luz[n] = r;
    await cerrar();
  }
  await abrir("hoja", "html");
  await p.waitForTimeout(400);
  res.alReabrir = await tema();
  await p.click(".vis-mas");
  await p.screenshot({ path: `${OUT}/tema-detalles.png` });
  await p.click('.vis-temas [data-t=""]');
  await esperar(res.equipo);
  res.automatico = await p.evaluate(() => ({ tema: document.querySelector(".vis-full").dataset.tema, guardado: localStorage.getItem("sb-tema-html"), marcado: document.querySelector('.vis-temas [aria-pressed="true"]').textContent }));
  const bajar = async () => { const [d] = await Promise.all([p.waitForEvent("download"), p.click(".vis-bajar")]); res.bajados.push(d.suggestedFilename()); };
  await bajar();
  await cerrar();
  await abrir("mudo", "html");
  await p.waitForTimeout(500);
  res.mudo = await p.evaluate(() => ({ luz: !document.querySelector(".vis-luz").hidden, tema: document.querySelector(".vis-full").dataset.tema || null }));
  await cerrar();
  await abrir("foto", "imagen");
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${OUT}/tema-foto.png` });
  await bajar();
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
