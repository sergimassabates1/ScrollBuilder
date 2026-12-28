// Lo pospuesto, en un navegador real: «Traer ahora» (una tarea, un recordatorio y varias a la vez)
// y «Deshacer» cuando la posposición ya se envió. Uso: node traer_navegador.js <playwright> <url>
// <carpeta>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const base = process.argv[3];
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
  await ctx.addInitScript(() => { window.__sbDeshacerMs = 700; }); // lo pospuesto sale enseguida
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  const errores = [], enviado = [];
  p.on("pageerror", (e) => errores.push(e.message));
  p.on("response", (r) => { if (r.status() >= 400 && !/\/api\/yo$/.test(r.url())) errores.push(`${r.status()} ${r.url()}`); });
  p.on("request", (r) => {
    const m = /\/api\/tareas\/([^/]+)\/posponer$/.exec(r.url());
    if (r.method() === "POST" && m) enviado.push([m[1], r.postDataJSON().hasta === null ? null : "fecha"]);
  });
  const pospuestas = () => p.evaluate(() => fetch("/api/bandeja").then((r) => r.json()).then((d) => d.pospuestas.map((t) => t.id).sort()));
  const abrirPospuestas = async () => {
    await p.click('[aria-label="Más opciones del Feed"]');
    await p.locator(".cj-posp-b").click();
  };
  const fila = (texto) => p.locator(".cj-pos-fila", { hasText: texto });
  const out = {};
  await p.goto(base);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.waitForSelector(".cj-post");

  await abrirPospuestas();
  out.antes = await pospuestas();
  for (const [clave, titulo] of [["tarea", "Llamar al proveedor"], ["recordatorio", "Renovar el dominio"]]) {
    await fila(titulo).getByRole("button", { name: "Traer ahora" }).click();
    await dormir(1000);
    out[clave] = [enviado.splice(0), await pospuestas()];
  }
  await fila("Revisar la factura").locator("input").check();
  await fila("Ordenar las notas").locator("input").check();
  await p.locator('[data-lote="traer"]').click();
  await dormir(1500);
  out.lote = [enviado.splice(0).sort(), await pospuestas()];

  // «Más tarde», esperar a que salga y deshacer con el ↶
  for (const [clave, titulo] of [["mazo", "Qué dominio"], ["avisado", "Renovar el dominio"]]) {
    await p.reload();
    await p.waitForSelector(".cj-post");
    await p.waitForSelector(".cj-post");
    const post = p.locator(".cj-post", { hasText: titulo });
    await post.locator(".cj-menu-b").first().click();
    await post.getByRole("button", { name: "Más tarde" }).click();
    await p.locator(".cj-hoja button.cj-r:not(.sec)").first().click();
    await dormir(2000);
    const enviada = [enviado.splice(0), await pospuestas()];
    await p.locator(".cj-undo:visible").first().click();
    await dormir(1500);
    out[clave] = [enviada, [enviado.splice(0), await pospuestas()]];
  }
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})();
