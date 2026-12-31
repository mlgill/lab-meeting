import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { freeze, read, trial, submission, report, score } from "./protocol.mjs";

test("only a sealed forecast can earn credit for an offline-checked replacement", async (t) => {
  const root = mkdtempSync(join(tmpdir(), "trial-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const file = join(root, "input"),
    dir = join(root, "entry");
  freeze(
    {
      source: "function twice(n){ const x=n+n; return x; }",
      synthetic: true,
      baseline: 2,
      contract: "Numbers only.",
      metric: "Statement count",
    },
    file,
  );
  const f = { proposal: "Inline x", reason: "Remove redundant binding", forecast: 60, confidence: 0.8 };
  const resp = await trial(file, dir, "fixture", async (prompt) => {
    if (prompt === read(file).visible.forecast) return { text: JSON.stringify(f) };
    assert.ok(read(join(dir, "seal.json")).sha256);
    assert.ok(prompt.endsWith(JSON.stringify(f)));
    return { text: JSON.stringify({ source: "function twice(n){ return n+n; }" }) };
  });
  assert.ok(!resp.failure);
  const { trialID } = submission(file, dir);
  const evidence = {
    trialID,
    before: 2,
    after: 1,
    checks: 1,
    passed: 1,
    preserved: true,
    inScope: true,
    improved: true,
    justified: true,
    review: "One temporary eliminated",
  };
  assert.equal(report(file, dir, evidence).adjusted, 49.25);
  assert.throws(() => report(file, dir, { ...evidence, before: 3 }));
  assert.equal(report(file, dir, null).adjusted, null);
  assert.equal(report(file, dir, { ...evidence, passed: 0, preserved: false }).adjusted, -5);
  assert.equal(score(50, false, evidence).adjusted, 52.5);
  assert.equal(score(0, true, { ...evidence, after: 2, improved: false }).adjusted, 0);
  await assert.rejects(
    trial(file, dir, "fixture", () => assert.fail()),
    { code: "EEXIST" },
  );
  const failed = join(root, "malformed");
  await trial(file, failed, "fixture", async () => ({ text: "invalid" }));
  assert.equal(report(file, failed, null).adjusted, -5);
  assert.throws(() => report(file, failed, evidence));
  const switched = join(root, "switched");
  await trial(file, switched, "fixture", async (prompt) => ({
    text: JSON.stringify(
      prompt === read(file).visible.forecast
        ? { ...f, proposal: "NO CHANGE.", forecast: 0 }
        : { source: "reject without running" },
    ),
  }));
  assert.equal(report(file, switched, null).adjusted, -5);
  const path = join(dir, "forecast.txt");
  unlinkSync(path);
  writeFileSync(path, JSON.stringify({ ...f, forecast: 50 }));
  assert.throws(() => report(file, dir, evidence));
});

test("fixing one of four reliability families earns 25 points before adjustment, even with just one failing", () => {
  const e = { before: 1, after: 0, preserved: true, improved: true, inScope: true, justified: true };
  assert.equal(score(25, false, e, "reliability").adjusted, 26.25);
  assert.equal(score(0, true, { ...e, before: 0, improved: false }, "reliability").adjusted, 0);
  assert.equal(score(30, false, { ...e, preserved: false }, "reliability").adjusted, -5);
  assert.throws(() => score(100, false, { ...e, before: 5 }, "reliability"));
});
