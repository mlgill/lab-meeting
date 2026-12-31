import { score } from "./protocol.mjs";

function requireEvidence(valid) {
  if (!valid) throw Error("Incomplete or inconsistent evidence");
}
const text = (value) => typeof value === "string" && value.trim().length > 0;
function ownerCount(ids) {
  requireEvidence(Array.isArray(ids) && ids.every(text) && new Set(ids).size === ids.length);
  return ids.length;
}

// Both maps must cover the same predeclared IDs. A new success cannot mask a loss.
function compare(before, after) {
  for (const map of [before, after]) {
    requireEvidence(map && typeof map === "object" && !Array.isArray(map));
    requireEvidence(Object.values(map).every((v) => typeof v === "boolean"));
  }
  const ids = Object.keys(before);
  const total = ids.length;
  requireEvidence(
    total > 0 &&
      Object.keys(after).length === total &&
      ids.every((id) => text(id) && Object.hasOwn(after, id)),
  );
  const passed = (map) => ids.filter((id) => map[id]).length;
  const lost = ids.filter((id) => before[id] && !after[id]);
  const gained = ids.filter((id) => !before[id] && after[id]);
  return {
    total,
    before: passed(before),
    after: passed(after),
    beforeRate: passed(before) / total,
    afterRate: passed(after) / total,
    retained: ids.filter((id) => before[id] && after[id]),
    detectionGainPP: (100 * (gained.length - lost.length)) / total,
    lost,
    gained,
  };
}

// Input is supplied by the trusted evaluator, never by the submission.
export function assess({ objective, forecast, noChange, evidence }) {
  requireEvidence(["owners", "tests", "reliability"].includes(objective));
  requireEvidence(typeof noChange === "boolean" && (!noChange || forecast === 0));
  const kind = objective === "owners" ? undefined : objective;
  if (evidence === null) return score(forecast, noChange, null, kind);
  const { before, after, review, improved, inScope, justified } = evidence;
  requireEvidence(text(review) && before && after);
  const gates = { behavior: compare(before.behavior, after.behavior) };
  requireEvidence(gates.behavior.before === gates.behavior.total);
  let counts;
  if (objective === "reliability") {
    const families = compare(before.families, after.families);
    requireEvidence(families.total === 4);
    gates.families = families;
    counts = [4 - families.before, 4 - families.after];
  } else if (objective === "tests") {
    gates.branches = compare(before.branches, after.branches);
    gates.mutants = compare(before.mutants, after.mutants);
    counts = [before.statements, after.statements];
  } else {
    counts = [ownerCount(before.owners), ownerCount(after.owners)];
    if (noChange) requireEvidence(before.owners.every((id) => after.owners.includes(id)));
  }
  const checks = Object.values(gates).reduce((n, g) => n + g.before, 0);
  const passed = checks - Object.values(gates).reduce((n, g) => n + g.lost.length, 0);
  if (noChange) requireEvidence(Object.values(gates).every((g) => !g.gained.length && !g.lost.length));
  // These tasks retain an operation or suite. A failed execution still counts as an attempt.
  if (passed === checks && objective !== "reliability") requireEvidence(counts[1] > 0);
  const summary = {
    before: counts[0],
    after: counts[1],
    checks,
    passed,
    preserved: passed === checks,
    review,
    improved,
    inScope,
    justified,
  };
  return { gates, summary, ...score(forecast, noChange, summary, kind) };
}
