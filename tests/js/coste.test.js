// Qué modelos llevan «≈N×» en el selector: src/bandeja/web/coste.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");
const C = require(path.join(__dirname, "../../src/bandeja/web/coste.js"));

test("solo Opus y Fable de Claude son caros", () => {
  assert.strictEqual(C.caro("opus"), "opus");
  assert.strictEqual(C.caro("claude-fable-5-2"), "fable");
  for (const m of ["sonnet", "haiku", "opencode/claude-opus", "codex/default", "", null]) assert.strictEqual(C.caro(m), null, String(m));
});
