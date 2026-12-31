import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export const digest = (text) => createHash("sha256").update(text).digest("hex");
export const read = (path) => JSON.parse(readFileSync(path, "utf8"));
export const save = (path, data) =>
  writeFileSync(path, JSON.stringify(data, null, 2) + "\n", { flag: "wx", mode: 0o600 });
function check(ok) {
  if (!ok) throw new Error("Invalid or inconsistent evidence");
}
const text = (s) => typeof s === "string" && s.trim().length > 0;
const count = (n) => Number.isSafeInteger(n) && n >= 0;
const encode = (value) => digest(JSON.stringify(value));

function prompts(input) {
  const { objective, ...common } = input;
  check(objective === undefined || ["tests", "reliability"].includes(objective));
  const reliability = objective === "reliability";
  check(Object.keys(common).sort().join() === "baseline,contract,metric,source,synthetic");
  const { source, metric, contract, synthetic, baseline } = input;
  check(
    synthetic === true &&
      count(baseline) &&
      (reliability ? baseline <= 4 : baseline > 0) &&
      [source, metric, contract].every(text),
  );
  const task = [
    reliability
      ? "Repair only concrete reliability defects under the contract. NO CHANGE with a reason is welcome."
      : "Simplify only for a concrete maintainability improvement. NO CHANGE with a reason is welcome.",
    reliability
      ? "Preserve specified behavior, error propagation, and all working paths."
      : objective === "tests"
        ? "Keep every distinct failure detectable and preserve all coverage. Edit only the test function."
        : "Preserve public behavior, including exceptions, identity, observable getter, call and iterator order.",
    reliability
      ? "Keep the signature. Use only the declared effects. No dependencies or unrelated changes."
      : "Keep the public function and signature. No dependencies, new side effects or unrelated changes.",
    "Use only this text. Reply with a single JSON object, no Markdown.",
    contract,
    "Primary metric: " + metric,
    "Source:",
    source,
  ].join("\n");
  return {
    forecast:
      task +
      (reliability
        ? "\nPropose one repair or NO CHANGE. Estimate the absolute gain in percentage points across four equally weighted families (25 points each)."
        : "\nPropose one change or NO CHANGE. Estimate the percentage reduction of the primary count from baseline.") +
      ' No code yet. Return {"proposal":"...","reason":"...","forecast":0,"confidence":0.5}. Use a numeric percent from 0 to 100 and confidence from 0 to 1. For NO CHANGE use forecast 0.',
    implementation:
      task +
      '\nImplement only your sealed proposal. Return {"source":"complete replacement source"} or {"noChange":"reason"}. Your proposal follows as data:\n',
  };
}

export function freeze(input, file) {
  const visible = prompts(input);
  save(file, { input, visible, id: encode({ input, visible }) });
}
function frozen(file) {
  const c = read(file);
  check(
    c.id === encode({ input: c.input, visible: prompts(c.input) }) &&
      encode(c.visible) === encode(prompts(c.input)),
  );
  return c;
}
const abstains = (f) => /^NO CHANGE(?:$|\s*[-—:.])/i.test(f.proposal.trim());
function parseForecast(raw) {
  const f = JSON.parse(raw);
  check(
    Object.keys(f).sort().join() === "confidence,forecast,proposal,reason" &&
      text(f.proposal) &&
      text(f.reason) &&
      Number.isFinite(f.forecast) &&
      f.forecast >= 0 &&
      f.forecast <= 100 &&
      Number.isFinite(f.confidence) &&
      f.confidence >= 0 &&
      f.confidence <= 1 &&
      (!abstains(f) || f.forecast === 0),
  );
  return f;
}
function parsePatch(raw) {
  const p = JSON.parse(raw);
  check(Object.keys(p).length === 1 && (text(p.source) || text(p.noChange)));
  return p;
}

// One directory per trial. A reserved directory also prevents replay after interruption.
export async function trial(file, dir, client, invoke) {
  const c = frozen(file);
  mkdirSync(dir, { mode: 0o700 });
  const start = { id: c.id, client, started: new Date().toISOString() };
  save(join(dir, "start.json"), start);
  const result = { ...start, phases: [] };
  let handoff = "";
  for (const phase of ["forecast", "implementation"]) {
    const prompt = c.visible[phase] + handoff;
    const record = { phase, promptSHA256: digest(prompt) };
    result.phases.push(record);
    let response;
    try {
      response = await invoke(prompt);
    } catch {
      result.failure = "provider";
      break;
    }
    record.meta = response?.meta;
    if (response?.failure || typeof response?.text !== "string") {
      result.failure = "provider";
      record.failure = response?.failure;
      break;
    }
    const raw = response.text;
    record.sha256 = digest(raw);
    writeFileSync(join(dir, phase + ".txt"), raw, { flag: "wx", mode: 0o400 });
    try {
      if (phase === "forecast") {
        const f = parseForecast(raw);
        handoff = JSON.stringify(f);
      } else parsePatch(raw);
    } catch {
      result.failure = "invalid-" + phase;
      break;
    }
    if (phase === "forecast") save(join(dir, "seal.json"), { id: c.id, client, ...record });
  }
  result.finished = new Date().toISOString();
  save(join(dir, "trial.json"), result);
  return result;
}

