// El `playwright` que reciben los guiones con SB_MOTOR=webkit (SB-930): su `chromium` lanza WebKit como un iPhone, sin
// tocar los guiones. Con el motor de serie no se carga: los guiones reciben el paquete de verdad.
const fs = require("fs");
const os = require("os");
const path = require("path");
const real = require(process.env.PLAYWRIGHT_NODE);

const IPHONE = real.devices["iPhone 13"];

// Lo que un iPhone pone y el guion no ha dicho. Una ventana ancha es Safari de escritorio: se queda como está.
const comoIphone = (opciones = {}) => {
  const ancho = opciones.viewport ? opciones.viewport.width : Infinity;
  if (ancho >= 761) return opciones;
  const { userAgent, deviceScaleFactor, isMobile, hasTouch } = IPHONE;
  return { userAgent, deviceScaleFactor, isMobile, hasTouch, ...opciones };
};

// El WebKit de Playwright en Linux da un micrófono simulado, pero no trae MediaRecorder (`typeof` es "undefined"); el
// de un iPhone sí. Sin él la web dice que no hay voz. Este suelta trozos de relleno: las pruebas usan un oído falso.
const grabadora = () => {
  // WebKit tira el objeto JS de `navigator.mediaDevices` al recoger basura, y con él el `getUserMedia` que el guion le
  // puso para contar pistas: se queda sujeto para que sea siempre el mismo.
  window.__mediaDevices = navigator.mediaDevices;
  // Al cerrar, este WebKit solo ejecuta `pagehide` si hay quien escuche `beforeunload`; sin él mata la página sin avisar
  // (ni lo que se escribe en localStorage queda).
  window.addEventListener("beforeunload", () => {});
  if (window.MediaRecorder) return;
  window.MediaRecorder = class extends EventTarget {
    static isTypeSupported(tipo) { return tipo.startsWith("audio/mp4"); }
    constructor(stream, opciones = {}) {
      super();
      Object.assign(this, { stream, mimeType: opciones.mimeType || "audio/mp4", state: "inactive" });
    }
    _lanzar(tipo, datos) {
      const e = Object.assign(new Event(tipo), datos);
      this.dispatchEvent(e);
      if (this["on" + tipo]) this["on" + tipo](e);
    }
    // Silencio en WAV (16 kHz, mono): el primer trozo lleva la cabecera, así que lo juntado se decodifica y dura lo
    // que se ha grabado.
    _trozo() {
      const ahora = performance.now(), ms = ahora - this._desde;
      this._desde = ahora;
      const datos = new Uint8Array(Math.max(1, Math.round(ms * 16)) * 2);
      this._lanzar("dataavailable", { data: new Blob(this._cabecera ? [this._cabecera, datos] : [datos], { type: this.mimeType }) });
      this._cabecera = null;
    }
    _reloj(ms) { clearInterval(this._t); if (ms) this._t = setInterval(() => this._trozo(), ms); }
    start(ms) {
      const c = new DataView(new ArrayBuffer(44));
      const letras = (en, t) => [...t].forEach((l, i) => c.setUint8(en + i, l.charCodeAt(0)));
      letras(0, "RIFF"); c.setUint32(4, 0xffffffff, true); letras(8, "WAVEfmt "); c.setUint32(16, 16, true);
      c.setUint16(20, 1, true); c.setUint16(22, 1, true); c.setUint32(24, 16000, true); c.setUint32(28, 32000, true);
      c.setUint16(32, 2, true); c.setUint16(34, 16, true); letras(36, "data"); c.setUint32(40, 0xffffffff, true);
      this._cabecera = c.buffer; this._desde = performance.now();
      this.state = "recording"; this._ms = ms; setTimeout(() => this._lanzar("start"), 0); this._reloj(ms); }
    pause() { this.state = "paused"; this._reloj(0); }
    resume() { this._desde = performance.now(); this.state = "recording"; this._reloj(this._ms); }
    requestData() { setTimeout(() => this._trozo(), 0); }
    stop() {
      if (this.state === "inactive") return;
      this.state = "inactive";
      this._reloj(0);
      setTimeout(() => { this._trozo(); this._lanzar("stop"); }, 0);
    }
  };
};

