"use strict";
// Cómo entran en la agenda de «Mi Negocio» las citas que Claude oye en el chat. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const HTML = fs.readFileSync(path.join(__dirname, "../../src/bandeja/plugins_incluidos/mi-negocio/index.html"), "utf8");
const trozo = (a, b) => HTML.slice(HTML.indexOf(a), HTML.indexOf(b));
const CODIGO = trozo("  const dos = ", "  const TOPE") + trozo("  // Una cita válida", "  const orden = ");
const agenda = () => new Function(`let D = { citas: [], oidas: {} }; const avisos = [], avisar = (t) => avisos.push(t);${CODIGO};
  return { oir, editar, avisos, citas: () => D.citas, oidas: () => D.oidas, ver: () => D.citas.map((c) => [c.cliente, c.fecha.slice(8), c.hora].join(" ")).sort() };`)();
const HOY = "2026-12-23", MANANA = "2026-12-24";
const dora = (fecha, hora, importe = 20) => ({ cliente: "Dora", servicio: "Clase", fecha, hora, importe });
const dicho = (cuando, ...citas) => [{ via: "chat", id: "e1", cuando, datos: { citas } }];

test("corregir una de dos no toca la otra, aunque se cambiara a mano", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00"), dora(MANANA, "17:00")));
  Object.assign(A.citas().find((c) => c.fecha === MANANA), { hora: "18:00", mano: true });
  A.oir(dicho("2", dora(HOY, "19:00"), dora(MANANA, "17:00")));
  assert.deepEqual(A.ver(), ["Dora 23 19:00", "Dora 24 18:00"]);
});
test("dos el mismo día: ante la duda se añade, nunca se pierde", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "10:00"), dora(HOY, "17:00")));
  Object.assign(A.citas().find((c) => c.hora === "17:00"), { hora: "18:00", mano: true });
  A.oir(dicho("2", dora(HOY, "11:00"), dora(HOY, "17:00")));
  assert.deepEqual(A.ver(), ["Dora 23 11:00", "Dora 23 18:00"]);
});
test("quedó una de dos y llega la otra: están las dos", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00"), dora(MANANA, "17:00")));
  Object.assign(A.citas().find((c) => c.fecha === MANANA), { hora: "18:00", mano: true });
  A.oir(dicho("2", dora(HOY, "19:00")));
  assert.deepEqual(A.ver(), ["Dora 23 19:00", "Dora 24 18:00"]);
});
test("corregir una cobrada la cambia sin repetirla ni descobrarla", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00", 20)));
  A.citas()[0].cobrada = true;
  A.oir(dicho("2", dora(MANANA, "12:00", 25)));
  assert.deepEqual(A.ver(), ["Dora 24 12:00"]);
  assert.equal(A.citas()[0].cobrada, true);
  assert.equal(A.citas()[0].importe, 25);
  assert.equal(A.oir(dicho("2", dora(MANANA, "12:00", 25))), false); // la misma entrega no entra dos veces
});
test("una corrección que no se entiende conserva la cita y avisa", () => {
  for (const mala of [dora(MANANA, ""), dora("", "17:00"), dora(HOY, "5pm"), { ...dora(MANANA, ""), cliente: "" }, null]) {
    const A = agenda();
    A.oir(dicho("1", dora(HOY, "17:00")));
    A.oir(dicho("2", mala));
    assert.deepEqual(A.ver(), ["Dora 23 17:00"]);
    assert.match(A.avisos.at(-1), /revísala/);
  }
});
test("una clara y otra sin hora: entra la clara y no se pierde ninguna", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00"), dora(MANANA, "17:00")));
  A.oir(dicho("2", dora(HOY, "17:00", 30), dora(MANANA, "")));
  assert.deepEqual(A.ver(), ["Dora 23 17:00", "Dora 24 17:00"]);
  assert.equal(A.citas().find((c) => c.fecha === HOY).importe, 30);
  assert.equal(A.citas().find((c) => c.fecha === HOY).cobrada, false);
});
test("anularla por chat sí la quita", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00")));
  A.oir(dicho("2"));
  assert.deepEqual(A.ver(), []);
});
test("si la cambiaste a mano manda eso, y se avisa", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00")));
  Object.assign(A.citas()[0], { hora: "18:00", mano: true });
  A.oir(dicho("2", dora(MANANA, "12:00")));
  assert.deepEqual(A.ver(), ["Dora 23 18:00"]);
  assert.match(A.avisos.at(-1), /revísala/);
});

