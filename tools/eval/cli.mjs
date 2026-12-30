#!/usr/bin/env node
import { freeze, read, report, save, trial } from "./protocol.mjs";
process.umask(0o077);
const [cmd, ...args] = process.argv.slice(2);
if (cmd === "metrics" && args.length >= 2) {
  const { metrics } = await import("./metrics.mjs");
  console.log(JSON.stringify(await metrics(args[0], args.slice(1)), null, 2));
} else if (cmd === "freeze" && args.length === 2) freeze(read(args[0]), args[1]);
else if ((cmd === "run" && args.length === 4) || (cmd === "layout" && args.length === 6)) {
  const [file, client, pins, dir, sha, mode] = args;
  const { complete, models } = await import("./providers.mjs");
  if (!Object.hasOwn(models, client)) throw Error("Unknown client");
  const pin = read(pins)[client];
  const invoke = (prompt) => complete(client, pin, prompt, true);
  if (cmd === "layout") {
    const { prepareLayout } = await import("./layout.mjs");
    if (!(await prepareLayout(file, sha, mode, client, dir, invoke))) process.exitCode = 1;
  } else {
    const result = await trial(file, dir, client, invoke);
    if (result.failure) {
      console.error(result.failure);
      process.exitCode = 1;
    }
  }
} else if (cmd === "assess" && args.length === 1) {
  const { assess } = await import("./assess.mjs");
  console.log(JSON.stringify(assess(read(args[0])), null, 2));
} else if (cmd === "report" && args.length === 4) {
  const [file, dir, checks, out] = args;
  save(out, report(file, dir, checks === "-" ? null : read(checks)));
} else {
  console.error(
    "metrics js FILE... | metrics py FILE |",
    "assess INPUT | layout SPEC CLIENT PINS NEW_DIR SHA256 flat|menu | freeze INPUT FROZEN | run FROZEN CLIENT PINS NEW_DIR | report FROZEN DIR CHECKS_OR_- OUT",
  );
  process.exitCode = 2;
}
