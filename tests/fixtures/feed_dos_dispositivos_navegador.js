// Una consulta contestada a medias en cada dispositivo sale entera; los avisos que van entre preguntas se valoran y se apartan.
// node feed_dos_dispositivos_navegador.js <playwright> <url>
const [, , PW, URL] = process.argv;
const { chromium } = require(PW);
const res = { errores: [], dos: [], avisos: [] };
let destino = res.dos;

(async () => {
  const b = await chromium.launch();
  const entrar = async () => {
    const ctx = await b.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => res.errores.push(e.message));
    p.on("response", (r) => { const q = r.request(); if (q.method() === "POST" && /\/(mensajes|parcial|registrar|valoraciones)$/.test(q.url())) destino.push([q.url().split("/").pop(), r.status(), q.postDataJSON()]); });
    await p.addInitScript(() => { window.__sbDeshacerMs = 500; });
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.locator(".cj-post").first().waitFor();
    return p;
  };
  const post = (p, k) => p.locator(`.cj-post[data-key="${k}"]`);
  const llega = (p, ruta) => p.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith(ruta));
  const pc = await entrar(), movil = await entrar();
  // el ordenador deja de sondear: no se entera de lo que se contesta en el móvil
  await pc.route("**/api/cambios*", (r) => r.abort());

  let espera = llega(movil, "/mazo/parcial");
  await post(movil, "c:t1~0").locator('[data-resp="op0"]').click();
  await espera;
  espera = llega(pc, "/mensajes");
  await post(pc, "c:t1~1").locator('[data-resp="op1"]').click();
  await espera; await pc.waitForTimeout(400);

  destino = res.avisos;
  espera = llega(pc, "/mazo/parcial");
  await post(pc, "c:t2~0").locator('[data-voto="like"]').click();
  await espera;
  espera = llega(pc, "/mazo/parcial");
  await post(pc, "c:t2~1").locator(".cj-menu-post .cj-menu-b").click();
  await post(pc, "c:t2~1").locator(".cj-bar-b", { hasText: "Descartar" }).click();
  await espera;
  espera = llega(pc, "/mensajes");
  await post(pc, "c:t2~2").locator('[data-resp="op0"]').click();
  await espera; await pc.waitForTimeout(400);
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
