// Los HTML vestidos por hoja.py, en oscuro: que se lean y que la tarjeta del chat no baile al sumar la firma.
// Uso: node hoja_navegador.js <playwright> <url> <carpeta de capturas> <id que avisa de su alto> <nombre=id>… Última línea: JSON.
const [, , PW, URL, OUT, ALTURA, ...DOCS] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 700, height: 800 }, colorScheme: "dark", serviceWorkers: "block" });
  const p = await ctx.newPage();
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.locator("input[name=password]").waitFor({ state: "hidden" }); // ya con sesión
  const res = { colores: {} };
  res.altos = await p.evaluate(async (id) => {
    const t = window.SBV.tarjeta({ clase: "html", titulo: "Alto" }, {});
    document.body.prepend(t.el);
    t.listo({ clase: "html", id, titulo: "Alto" });
    const f = t.el.querySelector("iframe"), altos = [];
    await new Promise((ok) => { f.addEventListener("load", ok); });
    await new Promise((ok) => { setTimeout(ok, 500); });
    for (let k = 0; k < 20; k++) { altos.push(f.offsetHeight); await new Promise((ok) => { setTimeout(ok, 25); }); }
    return altos;
  }, ALTURA);
  const marco = p.frames().find((f) => f.url().includes(ALTURA));
  res.contenido = await marco.evaluate(() => document.querySelector("sb-firma").getBoundingClientRect().bottom);
  for (const doc of DOCS) {
    const [nombre, id] = doc.split("=");
    const q = await ctx.newPage();
    await q.goto(`${URL}api/visuales/${id}`);
    await q.screenshot({ path: `${OUT}/hoja-${nombre}.png` });
    // la letra de `#x` y el primer fondo que tiene detrás, de 0 (negro) a 255
    res.colores[nombre] = await q.evaluate(() => {
      const luz = (c) => { const n = c.match(/[\d.]+/g).map(Number); return (n[0] * 299 + n[1] * 587 + n[2] * 114) / 1000; };
      const x = document.querySelector("#x"), enSvg = !!x.closest("svg");
      let f = x, fondo = "";
      while (f && (!fondo || fondo === "rgba(0, 0, 0, 0)")) { fondo = getComputedStyle(f).backgroundColor; f = f.parentElement; }
      return { letra: luz(getComputedStyle(x)[enSvg ? "fill" : "color"]), fondo: luz(fondo) };
    });
    await q.close();
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
