import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { prepareLayout } from "./layout.mjs";
import { save, digest, read } from "./protocol.mjs";

test("only named references reach the follow-up task and duplicate reads remain measurable", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "menu-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const file = join(dir, "spec"),
    out = join(dir, "out");
  save(file, {
    input: {
      synthetic: true,
      source: "function id(x){return x}",
      contract: "Keep identity",
      metric: "Statements",
      baseline: 1,
    },
    references: { needed: "alpha", other: "withheld" },
  });
  const ok = await prepareLayout(file, digest(readFileSync(file)), "menu", "fixture", out, async (prompt) => {
    assert.doesNotMatch(prompt, /alpha|withheld/);
    return { text: '{"request":["needed","needed"]}' };
  });
  assert.ok(ok);
  assert.equal(read(join(out, "layout.json")).request.length, 2);
  assert.equal(read(join(out, "task.json")).input.contract, "Keep identity\nneeded\nalpha");
});