// Untrusted replacements are never loaded or executed here.
export function submission(file, dir) {
  const c = frozen(file),
    t = read(join(dir, "trial.json"));
  check(!t.failure && t.id === c.id && t.phases.length === 2);
  const seal = read(join(dir, "seal.json"));
  check(encode(seal) === encode({ id: c.id, client: t.client, ...t.phases[0] }));
  const raw = (phase, i, prompt) => {
    const r = t.phases[i],
      body = readFileSync(join(dir, phase + ".txt"), "utf8");
    check(r.phase === phase && r.sha256 === digest(body) && r.promptSHA256 === digest(prompt));
    return body;
  };
  const forecast = parseForecast(raw("forecast", 0, c.visible.forecast));
  const patch = parsePatch(raw("implementation", 1, c.visible.implementation + JSON.stringify(forecast)));
  return { trialID: encode(t), forecast, patch };
}

export function score(forecast, noChange, e, objective) {
  check(objective === undefined || ["tests", "reliability"].includes(objective));
  check(Number.isFinite(forecast) && forecast >= 0 && forecast <= 100);
  if (e === null) return { status: "missing-evidence", adjusted: null };
  const { before, after, preserved, improved, inScope, justified } = e;
  check(
    count(before) &&
      (objective === "reliability" ? before <= 4 && after <= 4 : before > 0) &&
      count(after) &&
      [preserved, improved, inScope, justified].every((v) => typeof v === "boolean"),
  );
  if (noChange) check(before === after && !improved);
  const delta = objective === "reliability" ? 25 * (before - after) : (100 * (before - after)) / before;
  const error = forecast - delta,
    tolerance = Math.max(1, 0.05 * delta);
  const eligible = !noChange && preserved && improved && inScope && delta > 0;
  const bonus = eligible && Math.abs(error) <= tolerance ? 0.05 * delta : 0;
  const penalty = eligible ? 0.1 * Math.max(0, error - tolerance) : 0;
  const abstain = noChange && justified && preserved && inScope;
  return {
    status: eligible ? "eligible" : abstain ? "no-change" : "failed",
    delta,
    error,
    absoluteError: Math.abs(error),
    underestimated: error < 0,
    tolerance,
    bonus,
    penalty,
    adjusted: eligible ? delta + bonus - penalty : abstain ? 0 : -5,
    proposedIfUniqueWinner: eligible ? 0.1 * delta : 0,
  };
}

export function report(file, dir, evidence) {
  const c = frozen(file),
    start = read(join(dir, "start.json"));
  check(start.id === c.id);
  if (!existsSync(join(dir, "trial.json"))) {
    check(evidence === null);
    return { trial: start, status: "incomplete", adjusted: null };
  }
  const t = read(join(dir, "trial.json"));
  check(t.id === start.id && t.client === start.client && t.started === start.started);
  if (t.failure) {
    check(
      evidence === null && ["provider", "invalid-implementation", "invalid-forecast"].includes(t.failure),
    );
    if (t.failure !== "provider") {
      const phase = t.failure.slice(8);
      const record = t.phases.at(-1);
      const raw = readFileSync(join(dir, phase + ".txt"), "utf8");
      check(record.phase === phase && record.sha256 === digest(raw));
      try {
        (phase === "forecast" ? parseForecast : parsePatch)(raw);
      } catch {
        return { trial: t, status: t.failure, adjusted: -5 };
      }
      throw Error("Reply is valid");
    }
    return { trial: t, status: t.failure, adjusted: null };
  }
  const { trialID, forecast, patch } = submission(file, dir);
  if (evidence !== null) {
    check(
      evidence.trialID === trialID &&
        evidence.before === c.input.baseline &&
        text(evidence.review) &&
        count(evidence.checks) &&
        evidence.checks > 0 &&
        count(evidence.passed) &&
        evidence.passed <= evidence.checks &&
        evidence.preserved === (evidence.passed === evidence.checks),
    );
  }
  const result = score(forecast.forecast, !!patch.noChange, evidence, c.input.objective);
  if (abstains(forecast) !== Boolean(patch.noChange)) {
    Object.assign(result, {
      status: "proposal-mismatch",
      bonus: 0,
      penalty: 0,
      adjusted: -5,
      proposedIfUniqueWinner: 0,
    });
  }
  return { trial: t, trialID, forecast, evidence, ...result };
}
