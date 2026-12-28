// Otro plugin ocupa el id del que tienes abierto, con su espacio activado y algo hecho solo con botones.
// Uso: node plugins_cambio_navegador.js <playwright> <url> <capturas> [en]. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const [base, carpeta, idioma] = process.argv.slice(3);

(async () => {
  const b = await chromium.launch();
  const out = { errores: [], anchos: {} };
  const entrar = async (ancho) => {
    const p = await (await b.newContext({ viewport: { width: ancho, height: 800 }, reducedMotion: "reduce" })).newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => out.errores.push(e.message));
    await p.goto(base);
    await p.fill('input[name="usuario"]', "ana");
    await p.fill('input[name="password"]', "una-contraseña-larga");
    await p.click("#form-login button[type=submit]");
    await p.waitForSelector("html[data-sb-listo]", { state: "attached" });
    return p;
  };
  const abiertas = [];
  for (const ancho of [320, 390, 1280]) {
    const p = await entrar(ancho);
    // Como al pulsar «Usar su espacio».
    await p.evaluate(async () => {
      const l = await (await fetch("/api/plugins")).json();
      window.SBESP.entrar(l.plugins[0]);
      window.SBT.render();
      window.SBT.setView("p-mio");
    });
    const f = p.frameLocator(".pl-abierto iframe");
    await f.locator("#sumar").click();
    await f.locator("#sumar").click();
    abiertas.push({ ancho, p, f });
  }
  const otro = await entrar(1280);
  await otro.evaluate(async () => {
    const { csrf } = await (await fetch("/api/yo")).json();
    const manda = async (ruta, cuerpo) => {
      const r = await fetch(ruta, { method: "POST", body: JSON.stringify(cuerpo), headers: { "x-csrf": csrf, "content-type": "application/json" } });
      if (!r.ok) throw new Error(`${ruta} ${r.status} ${await r.text()}`);
      return r.json();
    };
    await manda("/api/plugins/quitar", { id: "mio" });
    const origen = "eva/b";
    const visto = await manda("/api/plugins/mirar", { origen });
    await manda("/api/plugins/instalar", { origen, commit: visto.commit, permisos: visto.permisos.map((x) => x.id) });
  });
  for (const { ancho, p, f } of abiertas) {
    await p.evaluate(() => window.dispatchEvent(new Event("focus")));
    const aviso = p.locator(".pl-cambiado");
    const sale = await aviso.waitFor({ timeout: 5000 }).then(() => true, () => false);
    // El plugin viejo propone un enlace y una descarga con el aviso puesto.
    for (const boton of ["#enlace", "#bajar"]) await f.locator(boton).click({ timeout: 3000 }).catch(() => null);
    await p.waitForTimeout(500);
    await p.screenshot({ path: `${carpeta}/cambio-${idioma || "es"}-${ancho}.png` });
    out.anchos[ancho] = {
      sale,
      sigue: await aviso.isVisible(),
      propuesta: await p.locator(".pl-barra .pl-mensaje:visible").count(),
      cuenta: await f.locator("#cuenta").textContent({ timeout: 3000 }).catch(() => null),
      espacio: await p.evaluate(() => (window.SBESP.activo || {}).id || null),
      // Entero: ni cortado con puntos suspensivos ni fuera de la pantalla.
      entero: sale && (await aviso.evaluate((e) => {
        const r = e.getBoundingClientRect(), caja = e.parentElement.getBoundingClientRect();
        return getComputedStyle(e).whiteSpace !== "nowrap" && r.right <= innerWidth + 1 && r.right <= caja.right + 1;
      })),
      texto: sale ? await aviso.textContent() : null,
      // No un texto gris más: caja, borde de aviso y letra fuerte.
      destacado: sale && (await aviso.evaluate((e) => {
        const s = getComputedStyle(e);
        return s.borderLeftStyle === "solid" && s.backgroundColor !== "rgba(0, 0, 0, 0)" && Number(s.fontWeight) >= 600;
      })),
      dice: await f.locator("#dice").textContent({ timeout: 3000 }).catch(() => ""),
      desborda: await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1),
    };
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