// Cada contexto es un perfil de disco, como el Safari de siempre. El contexto efímero de `newContext` se porta como la
// navegación privada: no guarda un Blob en IndexedDB («Error preparing Blob/File data»), y ahí va el audio del dictado.
// Lo que Playwright cuenta como error de la página en WebKit y no lo es (visto en SB-930):
// - Una petición a la propia web que corta una recarga sale como `pageerror` «… due to access control checks», sin que
//   salten `onerror` ni `unhandledrejection`.
// - «ResizeObserver loop …» es un aviso del navegador (`web/errores.js` tampoco lo cuenta).
// - Safari no conoce `interactive-widget` (el teclado de Android) y lo avisa en la consola de cada carga.
const ruidoDeError = (e, pagina) => {
  const texto = `${e.name}:/${e.message}`;
  if (/ResizeObserver loop/.test(e.message) || texto.includes(AISLADO)) return true;
  return /due to access control checks/.test(texto) && e.message.startsWith("/" + new URL(pagina.url()).host + "/");
};
// - El bloqueo de service workers de Playwright se queja en cada marco aislado (`sandbox` sin `allow-same-origin`).
const AISLADO = "Service Worker is disabled because the context is sandboxed";
const ruidoDeConsola = (m) => m.text().includes('"interactive-widget" not recognized') || m.text().includes(AISLADO);

const filtrar = (pagina) => {
  const escuchar = pagina.on.bind(pagina);
  pagina.on = (que, fn) => {
    if (que === "pageerror") return escuchar(que, (e) => { if (!ruidoDeError(e, pagina)) fn(e); });
    if (que === "console") return escuchar(que, (m) => { if (!ruidoDeConsola(m)) fn(m); });
    return escuchar(que, fn);
  };
};

const abrirContexto = async (arranque, opciones = {}) => {
  // Un perfil persistente no admite `storageState` al nacer: se le pone después.
  // Sin service worker salvo que el guion lo pida: con uno registrado (aunque no tenga `fetch`), este WebKit deja de
  // pasar las peticiones por `page.route` y las pruebas que cortan o retrasan el PC no cortan nada.
  const { storageState, ...resto } = { serviceWorkers: "block", ...opciones };
  // El perfil persistente no conoce `clipboard-write` y falla al abrir la primera página.
  if (resto.permissions) resto.permissions = resto.permissions.filter((p) => p !== "clipboard-write");
  const perfil = fs.mkdtempSync(path.join(os.tmpdir(), "sb-webkit-"));
  const contexto = await real.webkit.launchPersistentContext(perfil, { ...arranque, ...comoIphone(resto) });
  contexto.on("close", () => fs.rmSync(perfil, { recursive: true, force: true }));
  await contexto.addInitScript(grabadora);
  if (storageState) {
    await contexto.addCookies(storageState.cookies);
    await contexto.addInitScript((origenes) => {
      const suyo = origenes.find((o) => o.origin === location.origin);
      for (const { name, value } of suyo ? suyo.localStorage : []) if (localStorage.getItem(name) === null) localStorage.setItem(name, value);
    }, storageState.origins);
  }
  contexto.on("page", filtrar);
  // El perfil nace con una pestaña en blanco que ningún guion pidió. Se queda abierta, escondida: si se cierra la última,
  // el navegador se apaga sin ejecutar la salida de la página (`pagehide`), que es lo que mandan algunas pruebas.
  const enBlanco = contexto.pages();
  const todas = contexto.pages.bind(contexto);
  contexto.pages = () => todas().filter((p) => !enBlanco.includes(p));
  return contexto;
};

const launch = async (opciones = {}) => {
  // `args`, `channel` e `ignoreDefaultArgs` son banderas de Chromium.
  const { args, channel, ignoreDefaultArgs, ...arranque } = opciones;
  const abiertos = new Set();
  const newContext = async (o) => {
    const contexto = await abrirContexto(arranque, o);
    abiertos.add(contexto);
    contexto.on("close", () => abiertos.delete(contexto));
    return contexto;
  };
  const newPage = async (o) => {
    const contexto = await newContext(o);
    const pagina = await contexto.newPage();
    pagina.on("close", () => contexto.close().catch(() => {}));
    return pagina;
  };
  return { newContext, newPage, contexts: () => [...abiertos], close: async () => { await Promise.all([...abiertos].map((c) => c.close())); } };
};

module.exports = { ...real, chromium: { launch } };
