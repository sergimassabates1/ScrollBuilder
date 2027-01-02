"use strict";
// Si el navegador está en español o inglés y la app en el otro, una línea tras entrar lo ofrece (SB-938).
// Se contesta una vez por dispositivo. La línea va abajo, en un hueco que le deja el contenido: no tapa ni desplaza.
// Los textos van en el idioma del NAVEGADOR, no en el de la app: por eso llevan `/*id*/`, para que el
// servidor no los traduzca al servir este fichero (ADR-045).
(function () {
  const CLAVE = "sb.idioma.oferta";
  const TEXTOS = {
    es: {
      nombre: /*id*/"Idioma",
      pregunta: /*id*/"¿Prefieres Scroll Builder en español?",
      nota: /*id*/"Se cambia en todos tus dispositivos.",
      si: /*id*/"Cambiar",
      no: /*id*/"No, gracias",
      fallo: /*id*/"No se pudo cambiar el idioma.",
    },
    en: {
      nombre: /*id*/"Language",
      pregunta: /*id*/"Would you rather use Scroll Builder in English?",
      nota: /*id*/"This changes it on all your devices.",
      si: /*id*/"Change",
      no: /*id*/"No, thanks",
      fallo: /*id*/"Couldn’t change the language.",
    },
  };

  const suyo = String(navigator.language || "").toLowerCase().split("-")[0];
  const deLaApp = document.documentElement.lang === "en" ? "en" : "es";
  const leer = () => { try { return localStorage.getItem(CLAVE); } catch (_) { return null; } };
  const contestar = (valor) => { try { localStorage.setItem(CLAVE, valor); } catch (_) { /* sin almacenamiento: vale para esta visita */ } };
  if (!Object.hasOwn(TEXTOS, suyo) || suyo === deLaApp || leer() !== null) return;

  const { api, h } = window.SBN;
  const T = TEXTOS[suyo];
  const raiz = document.documentElement;
  const app = document.getElementById("root");
  let linea = null, contestada = false;

  const medir = new ResizeObserver(() => { if (linea) raiz.style.setProperty("--idioma-alto", `${linea.offsetHeight}px`); });

  function quitar() {
    if (!linea) return;
    medir.disconnect();
    linea.remove();
    linea = null;
    raiz.classList.remove("con-oferta-idioma");
    raiz.style.removeProperty("--idioma-alto");
  }

  async function cambiar(ev) {
    const boton = ev.currentTarget, fallo = linea.querySelector(".oi-fallo");
    boton.disabled = true;
    fallo.textContent = "";
    try {
      await api("/api/idioma", { metodo: "POST", cuerpo: { idioma: suyo } });
      contestar("si");
      location.reload();
    } catch (_) {
      boton.disabled = false;
      fallo.textContent = T.fallo;
    }
  }

  function crear() {
    return h("section", { class: "oi", lang: suyo, "aria-label": T.nombre },
      h("p", { class: "oi-texto" }, h("b", {}, T.pregunta), h("small", {}, T.nota), h("small", { class: "oi-fallo", role: "alert" })),
      h("div", { class: "oi-botones" },
        h("button", { class: "btn sm pri", type: "button", onclick: cambiar }, T.si),
        h("button", { class: "btn sm", type: "button", onclick: () => { contestada = true; contestar("no"); quitar(); } }, T.no)));
  }

  // Solo con la app ya cargada y a la vista: ni en la entrada ni encima de la bienvenida.
  function revisar() {
    const toca = !contestada && leer() === null && raiz.dataset.sbListo === "1" && !app.hidden && !(window.SBBV && window.SBBV.activa());
    if (!toca) { quitar(); return; }
    if (linea) return;
    linea = crear();
    document.body.append(linea);
    raiz.classList.add("con-oferta-idioma");
    medir.observe(linea);
  }

  const mirar = new MutationObserver(revisar);
  mirar.observe(raiz, { attributes: true, attributeFilter: ["data-sb-listo"] });
  mirar.observe(app, { attributes: true, attributeFilter: ["hidden"] });
  mirar.observe(document.body, { childList: true }); // la bienvenida entra y sale de <body>
  window.addEventListener("storage", revisar); // contestada en otra pestaña
  revisar();
})();
