// Las vistas de un proyecto a 390 y a 1280: node puertas_navegador.js <playwright> <url> <capturas>.
// Última línea: JSON. Datos inventados.
const [, , PW, URL, OUT] = process.argv;
const { chromium } = require(PW);

(async () => {
  const b = await chromium.launch();
  const res = { errores: [], desbordan: [], textos: {}, aceptado: [], descartar: [], aprendizaje: [], publicacionAtras: [] };
  const api = (p, ruta) => p.evaluate((r) => window.BandejaExt.api(r), ruta);
  // Lo que se trata en el sitio: aceptar, cambiar, poner un objetivo, abrir una publicación y pausar lo aprendido.
  const ACCIONES = {
    async objetivos(p, foto) {
      const nodo = (id) => p.locator(`.pr-nodo[data-objetivo="${id}"]`);
      const arbol = async () => (await api(p, "/api/proyectos-estado/cafe")).objetivos;
      const primera = !res.aceptado.length;
      if (primera) {
        const sigue = async () => res.descartar.push((await arbol()).propuestos.some((o) => o.id === "g4") ? "propuesto" : "abandonado");
        await nodo("g4").getByRole("button", { name: "Descartar", exact: true }).click();
        await sigue();
        await nodo("g4").getByRole("button", { name: "No", exact: true }).click();
        await sigue();
        await nodo("g4").getByRole("button", { name: "Descartar", exact: true }).click();
        await foto("3-objetivos-descartar");
        await nodo("g4").getByRole("button", { name: "Sí, descartar" }).click();
        await nodo("g4").waitFor({ state: "detached" });
        await sigue();
        await nodo("g3").getByRole("button", { name: "Aceptar" }).click();
        await nodo("g3").locator(".pr-anillo").waitFor();
      }
      res.aceptado.push((await arbol()).lista.some((o) => o.id === "g3") ? "activo" : "propuesto");
      await nodo("g2").locator(".pr-nodo-b").click();
      await foto("3-objetivos-abierto");
      if (!primera) return;
      await nodo("g2").getByRole("button", { name: "Cambiar", exact: true }).click();
      await nodo("g2").locator("textarea").fill("Cerrar la licencia ya");
      await foto("3-objetivos-cambiar");
      await nodo("g2").locator("button[type=submit]").click();
      await p.waitForSelector(".pr-editar", { state: "detached" });
      res.cambiado = (await arbol()).lista.find((o) => o.id === "g2").titulo;
      await p.locator('.pr-nivel[data-nivel="dia"] button.pr-hueco').click();
      await p.locator('.pr-nivel[data-nivel="dia"] textarea').fill("Llamar al gestor");
      await p.locator('.pr-nivel[data-nivel="dia"] button[type=submit]').click();
      await p.waitForSelector(".pr-editar", { state: "detached" });
      res.nuevo = (await arbol()).lista.find((o) => o.horizonte === "dia").titulo;
      await foto("3-objetivos-despues");
    },
    async contenido(p, foto) {
      await p.locator(".pr-pub").first().click();
      await p.waitForFunction(() => { const i = document.querySelector(".pr-medio img"); return i && i.complete && i.naturalWidth; });
      res.publicacion = await p.locator(".pr").innerText();
      await foto("3-publicacion");
      // La publicación es un paso más: el atrás del sistema y «‹» vuelven al calendario, no a la portada.
      const calendario = () => p.waitForSelector(".pr-mes", { timeout: 5000 }).then(() => true, () => false);
      await p.evaluate(() => history.back());
      res.publicacionAtras.push(await calendario());
      await p.locator(".pr-pub").first().click();
      await p.locator(".pr-medio").waitFor();
      await p.locator(".pr-volver").click();
      res.publicacionAtras.push(await calendario());
    },
    async aprendizajes(p) {
      const boton = p.locator(".pr-apr .pr-link").first();
      const antes = await boton.innerText();
      await boton.click();
      await p.waitForFunction((t) => document.querySelector(".pr-apr .pr-link").textContent !== t, antes);
      res.aprendizaje.push((await api(p, "/api/proyectos-estado/cafe")).aprendizajes.some((a) => !a.activo) ? "pausado" : "activo");
    },
  };
  for (const [ancho, alto, movil] of [[390, 844, true], [1280, 800, false]]) {
    const p = await (await b.newContext({ viewport: { width: ancho, height: alto }, hasTouch: movil, isMobile: movil, serviceWorkers: "block" })).newPage();
    p.on("pageerror", (e) => res.errores.push(e.message));
    await p.goto(URL);
    await p.fill("input[name=usuario]", "ana");
    await p.fill("input[name=password]", "una-contraseña-larga");
    await p.click("button[type=submit]");
    await p.waitForSelector("#content", { timeout: 20000 });
    await p.evaluate(() => document.fonts.ready);
    const foto = async (nombre) => {
      await p.waitForFunction(() => { const a = document.querySelector("#aviso"); return !a || !a.offsetHeight || !a.textContent.trim(); }, null, { timeout: 8000 }).catch(() => null);
      await p.waitForTimeout(500);
      if (await p.evaluate(() => document.documentElement.scrollWidth > innerWidth || [...document.querySelectorAll("#content")].some((c) => c.scrollWidth > c.clientWidth))) res.desbordan.push(`${ancho}-${nombre}`);
      await p.screenshot({ path: `${OUT}/${ancho}-${nombre}.png` });
    };
    const ir = async () => { await p.evaluate(() => window.BandejaExt.irA("proyectos")); await p.waitForSelector(".pr-bloque"); };
    await p.waitForFunction(() => window.BandejaExt);
    await ir();
    await foto("1-lista");
    for (const [id, nombre] of [["cafe", "lleno"], ["huerta", "vacio"]]) {
      await p.locator(`.pr-bloque[data-proyecto="${id}"] .pr-nombre`).click();
      await p.waitForSelector('.pr-puerta[data-puerta="trabajo"] .pr-cifra');
      await foto(`2-portada-${nombre}`);
      if (id === "cafe") res.puertas = await p.locator(".pr-puerta-n").allTextContents();
      for (const puerta of ["objetivos", "marca", "contenido", "trabajo", "finanzas", "aprendizajes"]) {
        await p.locator(`.pr-puerta[data-puerta="${puerta}"]`).click();
        await p.waitForFunction(() => !document.querySelector(".pr .loading"));
        if (puerta === "trabajo") await p.waitForSelector(".pr-grande", { timeout: 20000 });
        res.textos[`${nombre}-${puerta}`] ||= await p.locator(".pr").innerText();
        await foto(`3-${puerta}-${nombre}`);
        if (id === "cafe") {
          // Lo que queda por debajo, para verlo entero
          if (await p.evaluate(() => { const c = document.querySelector("#content"); if (c.scrollHeight <= c.clientHeight + 40) return false; c.scrollTop = c.clientHeight - 100; return true; })) await foto(`3-${puerta}-abajo`);
          await p.evaluate(() => { document.querySelector("#content").scrollTop = 0; });
          if (ACCIONES[puerta]) await ACCIONES[puerta](p, foto);
        }
        await p.locator(".pr-volver").click();
        res.foco = await p.evaluate(() => document.activeElement.dataset.foco);
      }
      await p.locator(".pr-volver").click();
    }
    // El botón del vacío deja el mensaje escrito en ese proyecto, sin enviarlo
    await p.locator('.pr-bloque[data-proyecto="huerta"] .pr-nombre').click();
    await p.locator('.pr-puerta[data-puerta="marca"]').click();
    await p.locator(".pr-nada .btn").click();
    await p.waitForFunction(() => [...document.querySelectorAll("textarea")].some((t) => t.value.includes("Huerta")));
    await p.waitForTimeout(300);
    res.pedido = await p.evaluate(() => [...document.querySelectorAll("textarea")].map((t) => t.value).find((v) => v.includes("Huerta")));
    await p.screenshot({ path: `${OUT}/${ancho}-4-pedir.png` });
  }
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
