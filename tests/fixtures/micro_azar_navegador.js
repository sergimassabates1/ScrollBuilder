// Secuencias al azar (con semilla) sobre la hoja del micrófono con voz de nube. Cada trozo de texto, tecleado o
// dictado, lleva la marca del proyecto para el que se escribió. Uso: node micro_azar_navegador.js <playwright> <url>
// <carpeta> <semilla> <secuencias> [vivo|tarde]. Con `vivo`, el texto llega mientras se habla; con `tarde`,
// los proyectos tardan en llegar y se empieza a dictar sin ellos. Última línea: JSON con las marcas puestas y dónde han acabado las que no salieron.
const { chromium } = require(process.argv[2]);
const [base, , semilla, cuantas, modo] = process.argv.slice(3);
const vivo = modo === "vivo", tarde = modo === "tarde";
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const PROYECTOS = { demo: "Guardería Sol", taller: "Taller Ruiz", olivar: "Olivar" };
let s = Number(semilla);
const azar = () => { s = (s + 0x6d2b79f5) | 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const uno = (lista) => lista[Math.floor(azar() * lista.length)];

(async () => {
  const b = await chromium.launch({ args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--disable-audio-output"] });
  const out = { errores: [], marcas: [], pasos: [] };
  const ctx = await b.newContext({ permissions: ["microphone"], serviceWorkers: "block", viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true });
  // El id de cada grabación lleva delante el proyecto que la hoja enseña al empezarla: así su transcripción trae su marca.
  await ctx.addInitScript((nombres) => {
    const real = crypto.randomUUID.bind(crypto);
    crypto.randomUUID = () => {
      const chip = document.querySelector('.mic-proys [aria-checked="true"]');
      const p = chip && (Object.entries(nombres).find(([, n]) => n === chip.textContent) || ["ninguno"])[0];
      return p ? `${p}-${real()}` : real();
    };
  }, PROYECTOS);
  const p = await ctx.newPage();
  p.setDefaultTimeout(20000);
  p.on("pageerror", (e) => out.errores.push(e.message));
  let espera = 150, rechazar = false, pendientes = 0, n = 0;
  const dictados = new Map();
  const json = (route, status, cuerpo) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(cuerpo) }).catch(() => null);
  await p.route(/\/api\/voz\/(preparar|parcial|transcribir)/, async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname.endsWith("preparar")) return json(route, 200, { en_vivo: !!vivo, refinar: [] });
    if (u.pathname.endsWith("parcial") && !vivo) return json(route, 501, { error: "nube" });
    const id = u.searchParams.get("id");
    if (!dictados.has(id)) {
      const marca = `voz${++n}en${id.split("-")[0]}`;
      dictados.set(id, marca);
      out.marcas.push(marca);
    }
    pendientes++;
    await dormir(espera);
    pendientes--;
    // La palabra se oye al principio; pedido desde pasado ese corte, silencio. También al transcribir de una vez, como el PC.
    const oida = Number(u.searchParams.get("desde") || 0) < 0.4 ? dictados.get(id) : "";
    if (!u.pathname.endsWith("parcial")) return json(route, 200, { texto: oida, idioma: "es", segundos: 1, modelo: "falso" });
    const palabras = oida ? [{ ini: 0, fin: 0.4, texto: oida }] : [];
    return json(route, 200, { palabras, pausas: [], segundos: 1.4, idioma: "es", idioma_fijo: true });
  });
  await p.route(/\/api\/sesiones/, async (route) => {
    if (route.request().method() !== "POST" || !rechazar) return route.continue().catch(() => null);
    rechazar = false;
    await dormir(uno([50, 900]));
    return json(route, 400, { error: "no" });
  });
  if (tarde) await p.route(/\/api\/scopes(\?|$)/, async (route) => { await dormir(1500); await route.continue().catch(() => null); });
  await p.goto(base);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  await p.waitForSelector(".bb-mic");
  const preparar = () => p.evaluate(() => {
    window.SBN_VOZ_CONTINUA.posible = () => false;
    window.SBT.proyectoVisto = () => window.__visto;
  });
  await preparar();

  let quedan = Object.keys(PROYECTOS);
  const abierta = () => p.evaluate(() => document.documentElement.classList.contains("mic-abierto"));
  const estado = () => p.evaluate(() => { const c = document.querySelector(".mic-hoja .voz-caja"); return c ? c.dataset.voz : ""; });
  const chip = () => p.evaluate(() => { const c = document.querySelector('.mic-proys [aria-checked="true"]'); return c ? c.textContent : ""; });
  const toca = (sel) => p.locator(sel).first().click({ timeout: 1500 }).then(() => true, () => false);
  const cerrar = async () => { if (await abierta()) await p.keyboard.press("Escape"); }; // la X tira la nota: aquí nada se puede perder
  const acciones = {
    abrir: async () => {
      await cerrar();
      await p.evaluate((x) => { window.__visto = x; }, uno(quedan));
      await toca(".bb-mic");
      await dormir(uno([120, 350, 700]));
      if ((await estado()) === "reposo") await toca(".mic-hoja .mic-pausa"); // con borrador no graba solo: se pide dictar
    },
    teclear: async () => {
      if (!(await abierta())) return;
      const quien = await chip();
      const marca = `tec${++n}en${(Object.entries(PROYECTOS).find(([, v]) => v === quien) || ["ninguno"])[0]}`;
      const ta = p.locator(".mic-hoja textarea");
      const puesta = await ta.evaluate((t, m) => {
        if (t.readOnly) return false;
        if (!t.getClientRects().length) { t.value += ` ${m} `; t.dispatchEvent(new Event("input", { bubbles: true })); return true; } // grabando no está a la vista
        t.focus(); t.setSelectionRange(t.value.length, t.value.length);
        const ok = document.execCommand("insertText", false, ` ${m} `);
        t.blur(); return ok && t.value.includes(m);
      }, marca);
      if (puesta) out.marcas.push(marca);
    },
    dictar: async () => { if ((await abierta()) && (await estado()) === "reposo") { await toca(".mic-hoja .mic-pausa"); await dormir(400); } },
    parar: async () => { if ((await abierta()) && (await estado()) === "grabando") { await dormir(350); await toca(".mic-hoja .mic-onda"); await p.evaluate(() => document.activeElement.blur()); } },
    enviar: async () => { if (await abierta()) { await dormir(uno([150, 650, 650])); await toca(".mic-hoja .mic-enviar"); } },
    pausa: async () => { await dormir(uno([900, 1800])); },
    cerrar,
    vista: async () => { await toca(`.bbar [data-view="${uno(["cartas", "directo"])}"]`); },
    lenta: async () => { espera = uno([150, 1200, 2500]); },
    rechazo: async () => { rechazar = true; },
    chip: async () => {
      // La persona cambia de proyecto con el cuadro vacío y el micro parado.
      if (!(await abierta()) || (await estado()) !== "reposo" || (await p.locator(".mic-hoja textarea").inputValue())) return;
      await toca(`.mic-hoja .chip:has-text("${PROYECTOS[uno(quedan)]}")`);
    },
    recuperar: async () => {
      const nombres = quedan.map((k) => PROYECTOS[k]);
      const filas = p.locator(".mic-ap:visible");
      for (let i = 0; i < (await filas.count()); i++) {
        const t = await filas.nth(i).textContent().catch(() => "");
        if (!nombres.some((x) => t.includes(x)) && !t.includes("Sin proyecto")) continue;
        await filas.nth(i).locator(".btn").click({ timeout: 1500 }).catch(() => null);
        return;
      }
    },
  };
  // Lo de cada día entero: abrir, dictar, esperar el texto y enviarlo.
  acciones.pedir = async () => { await acciones.abrir(); await acciones.parar(); await dormir(uno([300, 1600])); await acciones.enviar(); };
  const BOLSA = ["abrir", "abrir", "teclear", "teclear", "teclear", "dictar", "dictar", "parar", "parar", "enviar", "enviar", "enviar", "cerrar", "cerrar", "vista", "lenta", "rechazo", "chip", "recuperar", "recuperar", "enviar", "pausa", "pausa", "pedir", "pedir", "pedir"];
  const total = Number(cuantas);
  const quitaEn = Math.floor(total * (0.4 + azar() * 0.4));
  for (let i = 0; i < total; i++) {
    if (i === quitaEn) {
      // Se quita un proyecto, quizá con cosas suyas a medias.
      await p.evaluate(async () => { await window.SBN.api("/api/proyectos/taller", { metodo: "DELETE" }); await window.SBN.proyectosCambiados(); });
      quedan = quedan.filter((k) => k !== "taller");
      out.pasos.push(`${i}: quitar taller`);
    }
    const hechos = [];
    for (let j = 0; j < 5; j++) {
      const a = j ? uno(BOLSA) : "abrir";
      hechos.push(a);
      await acciones[a]();
      await dormir(uno([30, 100, 250]));
    }
    out.pasos.push(`${i}: ${hechos.join(" ")} [${await abierta()} ${await estado()} ${await chip()} ${out.marcas.length}]`);
  }
  // Todo se asienta: nada graba, nada espera al PC.
  espera = 50; rechazar = false;
  await cerrar();
  await dormir(3000);
  for (let i = 0; i < 60 && pendientes; i++) await dormir(250);
  await dormir(1500);
  Object.assign(out, await p.evaluate(() => ({
    borrador: (document.querySelector(".mic-hoja textarea") || {}).value || "",
    aparte: window.SBN.apartados.lista().map((i) => i.texto),
    pendiente: [...document.querySelectorAll("#pend-envio .pend-txt")].map((n) => n.textContent),
  })));
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
