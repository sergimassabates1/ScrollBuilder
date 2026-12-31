"use strict";
// Qué publicaciones del Feed no ha visto aún la persona: las que cuentan el título, el icono y los avisos. Lo visto lo
// guarda el PC (`feed_visto` en `/api/bandeja`) y vale para todos los dispositivos. Aquí vive la regla, sin DOM ni red:
// - al abrir el Feed se da por visto todo lo que hay (y lo que termina de llegar en los segundos siguientes);
// - lo que llega con el Feed ya abierto, solo cuando pasa por la pantalla;
// - y nada si no hay nadie delante: un Feed abierto en el PC no puede callar los avisos del móvil.
(function (root) {
  const RECIEN_MS = 10000, PRESENTE_MS = 60000;
  // `publicaciones()` → [{key, enPantalla()}] (una pregunta partida repite su clave) · `visto()` → claves del PC ·
  // `mirando()`: ¿el Feed está a la vista? · `enviar(claves)` → promesa.
  function crear({ publicaciones, visto, mirando, enviar, ahora = Date.now }) {
    const mias = new Set(); // ya enviadas: una lectura anterior al envío no las devuelve a «nuevas»
    let abierto = -Infinity, presente = -Infinity, ultima = "";
    const nuevas = () => { const v = new Set(visto()); return publicaciones().filter((p) => !v.has(p.key) && !mias.has(p.key)); };
    function revisar() {
      const t = ahora();
      if (!mirando() || t - presente > PRESENTE_MS) return;
      const todas = new Set(publicaciones().map((p) => p.key));
      for (const k of mias) if (!todas.has(k)) mias.delete(k); // se fue: si vuelve, es nueva
      const claves = [...new Set(nuevas().filter((p) => t - abierto < RECIEN_MS || p.enPantalla()).map((p) => p.key))];
      const idas = visto().filter((k) => !todas.has(k)); // el PC las olvida al recibir el envío
      const firma = JSON.stringify([claves, idas]);
      if ((!claves.length && !idas.length) || firma === ultima) return;
      ultima = firma;
      for (const k of claves) mias.add(k);
      Promise.resolve(enviar(claves)).catch(() => { ultima = ""; for (const k of claves) mias.delete(k); });
    }
    return {
      cuantas: () => nuevas().length,
      abrir() { abierto = presente = ahora(); revisar(); },
      actividad() { presente = ahora(); revisar(); },
      revisar,
    };
  }
  const API = { crear, RECIEN_MS, PRESENTE_MS };
  root.SBN_NOVEDADES = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
