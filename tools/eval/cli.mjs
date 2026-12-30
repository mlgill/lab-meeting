#!/usr/bin/env node
import { freeze, read, report, save, trial } from "./protocol.mjs";
process.umask(0o077);
const [cmd, ...args] = process.argv.slice(2);
if (cmd === "freeze" && args.length === 2) freeze(read(args[0]), args[1]);
else if (cmd === "run" && args.length === 4) {
  const [file, client, pins, dir] = args;
  const { complete, models } = await import("./providers.mjs");
  if (!Object.hasOwn(models, client)) throw Error("Unknown client");
  const pin = read(pins)[client];
  const result = await trial(file, dir, client, (prompt) => complete(client, pin, prompt, true));
  if (result.failure) {
    console.error(result.failure);
    process.exitCode = 1;
  }
} else if (cmd === "report" && args.length === 4) {
  const [file, dir, checks, out] = args;
  save(out, report(file, dir, checks === "-" ? null : read(checks)));
} else {
  console.error("freeze INPUT FROZEN | run FROZEN CLIENT PINS NEW_DIR | report FROZEN DIR CHECKS_OR_- OUT");
  process.exitCode = 2;
}
