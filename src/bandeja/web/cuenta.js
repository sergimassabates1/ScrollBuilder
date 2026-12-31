"use strict";
// La cuenta: el botón de la pantalla de entrada y la sección Ajustes → Cuenta (`cuentas.py`).
(function () {
  const { api, h, poner, enviarPendiente, olvidarPendiente, sinEnviar } = window.SBN;

  // --- pantalla de entrada --------------------------------------------------------------
  const caja = document.getElementById("login-cuenta");
  const login = document.getElementById("login");
  const error = document.getElementById("login-error");
  const boton = caja.querySelector("button");
  // «Abrir» en la lista de equipos trae `#cuenta`: entra sin tener que pulsar nada.
  let solo = location.hash === "#cuenta";
  if (solo) history.replaceState(null, "", location.pathname + location.search);

  async function entrar() {
    boton.disabled = true;
    error.textContent = "";
    try {
      const r = await fetch("/cuenta/entrar", { method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" }, body: "{}" });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.url) { location.assign(d.url); return; }
      error.textContent = d.error || "No se ha podido abrir tu cuenta. Entra con tu contraseña.";
    } catch (_) { error.textContent = "No llego al equipo. Prueba otra vez."; }
    boton.disabled = false;
  }
  boton.addEventListener("click", entrar);

  async function mirarLogin() {
    if (login.hidden) return;
    let d = {};
    try { d = await (await fetch("/cuenta", { credentials: "same-origin" })).json(); } catch (_) { /* sin cuenta: queda la contraseña */ }
    caja.hidden = d.vinculada !== true;
    // Solo entra sola cuando el servidor confirma que no hay sesión: llegando desde otra web, el formulario puede salir
    // pintado aunque la haya (la cookie no viaja con la página).
    if (!caja.hidden && solo && login.dataset.sinSesion) { solo = false; entrar(); }
  }
  new MutationObserver(mirarLogin).observe(login, { attributes: true, attributeFilter: ["hidden", "data-sin-sesion"] });
  window.addEventListener("pageshow", (ev) => { if (ev.persisted) boton.disabled = false; }); // vuelve con «atrás»
  mirarLogin();

  // --- Ajustes → Cuenta -------------------------------------------------------------------
  const SBAJ = window.SBAJ;
  if (!SBAJ || !SBAJ.anadir) return;
  const S = { d: null, error: "", ocupado: false, seguro: false, avisados: [] };
  const nodo = h("div", { class: "cta" });
  const texto = (t) => h("p", { class: "cta-t" }, t);
  const btn = (t, onclick, pri) => h("button", { class: `btn${pri ? " pri" : ""}`, type: "button", disabled: S.ocupado ? "" : null, onclick }, t);

  async function hacer(fn) {
    if (S.ocupado) return;
    S.ocupado = true; S.error = ""; pintar();
    try { await fn(); } catch (e) { S.error = e.status === 0 ? "Sin conexión con el PC." : (e.body && e.body.error) || "No se ha podido hacer. Prueba otra vez."; }
    S.ocupado = false; pintar();
  }
  const vincular = () => hacer(async () => { location.assign((await api("/api/cuenta/vincular", { metodo: "POST", errorPropio: true })).url); });
  const quitar = () => hacer(async () => {
    const r = await api("/api/cuenta/desvincular", { metodo: "POST", errorPropio: true });
    S.d = { ...S.d, ...r }; S.seguro = false; S.avisados = [];
    if (!r.avisado) S.error = "Quitada aquí, pero no llego al servicio de cuentas: quita también este equipo en tu lista de equipos.";
  });
  // Cerrar sesión aquí y ofrecer cerrar también la de la cuenta: con ella abierta, un clic volvería a entrar.
  // Antes sale lo que quede por enviar; si no puede, se avisa y el segundo toque lo borra de este dispositivo. Solo se
  // borra lo que ya iba en ese aviso, que sigue a la vista mientras cuente (`pintar`) y se olvida al volver a entrar en Cuenta.
  const salir = () => hacer(async () => {
    const quedan = await enviarPendiente();
    if (quedan.some((id) => !S.avisados.includes(id))) { S.avisados = quedan; return; }
    const r = await api("/logout", { metodo: "POST" });
    await olvidarPendiente(quedan);
    window.dispatchEvent(new Event("sb-olvidar")); // y lo escrito que otros guarden en el dispositivo
    try { localStorage.removeItem("sb-micro"); } catch (_) { /* lo pedido por voz, con su texto, no se queda en el móvil */ }
    location.assign(r.salirDe || "/");
  });
  const ajustar = (valor) => hacer(async () => { S.d = { ...S.d, ...(await api("/api/cuenta", { metodo: "PATCH", cuerpo: { pedirPassword: valor } })) }; });

  const ponerPassword = () => hacer(async () => {
    S.d = { ...S.d, ...(await api("/api/cuenta/password", { metodo: "POST", errorPropio: true, cuerpo: { password: S.nueva || "" } })) };
    S.nueva = "";
  });

  // Cómo se llega desde fuera: la dirección, lo que está haciendo el túnel automático o cómo activarlo.
  function fuera(d) {
    const f = d.fuera || {};
    if (f.paso) return h("p", { class: "cta-t", role: "status" }, `Preparando el acceso desde fuera: ${f.paso}…`);
    if (d.direccion) return texto(`Desde fuera: ${d.direccion}`);
    const aviso = f.sinTunel
      ? "Tu servicio de cuentas no abre túneles: activa un acceso en Ajustes → Acceso."
      : f.error || "Ahora solo se abre desde aquí.";
    return h("div", {}, texto(aviso),
      h("div", { class: "cta-b" }, btn(f.error ? "Reintentar" : "Abrir desde fuera", abrir, true)));
  }
  const abrir = () => hacer(async () => {
    const r = await api("/api/cuenta/acceso", { metodo: "POST", errorPropio: true });
    S.d = { ...S.d, ...r };
    if (!r.fuera) S.error = "Tienes un acceso a medias en Ajustes → Acceso: termínalo o quítalo.";
  });
  // Mientras se prepara, se mira cada 2 s para contar por dónde va.
  let reloj = null;
  function seguir() {
    clearTimeout(reloj);
    if (S.d && S.d.fuera && S.d.fuera.paso && nodo.isConnected) reloj = setTimeout(cargar, 2000);
  }

  function pintar() {
    seguir();
    const d = S.d;
    if (!d) { poner(nodo, S.error ? texto(S.error) : h("div", { class: "loading local" }, "Cargando…")); return; }
    const falta = d.vinculada && sinEnviar().some((id) => S.avisados.includes(id)); // lo que ya salió no se cuenta
    const err = h("p", { class: "error", role: "alert" }, S.error, S.error && falta ? " " : "", falta ? "Queda algo sin enviar. Si vuelves a pulsar «Cerrar sesión aquí», se borra de este dispositivo." : "");
    if (!d.vinculada) {
      poner(nodo,
        h("h3", {}, "Entra desde cualquier dispositivo"),
        texto("Vincula este equipo a tu cuenta (Google, GitHub o un código a tu correo) y ábrelo desde el móvil u otro ordenador, con tus proyectos y tu configuración."),
        texto("Tus proyectos y conversaciones no salen de aquí: la cuenta guarda tu correo, el nombre y la dirección de este equipo y cuándo se vincula y se usa."),
        d.pedirPassword ? null : texto("Quien entre en tu cuenta podrá usar este equipo: protégela con la verificación en dos pasos. Después puedes pedir también la contraseña aquí."),
        err, h("div", { class: "cta-b" }, btn("Vincular este equipo", vincular, true)));
      return;
    }
    if (d.sinPassword) { // creada entrando con la cuenta: sin contraseña no se puede quitar
      const nueva = h("input", { type: "password", id: "cta-nueva", autocomplete: "new-password", minlength: "12", value: S.nueva || "", oninput: (ev) => { S.nueva = ev.target.value; } });
      poner(nodo,
        h("h3", {}, d.correo || "Cuenta vinculada"),
        texto(`Este equipo («${d.equipo || "PC"}») está en tu cuenta.`),
        fuera(d),
        texto("Entras con tu cuenta. Si quieres entrar también sin ella, pon una contraseña."),
        h("label", { class: "cta-t", for: "cta-nueva" }, "Contraseña (12 o más)"),
        nueva, err,
        h("div", { class: "cta-b" }, btn("Guardar contraseña", ponerPassword, true),
          h("a", { class: "btn", href: d.servicio, target: "_blank", rel: "noopener" }, "Ver tus equipos ↗"),
          btn("Cerrar sesión aquí", salir)));
      return;
    }
    const casilla = h("input", { type: "checkbox", role: "switch", id: "cta-pass", onchange: (ev) => ajustar(ev.target.checked) });
    casilla.checked = d.pedirPassword; casilla.disabled = S.ocupado;
    poner(nodo,
      h("h3", {}, d.correo || "Cuenta vinculada"),
      texto(`Este equipo («${d.equipo || "PC"}») está en tu cuenta.`),
      fuera(d),
      h("label", { class: "cta-sw", for: "cta-pass" }, casilla, h("span", {}, h("b", {}, "Pedir la contraseña en un dispositivo nuevo"),
        h("small", {}, d.pedirPassword ? "Una sola vez por dispositivo. Protege este equipo si alguien entra en tu correo." : "Apagado: quien entre en tu correo o en tu Google puede usar este equipo."))),
      err,
      h("div", { class: "cta-b" },
        h("a", { class: "btn", href: d.servicio, target: "_blank", rel: "noopener" }, "Ver tus equipos ↗"),
        btn("Cerrar sesión aquí", salir),
        S.seguro ? btn("Sí, quitar este equipo", quitar) : btn("Quitar de mi cuenta", () => { S.seguro = true; pintar(); }),
        S.seguro ? btn("Cancelar", () => { S.seguro = false; pintar(); }) : null));
  }

  window.addEventListener("sb-cola", () => { if (S.avisados.length && nodo.isConnected) pintar(); });

  async function cargar() {
    try { S.d = await api("/api/cuenta"); S.error = ""; } catch (e) { S.error = "No se ha podido leer la cuenta."; }
    pintar();
  }
  // Solo hay sección si esta bandeja tiene servicio de cuentas.
  let puesta = false;
  async function sondear() {
    if (puesta || !window.SBN.dentro()) return;
    try { S.d = await api("/api/cuenta"); } catch (_) { return; }
    if (!S.d.activas || puesta) return;
    puesta = true;
    SBAJ.anadir({ id: "cuenta", nombre: "Cuenta", nodo, montar: () => { S.avisados = []; cargar(); } });
  }
  const montar = SBAJ.montar;
  SBAJ.montar = (donde) => { montar.call(SBAJ, donde); sondear(); };
})();
