import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";

function fixture(t) {
  const cwd = mkdtempSync(join(tmpdir(), "static metrics "));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  return {
    write: (name, text) => writeFileSync(join(cwd, name), text),
    run: (...args) =>
      JSON.parse(
        execFileSync(
          process.execPath,
          [fileURLToPath(new URL("../cli.mjs", import.meta.url)), "metrics", ...args],
          { cwd, stdio: ["ignore", "pipe", "pipe"] },
        ),
      ),
  };
}
test("moving repeated setup into a helper still costs statements and neither target is executed", (t) => {
  const { write, run } = fixture(t);
  write(
    "audit.js",
    `throw Error("do not run");
function prepare(rows) {
  for (const row of rows) {
    if (row) {
      save(row);
      save(row);
    }
  }
}
prepare(samples);
`,
  );
  write(
    "audit.py",
    `raise RuntimeError("do not run")
def prepare(rows):
    for row in rows:
        if row:
            save(row)
            save(row)

prepare(samples)
`,
  );
  for (const [language, path] of [
    ["js", "audit.js"],
    ["py", "audit.py"],
  ]) {
    const {
      files: [file],
      architecture,
    } = run(language, path);
    assert.equal(architecture, null);
    assert.equal(file.statements, 6);
    assert.equal(file.duplicateExtraStatements, 1);
    assert.equal(file.nesting, 2);
    assert.equal(file.loops, 1);
    assert.equal(file.decisions, 2);
    assert.deepEqual(file.cyclomatic, [3]);
    assert.deepEqual(file.cognitive, language === "js" ? [3] : null);
    assert.equal(file.lines, language === "js" ? 10 : 8);
    assert.equal(file.nonblank, language === "js" ? 10 : 7);
    write(path, language === "js" ? "function prepare( {" : "def prepare(:");
    assert.throws(() => run(language, path));
  }
});
test("a back edge exposes a cycle and changes propagation across the same three modules", (t) => {
  const { write, run } = fixture(t);
  write("ui.mjs", 'import "./state.mjs";');
  write("state.mjs", 'export * from "./format.mjs";');
  write("format.mjs", "export const unit = 1;");
  const graph = () => run("js", "ui.mjs", "state.mjs", "format.mjs").architecture;
  assert.deepEqual(graph().edges, [
    ["ui.mjs", "state.mjs"],
    ["state.mjs", "format.mjs"],
  ]);
  assert.equal(graph().propagationCost, 6 / 9);
  write("format.mjs", 'import "./state.mjs";');
  assert.deepEqual(graph().cycles, [["state.mjs", "format.mjs"]]);
  assert.equal(graph().propagationCost, 7 / 9);
  assert.throws(() => run("js", "ui.mjs", "state.mjs"));
});
