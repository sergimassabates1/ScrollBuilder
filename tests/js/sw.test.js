// El service worker, con un móvil de mentira: en la pantalla hay siempre una sola notificación.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

// `sustituye`: si el móvil quita la anterior del mismo `tag` por su cuenta (no todos lo hacen).
function movil(sustituye) {
  const oyentes = {}, pantalla = new Set();
  const m = { ensenadas: 0, icono: null, pantalla, push: null };
  const self = {
    addEventListener: (tipo, f) => { oyentes[tipo] = f; },
    navigator: { setAppBadge: async (n) => { m.icono = n; }, clearAppBadge: async () => { m.icono = 0; } },
    registration: {
      getNotifications: async ({ tag } = {}) => [...pantalla].filter((n) => !tag || n.tag === tag),
      showNotification: async (title, o) => {
        m.ensenadas++;
        if (sustituye) for (const n of pantalla) if (n.tag === o.tag) pantalla.delete(n);
        const n = { title, ...o, close: () => pantalla.delete(n) };
        pantalla.add(n);
      },
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../src/bandeja/web/sw.js"), "utf8"), { self, Promise });
  m.push = async (d) => { const esperas = []; oyentes.push({ data: { json: () => d }, waitUntil: (p) => esperas.push(p) }); await Promise.all(esperas); };
  m.titulos = () => [...pantalla].map((n) => n.title);
  return m;
}

for (const sustituye of [true, false]) {
  test(`una sola, que va cambiando (el móvil ${sustituye ? "" : "no "}sustituye por tag)`, async () => {
    const m = movil(sustituye);
    m.pantalla.add({ title: "Pregunta para ti: de una versión anterior", tag: "bandeja-mazo", close() { m.pantalla.delete(this); } });
    for (const n of [1, 2, 3]) await m.push({ title: `${n} en el Feed`, n, mazo: "" });
    assert.deepEqual(m.titulos(), ["3 en el Feed"]);
    assert.equal([...m.pantalla][0].renotify, true);
    await m.push({ title: "2 en el Feed", n: 2, mazo: "", mudo: true });
    assert.deepEqual(m.titulos(), ["2 en el Feed"]);
    assert.equal([...m.pantalla][0].silent, true);
    assert.equal(m.icono, 2);
    await m.push({ title: "Nada", n: 0, mudo: true });
    assert.deepEqual([m.titulos(), m.icono], [[], 0]);
  });
}

test("si la persona ya la quitó, que baje el número no la devuelve", async () => {
  const m = movil(true);
  await m.push({ title: "2 en el Feed", n: 2, mudo: true });
  assert.deepEqual(m.titulos(), []);
  assert.equal(m.ensenadas, 1); // iOS retira la suscripción si un push no enseña ninguna
});

test("un aviso suelto no lo borra que se conteste algo", async () => {
  const m = movil(true);
  await m.push({ title: "El respaldo no funciona", suelto: true });
  await m.push({ title: "1 en el Feed", n: 1, mudo: true });
  await m.push({ title: "Nada", n: 0, mudo: true });
  assert.deepEqual(m.titulos(), ["El respaldo no funciona"]);
});
