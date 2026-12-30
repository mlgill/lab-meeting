// Single-round simulation. The model never supplies a path or a prompt template.
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { digest, freeze, save } from "./protocol.mjs";

export async function prepareLayout(file, sha, mode, client, dir, invoke) {
  const bytes = readFileSync(file);
  if (!["flat", "menu"].includes(mode) || digest(bytes) !== sha)
    throw Error("Check layout mode and frozen spec hash");
  const { input, references } = JSON.parse(bytes);
  const names = Object.keys(references);
  if (
    !names.length ||
    !names.every(
      (n) => /^[a-z][a-z0-9-]{0,63}$/.test(n) && typeof references[n] === "string" && references[n].trim(),
    )
  )
    throw Error("Invalid menu");
  mkdirSync(dir, { mode: 0o700 });
  // Validate the same synthetic-only contract before any native call.
  freeze(input, join(dir, "base.json"));
  const record = { mode, client, sha };
  let delivered = names;
  if (mode === "menu") {
    const prompt = [
      "Choose any references needed for this task. Use only the supplied text. Do not solve it yet.",
      'Return only JSON {"request":["name"]} or {"request":[]} if none apply.',
      input.contract,
      "Primary metric: " + input.metric,
      "Source:",
      input.source,
      "Reference menu:",
      ...names,
    ].join("\n");
    record.promptSHA256 = digest(prompt);
    const response = await invoke(prompt);
    record.meta = response.meta;
    if (response.failure) record.failure = response.failure;
    else {
      try {
        const parsed = JSON.parse(response.text);
        if (
          Object.keys(parsed).join() !== "request" ||
          !Array.isArray(parsed.request) ||
          !parsed.request.every((n) => names.includes(n))
        )
          throw Error();
        record.request = parsed.request;
        delivered = names.filter((n) => parsed.request.includes(n));
      } catch {
        record.failure = "invalid-request";
      }
    }
    if (record.failure) {
      save(join(dir, "layout.json"), record);
      return false;
    }
  }
  const blocks = delivered.map((n) => n + "\n" + references[n]);
  const contract = [input.contract, ...blocks].join("\n");
  const target = join(dir, "task.json");
  freeze({ ...input, contract }, target);
  save(join(dir, "layout.json"), { ...record, delivered, taskSHA256: digest(readFileSync(target)) });
  return true;
}
