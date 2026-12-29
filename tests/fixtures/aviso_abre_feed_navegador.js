// Tocar un aviso abre el Feed en su publicación, no la carta a pantalla completa:
// node aviso_abre_feed_navegador.js <playwright> <url> <carpeta de capturas>. Última línea: JSON. Datos ficticios.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);
const res = { errores: [] };

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const p = await ctx.newPage();
  p.setDefaultTimeout(15000);
  p.on("pageerror", (e) => res.errores.push(e.message));
  await p.goto(URL);
  await p.fill("input[name=usuario]", "ana");
  await p.fill("input[name=password]", "una-contraseña-larga");
  await p.click("button[type=submit]");
  await p.locator(".cj-post").first().waitFor();
  const claves = await p.evaluate(() => [...document.querySelectorAll(".cj-post")].map((x) => x.dataset.key));
  const tarea = (clave) => clave.slice(2).split("@")[0]; // `t:<id>@<desde>`
  // Lo que se ve: la vista, si hay una carta a pantalla completa y a cuánto de la barra queda la publicación.
  const mirar = async (clave) => {
    await p.waitForTimeout(1500);
    return p.evaluate((k) => {
      const el = document.querySelector(`.cj-post[data-key="${CSS.escape(k)}"]`);
      return { vista: window.SBT.vista(), mazo: !!document.querySelector(".cj-juego"), bajoLaBarra: !!el && Math.abs(el.getBoundingClientRect().top - document.querySelector(".cj-cab").getBoundingClientRect().bottom) < 2 };
    }, clave);
  };
  const avisar = (d) => p.evaluate((data) => { navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data: { tipo: "abrir", ...data } })); }, d);

  // con la app cerrada: el aviso entra por la dirección
  await p.goto(`${URL}?abrir=mazo:${encodeURIComponent(claves[4])}`);
  await p.locator(".cj-post").first().waitFor();
  res.cerrada = await mirar(claves[4]);
  await p.screenshot({ path: `${OUT}/aviso-abre-feed-390.png` });
  // con la app abierta en otra vista
  await p.evaluate(() => window.SBT.setView("chat"));
  await avisar({ mazo: claves[2] });
  res.otraVista = await mirar(claves[2]);
  // ya en el Feed, y con un aviso que solo dice la tarea
  await avisar({ tarea: tarea(claves[5]) });
  res.porTarea = await mirar(claves[5]);
  // con una carta abierta a pantalla completa (la llamada la abre)
  await p.evaluate((k) => window.SBCARTAS.abrir(k), claves[0]);
  res.habiaMazo = await p.locator(".cj-juego").count();
  await avisar({ mazo: claves[3] });
  res.sobreMazo = await mirar(claves[3]);
  // una carta abierta sobre el chat y un aviso de varias cosas: se ve el Feed, y «atrás» sigue cerrando la siguiente carta
  await p.evaluate(() => window.SBT.setView("chat"));
  await p.evaluate((k) => window.SBCARTAS.abrir(k), claves[0]);
  await avisar({ mazo: "" });
  await p.waitForTimeout(600);
  res.varias = await p.evaluate(() => [window.SBT.vista(), !!document.querySelector(".cj-juego")]);
  await p.goBack();
  await p.waitForTimeout(400);
  await p.evaluate((k) => window.SBCARTAS.abrir(k), claves[0]);
  res.otraCarta = await p.locator(".cj-juego").count();
  await p.goBack();
  await p.waitForTimeout(400);
  res.trasAtras = await p.locator(".cj-juego").count();
  await avisar({ mazo: claves[3] });
  await p.waitForTimeout(600);
  // al bajar o subir después, el sitio es de quien lo mueve
  await avisar({ mazo: claves[3] });
  await p.waitForTimeout(300);
  await p.mouse.move(200, 400);
  await p.mouse.wheel(0, -5000);
  await p.waitForTimeout(1000);
  res.arriba = await p.evaluate(() => document.querySelector("#content").scrollTop);
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify(res)); console.error(e); process.exit(1); });
