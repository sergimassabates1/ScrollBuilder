// El servicio en este equipo, con el simulador: http://api.localhost:<puerto> y http://<nombre>.localhost:<puerto>.
// Todo en memoria. Uso: npm run local [-- <puerto>]
import { ADMIN, entorno } from "./entorno.js";

const puerto = Number(process.argv[2] ?? 8787);
await entorno({ DOMINIO: "localhost" }, { port: puerto, host: "127.0.0.1" });
console.log(`API: http://api.localhost:${puerto}\nPanel: http://api.localhost:${puerto}/admin (clave: ${ADMIN})`);
