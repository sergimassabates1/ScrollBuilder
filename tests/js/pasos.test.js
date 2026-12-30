"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const S = require("../../src/bandeja/web/pasos.js");
const pc = (question, mas) => ({ question, bloqueoPc: true, ...mas });

test("los pasos estructurados mandan sobre la prosa", () => {
  const pasos = [{ texto: "Abre la web" }, { comando: "git push" }, {}];
  assert.deepEqual(S.partir(pc("Publica · Cómo: 1) x 2) y", { pasos })), { accion: "Publica", pasos: [{ texto: "Abre la web", comando: "" }, { texto: "", comando: "git push" }] });
});

test("de un aviso antiguo salen los comandos numerados; lo que se lee sigue siendo texto", () => {
  const r = S.partir(pc("Activa el conteo · Cómo: 1) cd ~/proyectos/demo 2) Copia la unidad: cp ops/a.service ops/a.timer ~/.config/systemd/user/ 3) Ejecuta `systemctl --user daemon-reload` 4) Pulsa Publicar. 5) git add ."));
  assert.equal(r.accion, "Activa el conteo");
  assert.deepEqual(r.pasos, [
    { texto: "", comando: "cd ~/proyectos/demo" },
    { texto: "Copia la unidad", comando: "cp ops/a.service ops/a.timer ~/.config/systemd/user/" },
    { texto: "Ejecuta", comando: "systemctl --user daemon-reload" },
    { texto: "Pulsa Publicar.", comando: "" },
    { texto: "", comando: "git add ." },
  ]);
});

test("un comando sin numerar no se parte, sin pasos la lista va vacía y sin la marca no es una acción", () => {
  assert.deepEqual(S.partir(pc("Reinicia · Cómo: sudo x 2) y")).pasos, [{ texto: "", comando: "sudo x 2) y" }]);
  assert.deepEqual(S.partir(pc("Enchufa el disco")), { accion: "Enchufa el disco", pasos: [] });
  assert.equal(S.partir({ question: "Reinicia · Cómo: sudo x" }), null);
});

test("una frase que empieza por una orden o una ruta se lee, no se copia", () => {
  for (const t of ["sudo systemctl restart x y luego recarga la web", "sudo systemctl restart nginx (pide contraseña)", "/home/x/config.toml: cambia el puerto", "Abre: ~/.config/x y edítalo", "~/.config/x ábrelo"]) {
    assert.deepEqual(S.partir(pc(`Haz algo · Cómo: ${t}`)).pasos, [{ texto: t, comando: "" }], t);
  }
  assert.equal(S.partir(pc("Haz algo · Cómo: ./instalar.sh --si")).pasos[0].comando, "./instalar.sh --si");
});

test("«Copiar todo» encadena con && los comandos seguidos y no sale si algo a mano va en medio o encadenar cambia lo que hacen", () => {
  const c = (...ps) => S.todo(ps.map((p) => (typeof p === "string" ? { texto: "", comando: p } : { texto: "", comando: "", ...p })));
  assert.equal(c({ texto: "Abre la terminal" }, "cd a", "sudo b | c", { texto: "Mira la web" }), "cd a &&\nsudo b | c");
  assert.equal(c("cp a b", { texto: "Edita a" }, "sudo b"), "");
  assert.equal(c("gh a", { valor: "MI_CLAVE" }, "gh b"), "");
  assert.equal(c("solo uno"), "");
  for (const raro of ["a &", "a # nota", "a || b", "a; b"]) assert.equal(c(raro, "z"), "", raro);
});

test("un proceso con texto se copia entero; con comandos, no", () => {
  assert.strictEqual(S.entero([{ texto: "Abre la web" }, { texto: "Pega", valor: "Hola\nAdiós" }]), "1. Abre la web\n\n2. Pega\nHola\nAdiós");
  assert.strictEqual(S.entero([{ comando: "git pull" }, { valor: "x" }]), "");
});
