// El Worker con un envío de correo falso: cada mensaje sale como petición que la prueba recoge.
import worker from "../src/index.js";

const con = (env) => ({ ...env, CORREO: { send: (m) => fetch("https://correo.test/", { method: "POST", body: JSON.stringify(m) }) } });
export default { fetch: (r, env, ctx) => worker.fetch(r, con(env), ctx) };
