// La bienvenida: el recorrido entero y sus estados.
// Uso: node bienvenida_navegador.js <ruta de playwright> <url> <carpeta de capturas> <caso> <ancho> <tema>. Última línea: JSON.
const { chromium } = require(process.argv[2]);
const { quitar: quitarDe } = require("./rutas");
const [base, carpeta, caso, ancho, tema, marca] = process.argv.slice(3);
const fs = require("fs");
const ALTO = { 320: 568, 390: 844, 375: 667, 1280: 800, 1440: 900 };

(async () => {
  const b = await chromium.launch();
  const movil = Number(ancho) < 761;
  const cx = await b.newContext({ viewport: { width: Number(ancho), height: ALTO[ancho] }, colorScheme: tema, hasTouch: movil, isMobile: movil });
  const out = { errores: [] };
  const vigilar = (q) => {
    q.setDefaultTimeout(20000);
    q.on("pageerror", (e) => out.errores.push(e.message));
    q.on("dialog", (d) => { out.errores.push(`diálogo: ${d.message()}`); d.dismiss(); });
    return q;
  };
  const p = vigilar(await cx.newPage());
  const foto = async (n) => { await p.waitForTimeout(300); await p.screenshot({ path: `${carpeta}/bienvenida-${n}-${ancho}-${tema}.png` }); };
  const quitar = (ruta) => quitarDe(p, ruta);
  const listo = (q = p) => q.waitForSelector("html[data-sb-listo]", { state: "attached" });
  // La pantalla se rehace mientras carga (replaceChildren): buscar el nodo y medirlo van en el mismo paso dentro de la
  // página. Con locator().evaluate() son dos, y entre ambos el nodo puede quedar fuera del documento y medir cero.
  // ¿Está entero en la primera pantalla, sin bajar?
  const aLaVista = (sel) => p.evaluate((s) => { const n = document.querySelector(s); if (!n) return false; const r = n.getBoundingClientRect(); const x = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth && (x === n || n.contains(x)); }, sel);
  const altoHallados = () => p.evaluate(() => document.querySelector(".bv-hallados").offsetHeight);
  const principal = ".bv-pie .bv-boton";
  const boton = () => p.locator(principal).innerText();
  const titulo = () => p.locator(".bv h1").innerText();
  // Tras recargar, «Un momento…» sale mientras el PC contesta cómo iba: no es aún la pantalla a la que se vuelve.
  const tituloRetomado = async () => { await p.waitForFunction(() => { const t = document.querySelector(".bv h1"); return t && t.textContent !== "Un momento…"; }); return titulo(); };
  // El texto del botón no puede ser del color de su fondo.
  const seLee = (sel) => p.evaluate((s) => [...document.querySelectorAll(s)].every((n) => getComputedStyle(n).color !== getComputedStyle(n).backgroundColor), sel);
  // El contraste (WCAG) de la letra del botón con el puntero encima. El lienzo traduce cualquier color de CSS a RGB.
  const contrasteEncima = async (sel) => {
    await p.hover(sel);
    const c = await p.locator(sel).evaluate((n) => {
      const x = document.createElement("canvas").getContext("2d");
      const luz = (color) => {
        x.fillStyle = color; x.fillRect(0, 0, 1, 1);
        const [r, g, b] = [...x.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const e = getComputedStyle(n), [alta, baja] = [luz(e.color), luz(e.backgroundColor)].sort((a, b) => b - a);
      // Un filtro cambiaría lo que se ve sin que lo digan los colores.
      return e.filter === "none" && n.matches(":hover") ? (alta + 0.05) / (baja + 0.05) : 0;
    });
    await p.mouse.move(0, 0);
    return c;
  };
  const posts = () => p.locator(".bv-post").evaluateAll((l) => l.map((n) => n.dataset.post));
  const abrirTienda = async (nombre = "mi-tienda", q = p) => {
    await q.locator('[data-f="elegir"], [data-f="seguir"]').click();
    await q.locator(".bv-proyecto", { hasText: nombre }).click();
  };
  // De «Leyendo» a la marca se pasa solo; de la marca a los objetivos, con su botón.
  const aObjetivos = async (q = p) => {
    await q.locator('[data-f="objetivos"]').click();
    await q.locator('[data-f="aceptar"]').waitFor();
  };
  const salida = () => p.locator(".bv-cab .bv-enlace:not(.bv-atras)");
  // Los tamaños de letra y los radios que se ven, para compararlos con los del estándar.
  const medidas = () => p.evaluate(() => {
    const letras = new Set(), radios = new Set(), familias = new Set();
    for (const n of document.querySelectorAll(".bv *")) {
      if (!n.getClientRects().length) continue;
      const e = getComputedStyle(n);
      if ([...n.childNodes].some((c) => c.nodeType === 3 && c.data.trim())) { letras.add(e.fontSize); familias.add(e.fontFamily.split(",")[0].replace(/"/g, "")); }
      if (e.borderRadius !== "0px" && n.tagName !== "INPUT") radios.add(e.borderRadius);
    }
    return { letras: [...letras], radios: [...radios], familias: [...familias] };
  });
  const juntar = (a, b) => { for (const k of Object.keys(b)) a[k] = [...new Set([...(a[k] || []), ...b[k]])].sort(); return a; };

  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await listo();

  if (caso === "copia") { // esta copia es de cuando no había nada; desde otro equipo ya hay proyecto y conversación
    await p.locator(".bv").waitFor();
    await p.waitForTimeout(800);
    await p.evaluate(() => localStorage.removeItem("sb.bienvenida"));
    fs.writeFileSync(marca, "1");
    await p.waitForTimeout(800);
    await p.reload();
    await listo();
    await p.waitForTimeout(1500);
    out.bv = await p.locator(".bv").count();
  } else if (caso === "espacio") { // quien solo usa el espacio de un plugin
    await p.locator(".bv").waitFor();
    await p.evaluate(() => { localStorage.removeItem("sb.bienvenida"); localStorage.setItem("sb-espacio", "lanza-tu-marca"); });
    await p.route("**/api/plugins", async (r) => {
      const res = await r.fetch(), j = await res.json();
      for (const q of j.plugins || j) if (q.id === "lanza-tu-marca") q.espacio = { barra: [{ vista: "plugin", nombre: "Marca" }, { vista: "chat", nombre: "Chat" }] };
      await r.fulfill({ json: j });
    });
    await p.reload();
    await listo();
    out.bv = await p.locator(".bv").count();
  } else if (caso === "sinred") { // el PC no contesta a la pregunta de si está vacía
    await p.locator(".bv").waitFor();
    await p.evaluate(() => localStorage.removeItem("sb.bienvenida"));
    let n = 0;
    await p.route("**/api/scopes", (r) => (++n > 1 ? r.abort() : r.continue()));
    await p.reload();
    await listo();
    out.bv = await p.locator(".bv").count();
  } else if (caso === "yausa") {
    out.sola = await p.locator(".bv").count();
    await p.goto(`${base}?bienvenida`);
    await listo();
    out.conEnlace = await p.locator(".bv").count();
    await abrirTienda("Tienda");
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    out.antes = await p.locator(".bv-sub").innerText();
    await foto("con-objetivos");
    await p.locator(principal).click();
    await p.locator(".bv").waitFor({ state: "detached" });
    out.despues = await p.locator(".bv").count();
  } else if (caso === "lento") { // Claude Code tarda en contestar: se espera, con los límites de verdad
    await p.locator(".bv").waitFor();
    await p.locator('[data-f="elegir"]:enabled, [data-f="comprobar"]').waitFor({ timeout: 60000 });
    out.titulo = await titulo();
  } else if (caso === "perdida") { // el análisis arranca y acaba, pero la respuesta llega tarde
    await p.addInitScript(() => { window.__sbEsperaMs = 3000; });
    await p.reload();
    await listo();
    await abrirTienda();
    let n = 0;
    await p.route("**/api/bienvenida/analizar", async (r) => {
      if (n++) return r.continue();
      const x = await r.fetch();
      await new Promise((ok) => setTimeout(ok, 5000));
      await r.fulfill({ response: x }).catch(() => null);
    });
    await p.locator('[data-f="analizar"]').click();
    await p.locator(".bv-error").waitFor();
    await p.waitForTimeout(2500);
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    out.objetivos = await p.locator(".bv-objetivo input").count();
  } else {
    await p.locator(".bv").waitFor();
    if (caso === "recorrido") { // busca sola: sin pulsar nada
      await p.locator('[data-hallado="proyectos"] .bv-giro').waitFor();
      await p.locator('[data-hallado="codex"]').waitFor();
      out.altoAntes = await altoHallados();
      out.tituloBusca = await titulo();
      out.espera = await p.locator(principal).isDisabled();
      await foto("0-buscando");
    }
    await p.locator('[data-f="elegir"]:enabled, [data-f="comprobar"]').waitFor();
    out.guia = await p.locator(".pu").count();
    out.botonInicio = await aLaVista(principal);
    out.contrasteEncima = await contrasteEncima(principal);
    out.legal1 = await p.locator(".bv-plegado p").evaluate((n) => n.textContent);
  }

  if (caso === "lista") {
    out.plan = await p.locator('[data-hallado="claude"] small').innerText();
    out.hallados = await p.locator('[data-hallado="proyectos"]').innerText();
    await p.locator('[data-f="elegir"]').click();
    await p.locator(".bv-proyecto").first().waitFor();
    out.titulo = await titulo();
    out.filas = await p.locator(".bv-proyecto").count();
    out.controles = await p.locator(".bv-busca, .bv-paginas").count();
    const nombres = () => p.locator(".bv-proyecto b").allInnerTexts();
    const pagina = () => p.locator(".bv-pagina").innerText();
    const foco = () => p.evaluate(() => document.activeElement.getAttribute("data-f"));
    const vistos = new Set(await nombres());
    await foto("lista-1");
    out.sobra = await p.locator(".bv-cuerpo").evaluate((n) => n.scrollHeight - n.clientHeight);
    if (out.controles) {
      // Lo que ocupa el cuerpo entero: si la lista cambia de alto, cambia.
      // Por maquetación (`offsetTop`), no por lo pintado: la pantalla entra deslizándose 8 px y a media entrada saldría otro alto.
      const alto = () => p.locator(".bv-cuerpo").evaluate((n) => { let y = 0; for (let e = n.querySelector('[data-f="carpetas"]'); e && e !== n && e !== n.offsetParent; e = e.offsetParent) y += e.offsetTop; return n.querySelector('[data-f="carpetas"]').offsetParent === n ? y : y - n.offsetTop; });
      out.recuento = await p.locator('.bv-cuantos[aria-live="polite"]').innerText();
      out.paginas = [await pagina()];
      out.altos = [await alto()];
      const siguiente = p.locator('[data-f="siguiente"]');
      await siguiente.focus();
      while ((await siguiente.getAttribute("aria-disabled")) !== "true") {
        await p.keyboard.press("Enter");
        out.paginas.push(await pagina());
        out.altos.push(await alto());
        for (const n of await nombres()) vistos.add(n);
      }
      out.focoAlPaginar = await foco();
      // La ayuda del buscador, con el gris de la app; lo apagado, sin opacidad (se llevaba el anillo de foco).
      out.apagado = [await p.locator('[data-f="filtro"]').evaluate((n) => getComputedStyle(n, "::placeholder").color === getComputedStyle(document.querySelector(".bv-sub")).color), await siguiente.evaluate((n) => getComputedStyle(n).opacity)];
      await foto("lista-ultima");
      const dicha = () => p.locator('.bv-dicha[aria-live="polite"]').evaluate((n) => n.textContent);
      await p.locator('[data-f="filtro"]').fill("a");
      await p.locator('[data-f="filtro"]').fill("");
      out.dichas = [await dicha()];
      while ((await siguiente.getAttribute("aria-disabled")) !== "true") await siguiente.click();
      await p.locator('[data-f="anterior"]').click();
      out.atras = await pagina();
      out.dichas.push(await dicha());
      const busca = p.locator(".bv-busca");
      await busca.click();
      await busca.pressSequentially("CANCION");
      out.dichas.push(await dicha());
      out.alBuscar = await pagina();
      out.focoAlBuscar = await foco();
      out.tildes = await nombres();
      out.altos.push(await alto());
      await foto("lista-busqueda");
      await busca.fill("proyectos/mi-tíenda");
      out.porRuta = await nombres();
      await busca.fill("no-existe");
      out.nada = [await p.locator(".bv-proyecto").count(), await p.locator(".bv-cuantos").innerText()];
      out.altos.push(await alto());
      await foto("lista-sin-resultados");
      out.sinDesbordar = await p.locator(".bv-cuerpo").evaluate((n) => n.scrollWidth <= n.clientWidth);
      await busca.fill("canción");
      await p.locator(".bv-proyecto").click();
      out.elegido = await titulo();
    }
    out.vistos = vistos.size;
  }

  if (caso === "recorrido") {
    const vistas = {};
    out.tituloInicio = await titulo();
    out.hallados = await p.locator("[data-hallado]").evaluateAll((l) => l.map((n) => n.dataset.hallado));
    out.altoDespues = await altoHallados();
    out.atrasInicio = await p.locator(".bv-atras").isVisible();
    await foto("1-encontrado");
    juntar(vistas, await medidas());
    await p.locator('[data-f="elegir"]').click();
    await p.locator(".bv-proyecto").first().waitFor();
    out.salidas = await p.locator(".bv button:visible", { hasText: "Empezar sin proyecto" }).count();
    await foto("2-proyectos");
    juntar(vistas, await medidas());
    await p.locator(".bv-proyecto", { hasText: "mi-tienda" }).click();
    out.legal2 = await p.locator(".bv-legal").allInnerTexts().then((t) => t.join(" "));
    out.legalALaVista = (await aLaVista(".bv-legal")) && (await aLaVista(".bv-legal ~ .bv-legal"));
    out.detalle = await p.locator(".bv-plegado p").evaluate((n) => n.textContent);
    out.botonAviso = await aLaVista(principal);
    out.tituloAviso = await titulo();
    await p.locator(".bv-atras").click(); // y vuelve sin perder la lista
    await p.locator(".bv-proyecto", { hasText: "mi-tienda" }).click();
    await foto("3-permiso");
    juntar(vistas, await medidas());
    await p.locator('[data-f="ver-envio"]').click();
    await foto("3b-permiso-detalle");
    await p.locator('[data-f="analizar"]').click();
    await p.locator(".bv-leyendo h1").waitFor();
    out.tituloLeyendo = await titulo();
    out.salidaConstruye = await salida().innerText();
    out.notaConstruye = await aLaVista(".bv-pie .bv-nota");
    await foto("4-leyendo");
    // La marca detectada no espera a los objetivos.
    await p.locator(".bv-marca .bv-logo").waitFor();
    out.marcaAntes = await p.locator(".bv-pie .bv-nota").innerText();
    out.colores = await p.locator(".bv-color").count();
    out.botonMarca = await aLaVista(principal);
    await foto("5-marca");
    juntar(vistas, await medidas());
    // Atrás, y seguir con el que se está leyendo.
    await p.locator(".bv-atras").click();
    await p.locator('[data-f="continuar"]').click();
    await p.locator(".bv-marca .bv-logo").waitFor();
    await p.reload();
    await listo();
    await p.locator('[data-f="objetivos"]').click();
    out.tituloEspera = await titulo();
    await foto("6-pensando");
    await p.reload();
    await listo();
    out.trasRecargar = await tituloRetomado();
    await p.locator('[data-f="aceptar"]').waitFor();
    await p.locator(".bv-objetivo input").nth(2).waitFor();
    out.botonFinal = await aLaVista(principal);
    out.botones = [await boton()];
    out.salidaFinal = await salida().isVisible();
    // Los tres objetivos se ven sin bajar.
    out.tresALaVista = await aLaVista(".bv-objetivo:nth-child(3) .bv-casilla input");
    juntar(vistas, await medidas());
    out.medidas = vistas;
    if (ancho === "390") {
      const visto = () => p.locator(".bv-porque").first().isVisible();
      const antes = await visto();
      await p.locator('.bv-objetivo [data-f^="ver-"]').first().click();
      out.ver = [antes, await visto()];
      await foto("7b-por-que");
      await p.locator('.bv-objetivo [data-f^="ver-"]').first().click();
    }
    out.falta = await p.locator(".bv-plegado p").evaluate((n) => n.textContent);
    out.inyectado = await p.locator(".bv img[src=x], .bv b b").count();
    await foto("7-objetivos");
    await p.locator('.bv-o-pie button[aria-label^="Cambiar: Cobrar"]').click();
    await p.locator('[data-f="titulo"]').fill("Cobrar un pedido corregido");
    await p.locator('[data-f="titulo"]').press("Enter");
    await p.locator(".bv-o-texto b", { hasText: "Cobrar un pedido corregido" }).waitFor();
    await p.locator(".bv-objetivo input").first().uncheck();
    out.botones.push(await boton());
    await p.locator(principal).click();
    await p.locator(".bv").waitFor({ state: "detached" });
    await p.locator(".bv-post").nth(1).waitFor();
    out.posts = await posts();
    out.legibles = await seLee(".bv-post .bv-boton");
    out.guardados = await p.locator(".bv-guardados span").innerText();
    out.sinCartas = await p.locator(".cj-sub.cj-sin:visible").count();
    out.marcaPost = await p.locator(".bv-post-marca b").innerText();
    out.logoPost = await p.locator(".bv-post-marca .bv-logo").count();
    out.rotuloPaso = await p.locator('.bv-post[data-post="primer_paso"] .bv-rotulo').evaluate((n) => n.textContent);
    await foto("8-feed");
    await p.locator(".bv-guardados button").click();
    out.vistaObjetivos = await p.evaluate(() => sessionStorage.getItem("sb-vista"));
    await p.locator('[data-view="cartas"]:visible').first().click();
    await p.locator(".bv-post button", { hasText: "Sí, es esta" }).click();
    await p.waitForFunction(() => document.querySelectorAll(".bv-post").length === 1);
    await p.reload();
    await listo();
    out.otraVez = await p.locator(".bv").count();
    await p.locator('[data-view="cartas"]:visible').first().click();
    await p.locator(".bv-post").first().waitFor();
    out.sinMarca = await posts();
    // La conversación se crea y lo siguiente se corta: repetir no abre otra.
    let cortes = 0;
    await p.route("**/api/bienvenida/piezas/**", (r) => (cortes++ ? r.continue() : r.abort()));
    const encargar = p.locator(".bv-post button", { hasText: "Encargárselo a Claude" });
    await encargar.click();
    await p.locator(".bv-posts .bv-error").waitFor();
    await encargar.click();
    await p.locator(".turno").first().waitFor();
    out.conversaciones = await p.evaluate(async () => (await (await fetch("/api/sesiones")).json()).length);
  }

  if (caso === "ingles") {
    out.inicio = [await titulo(), await p.locator('[data-hallado="claude"] small').innerText(), await boton()];
    await p.locator('[data-f="elegir"]').click();
    const busca = p.locator(".bv-busca");
    await busca.waitFor();
    const texto = (sel) => p.locator(sel).innerText();
    out.lista = [await titulo(), await texto(".bv-proyectos .bv-sub"), await busca.getAttribute("placeholder"), await texto(".bv-cuantos"),
      await texto('[data-f="anterior"]'), await texto(".bv-pagina"), await texto('[data-f="siguiente"]'), await p.locator(".bv-paginas").getAttribute("aria-label")];
    await busca.fill("mi-tienda");
    await p.locator(".bv-proyecto", { hasText: "mi-tienda" }).click();
    out.legal2 = await p.locator(".bv-legal").allInnerTexts().then((t) => t.join(" "));
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    out.boton = await boton();
    await foto("en-salto");
    await p.locator(principal).click();
    await p.locator(".bv-post").nth(1).waitFor();
    out.posts = await posts();
  }

  if (caso === "sinmarca") {
    await abrirTienda("blog");
    await p.locator('[data-f="analizar"]').click();
    await p.locator('[data-f="objetivos"]').waitFor();
    out.sinEsperar = await p.locator(".bv-pie .bv-nota").count(); // aún se preparan los objetivos
    out.rotulo = await p.locator(".bv-marca .bv-dibujo span").innerText();
    out.inicial = await p.locator(".bv-marca .bv-inicial").innerText();
    // Que llegue el logo no mueve nada: ni el logo, ni el nombre, ni el botón.
    const sitios = () => p.evaluate(() => [".bv-logo", "h1", ".bv-pie .bv-boton"].map((s) => Math.round(document.querySelector(`.bv ${s}`).getBoundingClientRect().top)));
    await p.waitForTimeout(300); // la pantalla acaba de emerger
    out.antes = await sitios();
    await foto("sin-marca");
    await p.locator(".bv-marca img.bv-logo").waitFor();
    out.dibujo = await p.locator(".bv-dibujo").innerText();
    out.despues = await sitios();
    await foto("logo-dibujado");
    const viejo = await p.locator(".bv-marca img.bv-logo").getAttribute("src");
    // Una consulta de antes de pedir otro contesta mientras se pide: no es que haya fallado.
    await p.route("**/api/bienvenida?scope=*", async (r) => { const x = await r.fetch(); await new Promise((ok) => setTimeout(ok, 600)); await r.fulfill({ response: x }); });
    await p.route("**/api/bienvenida/logo/*", async (r) => { if (r.request().method() === "POST") await new Promise((ok) => setTimeout(ok, 1200)); await r.continue(); });
    await p.waitForRequest("**/api/bienvenida?scope=*");
    await p.locator('[data-f="otro-logo"]').click();
    await p.waitForFunction((v) => { const n = document.querySelector(".bv-marca img.bv-logo"); return n && n.getAttribute("src") !== v; }, viejo);
    out.otroLogo = await p.locator(".bv-marca img.bv-logo").evaluate((n) => n.complete || n.decode().then(() => true));
    out.linea = await p.locator(".bv-dibujo").innerText();
    await quitar("**/api/bienvenida?scope=*");
    await quitar("**/api/bienvenida/logo/*");
    await p.locator(principal).waitFor();
    await p.waitForFunction(() => !document.querySelector(".bv-pie .bv-nota"));
    const quieto = await sitios();
    await p.locator('[data-f="otro-logo"]').click(); // al modelo ya no le queda ninguno
    await p.locator(".bv-dibujo", { hasText: "No me ha salido." }).waitFor();
    out.trasFallar = JSON.stringify(await sitios()) === JSON.stringify(quieto);
    await foto("logo-fallido");
    await aObjetivos();
    await p.locator(principal).click();
    await p.locator(".bv-post").first().waitFor();
    out.pregunta = await p.locator('.bv-post[data-post="marca"] h3').innerText();
    await p.locator(".bv-post button", { hasText: "Mejorarla" }).click();
    await p.waitForFunction(() => sessionStorage.getItem("sb-vista") === "p-lanza-tu-marca");
    await p.locator('[data-view="cartas"]:visible').first().click();
    await p.locator(".bv-post").first().waitFor();
    out.trasMejorar = await posts();
    await p.locator(".bv-post button", { hasText: "Ahora no" }).click();
    await p.locator(".bv-post").waitFor({ state: "detached" });
    await p.reload();
    await listo();
    out.trasAhoraNo = await p.locator(".bv-post").count();
  }

  if (caso === "llena") {
    const [recarga, carpetaVacia] = marca.split("|"); // el sexto argumento: si recarga y qué carpeta elige
    const falla = () => p.locator('[data-f="primero"]').waitFor();
    await p.locator('[data-f="elegir"]').click();
    await p.locator(".bv-filas li", { hasText: "notas" }).locator("button").first().click();
    await p.locator('[data-f="analizar"]').click();
    await p.locator('[data-f="objetivos"], [data-f="primero"]').first().waitFor();
    if (await p.locator('[data-f="objetivos"]').count()) await p.locator('[data-f="objetivos"]').click();
    await falla();
    fs.writeFileSync(`${carpetaVacia}/privado.py`, "CLIENTE='Ejemplo SA'\n");
    if (recarga === "recarga") { await p.reload(); await listo(); await falla(); }
    await p.locator('[data-f="primero"]').click();
    await p.locator(".bv-plegado").waitFor();
    out.despues = [await titulo(), await p.locator(".bv-legal").allInnerTexts().then((t) => t.join(" "))];
    // Echarse atrás no es dar el permiso: «Volver a analizar» vuelve a enseñarlo.
    await p.locator(".bv-atras").click();
    await p.locator(".bv-plegado").waitFor({ state: "detached" });
    const seguir = p.locator('[data-f="continuar"]');
    if (await seguir.count()) await seguir.click();
    else await p.locator(".bv-filas li", { hasText: "notas" }).locator("button").first().click();
    await p.locator('[data-f="primero"], .bv-plegado').first().waitFor();
    if (await p.locator('[data-f="primero"]').count()) await p.locator('[data-f="primero"]').click();
    await p.locator(".bv-plegado").waitFor();
    out.trasAtras = await titulo();
  }

  if (caso === "logotarde") { // el logo llega cuando ya está en el Feed
    await abrirTienda("blog");
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    await p.locator(principal).click();
    const post = '.bv-post[data-post="marca"]';
    await p.locator(post).waitFor();
    out.alEntrar = await p.locator(`${post} img.bv-logo`).count();
    await foto("feed-sin-logo");
    const si = p.locator(`${post} button`, { hasText: "Sí, es esta" });
    await si.focus();
    await p.locator(`${post} img.bv-logo`).waitFor();
    out.pintado = await p.locator(`${post} img.bv-logo`).evaluate((n) => n.complete || n.decode().then(() => true));
    out.foco = await si.evaluate((n) => n === document.activeElement);
    await foto("feed-con-logo");
    let consultas = 0; // con el logo puesto, ya no se pregunta más
    p.on("request", (r) => { if (r.url().includes("/api/bienvenida?scope=")) consultas++; });
    await p.waitForTimeout(2500);
    out.consultas = consultas;
  }

  if (caso === "vacio") {
    const idioma = marca; // el sexto argumento: en qué idioma corre
    const fila = (nombre) => p.locator(".bv-fila-carpeta", { hasText: nombre });
    const atras = () => p.locator('[data-f="atras"]').click();
    const aviso = () => p.locator('[data-f="analizar"]').waitFor();
    out.tituloInicio = await titulo();
    await foto(`${idioma}-sin-proyectos-1`);
    await p.locator('[data-f="elegir"]').click();
    await fila("notas").waitFor();
    out.vacio = await titulo();
    out.carpetas = await p.locator(".bv-fila-carpeta b").allInnerTexts();
    out.botonCrear = await aLaVista('[data-f="nueva"]');
    out.principal = await boton();
    out.sinEscribir = await p.locator('[data-f="ruta"]').isVisible();
    out.medidas = await medidas();
    const sobra = () => p.locator(".bv-cuerpo").evaluate((n) => n.scrollHeight - n.clientHeight);
    out.sobra = [await sobra()];
    out.rutaALaVista = await aLaVista('[data-f="otra"]');
    await foto(`${idioma}-carpetas`);
    // Un nombre suelto no llega al permiso: se dice y se ofrece crear la carpeta.
    await p.locator('[data-f="otra"]').click();
    await p.locator('[data-f="ruta"]').fill("sock shop");
    // Sin enviar nada: el botón principal ya dice lo que hará, y no hay otro al lado.
    out.alEscribir = [await boton(), await p.locator('[data-f="usar"]').count()];
    await p.locator('[data-f="ruta"]').press("Enter");
    const ayuda = p.locator('.bv-otra [role="status"]');
    await ayuda.waitFor();
    const visto = async () => [await aLaVista('.bv-otra [role="status"]'), await aLaVista('[data-f="crear-suelto"]')];
    const conBoton = await visto();
    // Nada se corta bajo la cabecera: el título entero y sin desplazar.
    out.sueltoCabe = [await sobra(), await aLaVista(".bv h1")];
    await foto(`${idioma}-nombre-suelto`);
    // Con Intro, desde arriba, igual.
    await p.locator(".bv-cuerpo").evaluate((n) => { n.scrollTop = 0; });
    await p.locator('[data-f="ruta"]').fill("sock shops");
    await p.locator('[data-f="ruta"]').press("Enter");
    await p.locator('[data-f="crear-suelto"]', { hasText: "sock shops" }).waitFor();
    const conIntro = await visto();
    out.avisoALaVista = [conBoton[0], conIntro[0]];
    out.crearALaVista = [conBoton[1], conIntro[1]];
    await p.locator('[data-f="ruta"]').fill("sock shop");
    await p.locator('[data-f="crear-suelto"]', { hasText: /sock shop(?!s)/ }).waitFor();
    out.suelto = [await titulo(), await ayuda.innerText(), await p.locator('[data-f="analizar"]').count()];
    out.sinRinas = [await p.locator(".bv-error:visible").count(), await p.locator('[data-f="usar"]').count(), await p.locator('[data-f="otra"]').isVisible()];
    out.ofrece = await p.locator('[data-f="crear-suelto"]').innerText();
    // Al corregir no vuelve ningún rojo: ni de un nombre a una ruta, ni tras una ruta mala.
    const rojos = () => p.locator(".bv-otra .bv-error:visible").count();
    const ruta = p.locator('[data-f="ruta"]');
    await ruta.fill("~/proyectos");
    out.corregida = [await rojos()];
    await ruta.fill("/no/existe");
    await ruta.press("Enter");
    await p.locator(".bv-otra .bv-error").waitFor();
    await ruta.fill("/no/exist");
    out.corregida.push(await rojos());
    await ruta.fill("");
    out.corregida.push(await rojos());
    await ruta.fill("sock shop");
    await ruta.press("Enter");
    await p.locator('.bv-otra [role="status"]').waitFor();
    out.principalSuelto = await boton(); // crearla es el botón principal, no un texto suelto
    // Buscando con el aviso puesto: el recuento se ve, y al borrar el buscador sigue ahí.
    const cabe = async () => [await sobra(), await aLaVista(".bv h1")];
    const filtro = p.locator('[data-f="filtro"]');
    out.sueltoBusca = [];
    await p.locator('[data-f="ruta"]').fill(""); // borrado: vuelve todo
    out.plegado = await filtro.isVisible();
    await filtro.fill("zzz");
    await p.locator('[data-f="ruta"]').fill("sock shop");
    await p.locator('[data-f="ruta"]').press("Enter");
    await p.locator('.bv-otra [role="status"]').waitFor();
    out.sueltoBusca.push(await p.locator(".bv-cuantos").isVisible(), ...(await cabe()));
    await filtro.fill("");
    out.sueltoBusca.push(await filtro.isVisible());
    // Dentro de una carpeta, con un nombre suelto, tampoco se corta nada.
    await p.locator(".bv-filas li", { hasText: "proyectos" }).locator(".bv-dentro").click();
    await fila("blog").waitFor();
    await p.locator('[data-f="otra"]').click();
    await p.locator('[data-f="ruta"]').fill("sock shop");
    await p.locator('[data-f="ruta"]').press("Enter");
    await p.locator('.bv-otra [role="status"]').waitFor();
    out.sueltoDentro = await cabe();
    await foto(`${idioma}-dentro-suelto`);
    await p.locator('[data-f="subir"]').click();
    await fila("notas").waitFor();
    // Mirar dentro de una, subir y elegirla pulsando.
    await p.locator(".bv-filas li", { hasText: "proyectos" }).locator(".bv-dentro").click();
    await fila("blog").waitFor();
    out.dentro = await p.locator(".bv-lugar .bv-camino").innerText();
    out.subir = await p.locator('[data-f="subir"]').innerText();
    out.sobra.push(await sobra());
    await foto(`${idioma}-dentro`);
    // Con una sola a la vista, el recuento va en singular.
    await p.locator('[data-f="filtro"]').fill("recib");
    out.una = await p.locator(".bv-cuantos").innerText();
    await p.locator('[data-f="filtro"]').fill("");
    await p.locator('[data-f="subir"]').click();
    await fila("notas").click();
    await aviso();
    out.tituloAviso = await titulo();
    await atras();
    // Crear una nueva poniéndole nombre.
    await p.locator('[data-f="nueva"]').click();
    await p.locator('[data-f="nombre"]').fill("notas");
    await p.locator('[data-f="crear"]').click();
    await p.locator(".bv-error").waitFor();
    out.repetida = await p.locator(".bv-error").innerText();
    await p.locator('[data-f="nombre"]').fill("sock shop");
    await foto(`${idioma}-nombrar`);
    await p.locator('[data-f="crear"]').click();
    await aviso();
    out.tituloNueva = await titulo();
    out.coste = await p.locator(".bv-legal").nth(1).innerText();
    out.permisoVacia = [await p.locator(".bv-legal").first().innerText(), await boton(), await p.locator('[data-plegado="envio"], .bv-plegado').count()];
    await foto(`${idioma}-permiso-nueva`);
    // Si mientras tanto le meten algo, se enseña el permiso entero y no se envía nada.
    await p.route("**/api/bienvenida/carpetas/comprobar", async (r) => { const x = await r.fetch(); await r.fulfill({ response: x, json: { ...(await x.json()), vacia: false } }); });
    await p.locator('[data-f="analizar"]').click();
    await p.locator(".bv-plegado").waitFor();
    out.yaConAlgo = [await titulo(), await p.locator(".bv-legal").first().innerText()];
    await quitar("**/api/bienvenida/carpetas/comprobar");
    await atras();
    await fila("sock shop").waitFor();
    // Escribir la ruta sigue valiendo.
    await p.locator('[data-f="otra"]').click(); // al cambiar de carpeta se plegó
    await p.locator('[data-f="ruta"]').fill("~/notas");
    await p.locator('[data-f="usar"]').click();
    await aviso();
    out.escrita = await titulo();
    await atras();
    await salida().click();
    await p.locator(".pu").waitFor();
    out.guia = await p.locator(".pu").count();
    await p.reload();
    await listo();
    out.otraVez = await p.locator(".bv").count();
    await p.goto(`${base}?bienvenida`);
    await listo();
    out.conEnlace = await p.locator(".bv").count();
  }

  if (caso === "sinclaude" || caso === "fallo") {
    if (caso === "sinclaude") {
      out.inicio = await titulo();
      out.codigo = await p.locator(".bv-pie a").getAttribute("href");
      out.nadaMas = await p.locator("[data-hallado]").count();
      out.principal = await boton();
      out.salidaSinClaude = await aLaVista('[data-f="seguir"]');
      await foto("sin-claude-1");
      await p.locator('[data-f="comprobar"]').click();
      await p.waitForFunction(() => document.activeElement.tagName === "H1");
    }
    await abrirTienda();
    await p.locator('[data-f="analizar"]').click();
    await p.locator('[data-f="objetivos"]').click();
    await p.locator(".bv-error").waitFor();
    out.titulo = await titulo();
    out.error = await p.locator(".bv-error").innerText();
    out.objetivos = await p.locator(".bv-objetivo input").count();
    await foto(`${caso}-fallo`);
    if (caso === "sinclaude") {
      await p.locator(".bv-pie button", { hasText: "Abrir mi Feed" }).click();
      await p.locator(".bv-post").first().waitFor();
      out.posts = await posts();
    } else {
      await p.locator(".bv-pie button", { hasText: "Volver a analizar" }).click();
      await aObjetivos();
      out.despues = await titulo();
      out.objetivos = await p.locator(".bv-objetivo input").count();
    }
  }

  if (caso === "medias") { // recarga con el proyecto ya añadido en el PC y la respuesta aún sin llegar
    await abrirTienda();
    let soltar;
    const llegado = new Promise((ok) => { soltar = ok; });
    await p.route("**/api/proyectos", async (r) => { await r.fetch(); soltar(); });
    await p.locator('[data-f="analizar"]').click();
    await llegado;
    await p.reload();
    await listo();
    await quitar("**/api/proyectos");
    out.titulo = await titulo();
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    out.objetivos = await p.locator(".bv-objetivo input").count();
  }

  if (caso === "respuesta") { // la respuesta llegó y recargó antes de que arrancara el análisis: la lista pintada aún es la vieja
    await abrirTienda();
    await p.route("**/api/bienvenida/analizar", () => null);
    await p.locator('[data-f="analizar"]').click();
    await p.waitForFunction(() => JSON.parse(localStorage.getItem("sb.bienvenida")).scope);
    await p.reload();
    await listo();
    await quitar("**/api/bienvenida/analizar");
    await p.locator('[data-f="analizar"]').waitFor(); // la lista del PC llega después de pintar
    out.titulo = await titulo();
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    out.objetivos = await p.locator(".bv-objetivo input").count();
  }

  if (caso === "atascada") { // el primero se guarda y lo demás falla siempre
    await abrirTienda();
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    let n = 0;
    await p.route("**/api/bienvenida/piezas/**", (r) => (n++ ? r.fulfill({ status: 500, json: { error: "no va" } }) : r.continue()));
    await p.locator(principal).click();
    await p.locator(".bv-error").waitFor();
    out.salida = await salida().innerText();
    await p.reload();
    await listo();
    await p.locator('[data-f="aceptar"]').waitFor();
    out.trasRecargar = await salida().innerText();
    await salida().click();
    await p.locator(".bv").waitFor({ state: "detached" });
    out.fuera = await p.locator(".bv").count();
    await p.reload();
    await listo();
    out.otraVez = await p.locator(".bv").count();
  }

  if (caso === "dos") { // dos proyectos seguidos, y respuestas que llegan cuando ya está en otra cosa
    await abrirTienda();
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    await p.locator('.bv-o-pie button[aria-label^="Cambiar"]').first().click();
    await p.locator('[data-f="atras"]').click();
    await p.locator('[data-f="atras"]').click();
    await p.locator('[data-f="carpetas"]').click();
    out.sinRestos = await p.locator('[data-f="ruta"]').inputValue();
    await p.locator('[data-f="atras"]').click();
    await p.locator(".bv-proyecto", { hasText: "blog" }).click();
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    out.segundo = await p.locator(principal).isEnabled();
    // Recarga con la respuesta lenta, vuelve a la lista y elige el otro.
    let soltar;
    const espera = new Promise((ok) => { soltar = ok; });
    await p.route("**/api/bienvenida?scope=*", async (r) => { const x = await r.fetch(); await espera; await r.fulfill({ response: x }); });
    await p.reload();
    await listo();
    await p.locator('[data-f="atras"]').click();
    await p.locator(".bv-proyecto", { hasText: "Barro" }).or(p.locator(".bv-proyecto", { hasText: "mi-tienda" })).first().click();
    soltar();
    await p.waitForTimeout(500);
    out.tarde = await titulo();
    await p.locator('[data-f="atras"]').click();
    out.seguir = await p.locator('[data-f="continuar"]').count();
    await quitar("**/api/bienvenida?scope=*");
    // Sin red: escribir en la lista no se interrumpe.
    await p.route("**/api/bienvenida?scope=*", (r) => r.abort());
    await p.reload();
    await listo();
    await p.locator('[data-f="atras"]').click();
    await p.locator('[data-f="carpetas"]').click();
    await p.locator('[data-f="otra"]').click();
    await p.locator('[data-f="ruta"]').fill("~/notas");
    await p.waitForTimeout(2600);
    out.escribiendo = [await titulo(), await p.locator('[data-f="ruta"]').inputValue(), await p.evaluate(() => document.activeElement.dataset.f)];
    // Una carpeta mal escrita se puede corregir al volver.
    await p.locator('[data-f="usar"]').click();
    await p.locator('[data-f="analizar"]').waitFor();
    await p.locator('[data-f="atras"]').click();
    out.ruta = await p.locator('[data-f="ruta"]').inputValue();
    // La búsqueda falla, se repite y vuelve atrás antes de que acabe.
    await p.route("**/api/bienvenida/proyectos", (r) => r.abort());
    await quitar("**/api/bienvenida?scope=*");
    await p.reload();
    await listo();
    await p.locator('[data-f="atras"]').click();
    await p.locator('[data-f="atras"]').click(); // de los objetivos a la marca, y de ahí a la lista
    await p.locator('[data-f="buscar"]').waitFor();
    await quitar("**/api/bienvenida/proyectos");
    let acaba;
    const lenta = new Promise((ok) => { acaba = ok; });
    await p.route("**/api/bienvenida/proyectos", async (r) => { const x = await r.fetch(); await lenta; await r.fulfill({ response: x }); });
    await p.locator('[data-f="buscar"]').click();
    await p.locator('[data-f="atras"]').click();
    out.repite = [await titulo(), await p.locator('[data-f="elegir"]').isDisabled()];
    acaba();
    await p.locator('[data-f="elegir"]:enabled').waitFor();
    // Lo mismo desde el principio, con la primera pantalla ya vista.
    await quitar("**/api/bienvenida/proyectos");
    await p.route("**/api/bienvenida/proyectos", (r) => r.abort());
    await p.goto(`${base}?bienvenida`);
    await p.locator('[data-f="elegir"]:enabled').click();
    await p.locator('[data-f="buscar"]').waitFor();
    await quitar("**/api/bienvenida/proyectos");
    let fin;
    const otra = new Promise((ok) => { fin = ok; });
    await p.route("**/api/bienvenida/proyectos", async (r) => { const x = await r.fetch(); await otra; await r.fulfill({ response: x }); });
    await p.locator('[data-f="buscar"]').click();
    await p.locator('[data-f="atras"]').click();
    out.desdeElPrincipio = [await titulo(), await p.locator('[data-f="elegir"]').isDisabled()];
    fin();
    await p.locator('[data-f="elegir"]:enabled').waitFor();
  }

  if (caso === "mudo") { // una petición que no contesta nunca, en cada sitio donde se espera
    await p.addInitScript(() => { window.__sbEsperaMs = 3000; });
    // Deja sin contestar la primera petición a `patron` que cumpla `si`; lo que devuelve la contesta tarde. Con
    // `hecha`, el PC sí la cumple y lo que se pierde es la respuesta.
    const callar = async (patron, si = () => true, hecha = false) => {
      let muda = null;
      await p.route(patron, async (r) => {
        if (muda || !si()) return r.continue();
        if (hecha) await r.fetch();
        muda = r;
      });
      return (json) => muda.fulfill({ json }).catch(() => null); // ya cortada por la página: no hay a quién
    };
    await callar("**/api/bienvenida/proyectos");
    await callar("**/api/bienvenida");
    await p.reload();
    await listo();
    await p.locator('[data-f="comprobar"]').waitFor();
    out.inicio = [await titulo(), await p.locator(".bv-error").innerText()];
    await p.locator('[data-f="comprobar"]').click();
    await abrirTienda();
    await callar("**/api/bienvenida/analizar");
    await p.locator('[data-f="analizar"]').click();
    await p.locator(".bv-error").waitFor();
    out.analizar = [await p.locator(".bv-error").innerText(), await p.locator('[data-f="analizar"]').isEnabled()];
    // Recarga antes de que arrancara: pregunta por los proyectos. Las de antes a `/api/scopes` son de la app.
    let preguntado = false;
    p.on("request", (q) => { if (q.url().includes("/api/bienvenida?scope=")) preguntado = true; });
    const proyectos = await callar("**/api/scopes", () => preguntado);
    await p.reload();
    await listo();
    await p.locator('[data-f="reintentar"]').waitFor();
    out.mudo = [await titulo(), await aLaVista('[data-f="reintentar"]')];
    await foto("mudo");
    await p.locator('[data-f="reintentar"]').click();
    await p.locator('[data-f="analizar"]').waitFor();
    await proyectos([]); // tarde y diciendo que no está: no la devuelve al principio
    await p.waitForTimeout(500);
    out.tarde = [await titulo()];
    await callar("**/api/bienvenida?scope=*"); // la primera consulta de cómo va
    await p.locator('[data-f="analizar"]').click();
    await p.getByText("Tu ordenador no contesta. Sigo probando.").waitFor(); // lento no es «sin conexión»
    await aObjetivos();
    // Recarga en los objetivos: «Reintentar» sigue por ahí.
    const retomada = await callar("**/api/bienvenida?scope=*");
    await p.reload();
    await listo();
    await p.locator('[data-f="reintentar"]').click();
    await p.locator('[data-f="aceptar"]').waitFor();
    await retomada({ agentes: [], analisis: null });
    await p.waitForTimeout(500);
    out.tarde.push(await titulo());
    let piezas = 0;
    await callar("**/api/bienvenida/piezas/**", () => piezas++ === 1, true);
    await p.locator(principal).click();
    await p.locator(".bv-error").waitFor();
    out.aceptar = [await p.locator(".bv-error").innerText(), await salida().innerText()];
    await foto("mudo-aceptar");
    await p.locator(principal).click();
    await p.locator(".bv").waitFor({ state: "detached" });
  }

  if (caso === "pestanas") {
    const q = vigilar(await cx.newPage());
    await q.goto(base);
    await listo(q);
    await abrirTienda();
    await abrirTienda("mi-tienda", q);
    await p.locator('[data-f="analizar"]').click();
    await aObjetivos();
    await q.locator('[data-f="analizar"]').click();
    await aObjetivos(q);
    out.objetivos = await q.locator(".bv-objetivo input").count();
  }

  // Una ruta que aún está pidiendo al servidor cuando se cierra el navegador rompe el guion entero
  // («Request context disposed»). Ya está todo mirado: se sueltan antes, sin esperarlas.
  await p.unrouteAll({ behavior: "ignoreErrors" }); await p.context().close();
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
