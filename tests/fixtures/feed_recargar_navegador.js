// Contestar en el Feed e irse antes de que acabe la ventana de «Deshacer»: node feed_recargar_navegador.js <playwright> <url> <carpeta> <irse|salir>.
// Se recarga y se cierra la pestaña de verdad, con la red normal, lenta (un intermediario que retrasa cada petición) y caída.
// Última línea: JSON con lo que quedó sin guardar en el móvil. Datos ficticios de test_web_feed_recargar_navegador.py.
const http = require("http");
const [, , PW, base, , parte] = process.argv; // `parte`: «irse» (recargar o cerrar) o «salir» (cerrar la sesión y la cola)
const { chromium } = require(PW);
const { asentar } = require("./rutas");
const res = { errores: [], casos: {} };
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const intermediario = (retraso) => new Promise((listo) => {
  const destino = new URL(base);
  const srv = http.createServer((pet, resp) => {
    const trozos = [];
    pet.on("data", (t) => trozos.push(t));
    pet.on("end", () => setTimeout(() => {
      const sube = http.request({ host: destino.hostname, port: destino.port, path: pet.url, method: pet.method, headers: pet.headers }, (r) => {
        resp.writeHead(r.statusCode, r.headers);
        r.pipe(resp);
      });
      sube.on("error", () => resp.destroy());
      sube.end(Buffer.concat(trozos));
    }, pet.url.startsWith("/static/") ? 0 : retraso)); // lo lento es hablar con el PC; con cada fichero a 1,5 s, cargar eran 23 s
  });
  srv.listen(0, "127.0.0.1", () => listo(srv));
});