// --- lo que cambia Claude desde el Ayudante (`plugin_cambiar`): no deja marca de «a mano» ---
test("lo que Claude cambió no se deshace al corregir otra cosa, y lo corregido sí entra", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:30", 20)));
  Object.assign(A.citas()[0], { hora: "18:00", servicio: "Tinte" });
  A.oir(dicho("2", dora(HOY, "17:30", 35)));
  assert.deepEqual(A.ver(), ["Dora 23 18:00"]);
  assert.equal(A.citas()[0].importe, 35);
  assert.equal(A.citas()[0].servicio, "Tinte");
});
test("la que Claude quitó no reaparece, y se avisa; si cambia de hora, sí entra", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:30", 20)));
  A.citas().splice(0);
  A.oir(dicho("2", dora(HOY, "17:30", 35)));
  assert.deepEqual(A.ver(), []);
  assert.match(A.avisos.at(-1), /no se ha vuelto a apuntar: Dora/);
  A.oir(dicho("3", dora(MANANA, "10:00", 35)));
  assert.deepEqual(A.ver(), ["Dora 24 10:00"]);
});
test("con el nombre corregido sigue siendo la misma cita", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:30")));
  A.citas()[0].cliente = "Dora Gil";
  A.oir(dicho("2", dora(HOY, "19:00")));
  assert.deepEqual(A.ver(), ["Dora Gil 23 19:00"]);
});
test("anulada en un chat después de cambiarla: se queda y se avisa", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:30")));
  A.citas()[0].hora = "18:00";
  A.oir(dicho("2"));
  assert.deepEqual(A.ver(), ["Dora 23 18:00"]);
  assert.match(A.avisos.at(-1), /revísala/);
});
test("lo guardado por la versión 1.0 (solo el cuándo) no se oye dos veces y lo hecho a mano manda", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00")));
  delete A.citas()[0].dicho;
  A.citas()[0].importe = 50; // la cambió Claude: sin marca de «a mano»
  A.oidas().e1 = "1";
  A.oir(dicho("1", dora(HOY, "17:00")));
  assert.equal(A.citas().length, 1);
  assert.equal(A.oir(dicho("1", dora(HOY, "17:00"))), false);
  A.oir(dicho("2", dora(HOY, "19:00")));
  assert.deepEqual(A.ver(), ["Dora 23 19:00"]);
  assert.equal(A.citas()[0].importe, 50);
});
test("una quitada con la versión 1.0 tampoco reaparece", () => {
  const A = agenda();
  A.oidas().e1 = "1";
  A.oir(dicho("1", dora(HOY, "17:00")));
  A.oir(dicho("2", dora(HOY, "17:00", 30)));
  assert.deepEqual(A.ver(), []);
});
test("otra del mismo cliente a la misma hora no se toma por quitada", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00")));
  A.oir(dicho("2", dora(HOY, "17:00"), dora(HOY, "17:00", 30)));
  assert.deepEqual(A.ver(), ["Dora 23 17:00", "Dora 23 17:00"]);
});
test("el formulario solo guarda lo que se cambió en él", () => {
  const A = agenda(), x = { ...dora(HOY, "18:00", 20) };
  A.editar(x, dora(HOY, "17:30", 20), dora(HOY, "17:30", 40));
  assert.deepEqual([x.hora, x.importe, x.mano], ["18:00", 40, true]);
});

// --- guardar: si alguien cambió los datos entre medias, se repite sobre lo nuevo ---
const GUARDAR = trozo("  const sano = ", "  // Una cita válida");
function pantalla(choques, error = "cambiado") {
  let guardado = { citas: [{ id: "a" }], oidas: {} }, version = 0;
  const bandeja = {
    leerConVersion: async () => ({ datos: JSON.parse(JSON.stringify(guardado)), version }),
    leer: async () => guardado,
    guardar: async (d, v) => {
      if (choques-- > 0) { guardado.citas.push({ id: "claude" + ++version }); throw new Error(error); }
      assert.equal(v, version);
      guardado = d;
    },
  };
  const cambiar = new Function("window", "avisos", `let D = { citas: [], oidas: {} }; const cargado = true, pintar = () => {}, avisar = (t) => avisos.push(t);${GUARDAR};
    return (id) => cambiar(() => { D.citas.push({ id }); });`);
  const avisos = [];
  return { apuntar: cambiar({ bandeja }, avisos), ids: () => guardado.citas.map((c) => c.id), avisos };
}
test("Claude cambia algo mientras se guarda: quedan las dos cosas", async () => {
  const P = pantalla(2);
  assert.equal(await P.apuntar("mia"), true);
  assert.deepEqual(P.ids(), ["a", "claude1", "claude2", "mia"]);
});
test("si no se puede guardar, lo dice y no insiste sin fin", async () => {
  for (const [n, error] of [[99, "cambiado"], [1, "sin_red"]]) {
    const P = pantalla(n, error);
    assert.equal(await P.apuntar("mia"), false);
    assert.ok(!P.ids().includes("mia"));
    assert.equal(P.avisos.length, 1);
  }
});

// Si el aviso no dice de quién es la cita dudosa, hay que revisar la agenda entera para encontrarla.
test("el aviso nombra a cada cliente con una cita sin aclarar", () => {
  const A = agenda();
  A.oir(dicho("1", dora(HOY, "17:00")));
  A.oir(dicho("2", dora(HOY, "5pm")));
  assert.equal(A.avisos.at(-1), "La cita de Dora no ha quedado clara: revísala.");
  A.oir(dicho("3", dora(HOY, ""), { ...dora(HOY, ""), cliente: "Eva" }, { ...dora(HOY, ""), cliente: "" }));
  assert.equal(A.avisos.at(-1), "Revisa las citas de Dora, Eva y 1 más: no han quedado claras.");
});
