import { test } from "node:test";
import assert from "node:assert/strict";
import { assess } from "./assess.mjs";

const behavior = { output: true, exception: true };
const review = {
  review: "Audited the same rendering boundary and the proposed change",
  improved: true,
  justified: false,
  inScope: true,
};
test("a shorter test suite cannot trade one detected fault for another or drop a covered branch", () => {
  const before = {
    behavior,
    statements: 4,
    branches: { valid: true, invalid: true },
    mutants: { rounding: true, padding: false },
  };
  const after = { ...before, statements: 2 };
  const run = () =>
    assess({ objective: "tests", forecast: 50, noChange: false, evidence: { ...review, before, after } });
  assert.equal(run().adjusted, 52.5);
  assert.throws(() =>
    assess({
      objective: "tests",
      forecast: 100,
      noChange: false,
      evidence: { ...review, before, after: { ...after, statements: 0 } },
    }),
  );
  after.mutants = { rounding: false, padding: true };
  assert.equal(run().adjusted, -5);
  const swapped = run().gates.mutants;
  assert.deepEqual([swapped.retained, swapped.lost, swapped.gained, swapped.detectionGainPP], [[], ["rounding"], ["padding"], 0]);
  after.mutants = { rounding: true, padding: true };
  assert.deepEqual(run().gates.mutants.retained, ["rounding"]);
  assert.equal(run().gates.mutants.detectionGainPP, 50);
  after.branches = { valid: true, invalid: false };
  assert.equal(run().adjusted, -5);
  delete after.branches.invalid;
  assert.throws(run);
});
test("a partial repair earns credit only when the working family survives", () => {
  const before = { behavior, families: { open: false, write: false, flush: false, close: true } };
  const after = { behavior, families: { open: true, write: false, flush: false, close: true } };
  const run = () =>
    assess({
      objective: "reliability",
      forecast: 25,
      noChange: false,
      evidence: { ...review, before, after },
    });
  assert.equal(run().adjusted, 26.25);
  after.families = { open: true, write: true, flush: false, close: false };
  assert.equal(run().adjusted, -5);
});
test("a lost exception blocks owner reduction and absent observations stay unscored", () => {
  const task = { objective: "owners", forecast: 50, noChange: false };
  const before = { behavior, owners: ["header", "footer"] };
  const after = { behavior: { output: true, exception: false }, owners: ["render"] };
  assert.equal(assess({ ...task, evidence: { ...review, before, after } }).adjusted, -5);
  assert.throws(() => assess({ ...task, evidence: { ...review, before, after: { behavior, owners: [] } } }));
  assert.equal(assess({ ...task, evidence: null }).adjusted, null);
});