(async () => {
  const b = await chromium.launch();
  const lento = await intermediario(1500);
  const nuevo = async (url) => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
    const abrir = async () => {
      const p = await ctx.newPage();
      p.on("pageerror", (e) => res.errores.push(e.message));
      await p.addInitScript(() => { window.__sbDeshacerMs = 60000; }); // nada sale por la cuenta atrás
      await p.goto(url);
      await p.waitForSelector("#login:not([hidden]), html[data-sb-listo]", { timeout: 30000 });
      if (await p.$("#login:not([hidden])")) {
        await p.fill("input[name=usuario]", "ana");
        await p.fill("input[name=password]", "una-contraseña-larga");
        await p.click("#form-login button[type=submit]");
      }
      await p.waitForSelector(".cj-post", { timeout: 30000 });
      await p.waitForTimeout(800);
      return p;
    };
    return { ctx, abrir };
  };
  const carta = (p, texto) => p.locator(".cj-post:not(.sale)", { hasText: texto });
  const tocar = async (boton) => { await asentar(boton); await boton.click(); };
  const opcion = (texto) => async (p) => tocar(carta(p, texto).locator(".cj-resp .cj-op").first());
  // Lo que el dispositivo tiene aún sin confirmar: la cola (IndexedDB) y el apunte de salida.
  const guardados = (p) => p.evaluate(async () => {
    const cola = await new Promise((ok) => {
      const q = indexedDB.open("sb-envios");
      q.onsuccess = () => { const db = q.result; const a = db.transaction(["items"]).objectStore("items").count(); a.onsuccess = () => { ok(a.result); db.close(); }; };
    });
    return cola + Object.keys(localStorage).filter((k) => k.startsWith("sb-salida.")).length;
  });
  const vaciarse = async (p) => { const t0 = Date.now(); let n; while ((n = await guardados(p)) && Date.now() - t0 < 20000) await dormir(200); return n; };

  const caso = async (nombre, contestar, irse, url = base) => {
    const d = await nuevo(url);
    let p = await d.abrir();
    await contestar(p);
    if (irse === "recargar") { await p.reload(); await p.waitForSelector("html[data-sb-listo]", { timeout: 30000 }); }
    else {
      if (irse === "sin-red") await d.ctx.setOffline(true);
      await p.close({ runBeforeUnload: true });
      await dormir(url === base ? 800 : 2500);
      await d.ctx.setOffline(false);
      p = await d.abrir().catch(async () => { const q = await d.ctx.newPage(); await q.goto(url); await q.waitForSelector("html[data-sb-listo]"); return q; });
    }
    res.casos[nombre] = { guardados: await vaciarse(p), sinEnviar: await p.locator("#pend-envio:visible").count() };
    await d.ctx.close();
  };

  if (parte === "irse") {
    // «Deshacer» sigue mandando: deshecho e ido, no sale nada.
    await caso("deshecha", async (p) => { await opcion("Pregunta 1:")(p); await p.locator(".cj-undo:visible").first().click(); }, "recargar");
    await caso("recarga", opcion("Pregunta 2:"), "recargar");
    await caso("cierre", opcion("Pregunta 3:"), "cerrar");
    await caso("lenta", opcion("Pregunta 4:"), "recargar", `http://127.0.0.1:${lento.address().port}/`);
    await caso("lentaCierre", opcion("Pregunta 5:"), "cerrar", `http://127.0.0.1:${lento.address().port}/`);
    await caso("sinRed", opcion("Pregunta 6:"), "sin-red");
    await caso("tarea", async (p) => tocar(carta(p, "Activar el cobro").locator('[data-resp="si"]')), "recargar");
    await caso("objetivo", async (p) => tocar(carta(p, "Cien visitas").locator('[data-resp="vale"]')), "cerrar");
    // Dos envíos encadenados (la valoración y el cierre de la carta): salen los dos.
    await caso("valorada", async (p) => tocar(carta(p, "Demo de la portada").locator(".val-feed").first()), "recargar");
  } else {
    // Cerrar la sesión con algo en la ventana de «Deshacer»: sale antes y no queda nada en el dispositivo.
    {
      const d = await nuevo(base);
      const p = await d.abrir();
      await opcion("Pregunta 7:")(p);
      const enviado = await p.evaluate(() => window.SBN.enviarPendiente());
      res.casos.salir = { guardados: await guardados(p), sinEnviar: enviado.length };
      // Con el botón: sin poder enviar avisa y no cierra; lo contestado después de ese aviso avisa otra vez, no se borra callando.
      let corte = true, salidas = 0;
      await d.ctx.route("**/api/cuenta", (r) => r.fulfill({ json: { activas: true, vinculada: true, correo: "ana@ejemplo.com", equipo: "PC", servicio: "https://cuentas.example/", pedirPassword: true, fuera: {} } }));
      await d.ctx.route("**/logout", (r) => { salidas++; return r.fulfill({ json: { salirDe: `${base}#fuera` } }); });
      await d.ctx.route("**/api/sesiones/*/mensajes", (r) => (corte ? r.abort() : r.continue()));
      await d.ctx.route("**/api/salud", (r) => (corte ? r.abort() : r.continue()));
      const cuenta = async () => { await p.evaluate(() => window.SBT.setView("ajustes")); await p.click('.aj-sec:has-text("Cuenta")'); await p.waitForSelector('button:has-text("Cerrar sesión aquí")'); };
      const cerrar = async () => { await p.click('button:has-text("Cerrar sesión aquí")'); await p.waitForFunction(() => !document.querySelector(".cta button[disabled]"), null, { timeout: 20000 }); return p.locator(".cta .error").textContent(); };
      await p.reload();
      await p.waitForSelector(".cj-post", { timeout: 30000 });
      await opcion("Pregunta 8:")(p);
      await cuenta();
      const primero = await cerrar();
      corte = false; // vuelve la conexión y esa llega
      await vaciarse(p);
      corte = true;
      await p.evaluate(() => window.SBT.setView("cartas"));
      await opcion("Pregunta 9:")(p);
      await cuenta();
      const segundo = await cerrar();
      const antes = [salidas, (await guardados(p)) > 0];
      await p.click('button:has-text("Cerrar sesión aquí")');
      const t0 = Date.now(); while (!salidas && Date.now() - t0 < 20000) await dormir(200);
      res.salirSinRed = { avisos: [primero, segundo].map((t) => t.startsWith("Queda algo sin enviar")), antes, salidas, quedan: await vaciarse(p) };
      await d.ctx.close();
    }
    // Más de 64 KB: el navegador rechaza el primer intento (`keepalive`) y el siguiente sale. Y lo de hace días se ofrece, no se reenvía solo.
    {
      const d = await nuevo(base);
      let p = await d.abrir();
      let pedidas = 0;
      await d.ctx.route("**/api/prueba-cola", (r) => { pedidas++; return r.fulfill({ json: { ok: true } }); });
      res.grande = await p.evaluate(async () => !!(await window.SBN.apiSeguro("/api/prueba-cola", { cuerpo: { x: "a".repeat(70000) }, seguir: true })));
      await p.evaluate(() => localStorage.setItem("sb-salida.viejo", JSON.stringify({ id: "viejo", tipo: "accion", ruta: "/api/prueba-cola", cuerpo: {}, etiqueta: "Respuesta", estado: "pendiente", intentos: 0, seguir: true, creado: Date.now() - 4 * 86400e3 })));
      const antes = pedidas;
      await p.reload();
      await p.waitForSelector("#pend-envio:visible", { timeout: 15000 });
      res.vieja = { reenviada: pedidas > antes };
      await d.ctx.close();
    }
  }

  lento.closeAllConnections();
  lento.close();
  await b.close();
  console.log(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
