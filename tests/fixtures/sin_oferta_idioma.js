// Se carga antes de cada guion (navegador.py): da por contestada la oferta de idioma (SB-938) para que su línea
// no aparezca en los guiones que prueban otra cosa.
const Module = require("module");
const cargar = Module._load;
const contestada = () => { try { localStorage.setItem("sb.idioma.oferta", "no"); } catch (_) { /* marco aislado */ } };

Module._load = function (pedido, ...resto) {
  const modulo = cargar.call(this, pedido, ...resto);
  if (pedido !== process.argv[2]) return modulo;
  Module._load = cargar;
  for (const tipo of [modulo.chromium, modulo.firefox, modulo.webkit]) {
    const lanzar = tipo.launch.bind(tipo);
    tipo.launch = async (...a) => {
      const navegador = await lanzar(...a);
      const contexto = navegador.newContext.bind(navegador);
      navegador.newContext = async (...o) => {
        const c = await contexto(...o);
        await c.addInitScript(contestada);
        return c;
      };
      navegador.newPage = async (...o) => (await navegador.newContext(...o)).newPage();
      return navegador;
    };
  }
  return modulo;
};
