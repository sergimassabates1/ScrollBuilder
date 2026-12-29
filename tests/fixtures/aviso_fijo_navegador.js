// El aviso fijo de la prueba se ve siempre: sobre la bienvenida y, al salir de ella, sobre la app.
// node aviso_fijo_navegador.js <playwright> <url> <carpeta de capturas> <ancho> <alto>
const [, , PW, URL, SALIDA, ANCHO, ALTO] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: +ANCHO, height: +ALTO } });
  p.on("pageerror", (e) => res.errores.push(e.message));
  // Se ve si es lo de encima en su sitio, y lo de debajo empieza donde acaba y cabe en la pantalla.
  const mirar = (sel) => p.evaluate((s) => {
    const a = document.querySelector(".aviso-fijo"), r = a.getBoundingClientRect();
    const d = document.querySelector(s).getBoundingClientRect();
    const encima = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return { visible: a.contains(encima), debajo: Math.abs(d.top - r.bottom) < 1, cabe: Math.abs(d.bottom - innerHeight) < 1 };
  }, sel);
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.keyboard.press("Enter");
  // El aviso lo pinta el servidor al cargar la página ya con sesión, como en la prueba de verdad.
  await p.waitForFunction(() => document.documentElement.dataset.sbListo === "1");
  await p.reload();
  await p.locator(".bv").waitFor();
  res.bienvenida = await mirar(".bv");
  await p.screenshot({ path: `${SALIDA}/aviso-bienvenida-${ANCHO}.png` });
  await p.getByRole("button", { name: "Empezar sin proyecto" }).first().click();
  await p.locator(".bv").waitFor({ state: "detached" });
  res.app = await mirar("#root");
  await p.screenshot({ path: `${SALIDA}/aviso-app-${ANCHO}.png` });
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
