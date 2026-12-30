import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

// Only explicitly supplied files are read. Never resolve or execute imports.
function graph(files) {
  const ids = new Map(files.map(({ file }, i) => [resolve(file), i]));
  if (ids.size !== files.length) throw Error("Repeated module");
  const direct = files.map(({ file, dependencies }) => {
    const edges = new Set();
    for (const spec of dependencies) {
      if (!/^\.\.?\//.test(spec)) throw Error("Expected relative static imports only");
      const target = ids.get(resolve(dirname(file), spec));
      if (target === undefined) throw Error("Include every relative dependency with exact suffix");
      edges.add(target);
    }
    return edges;
  });
  const reachable = direct.map((edges, i) => {
    const seen = new Set([i, ...edges]);
    for (const j of seen) for (const k of direct[j]) seen.add(k);
    return seen;
  });
  const cycles = [];
  const edges = [];
  let pairs = 0;
  const name = (i) => files[i].file;
  for (const [i, seen] of reachable.entries()) {
    for (const j of direct[i]) edges.push([name(i), name(j)]);
    pairs += seen.size;
    const component = [...seen].filter((j) => reachable[j].has(i)).sort((a, b) => a - b);
    if (component[0] === i && (component.length > 1 || direct[i].has(i))) cycles.push(component.map(name));
  }
  return { edges, cycles, reachableIncludingSelf: pairs, propagationCost: pairs / files.length ** 2 };
}

export async function metrics(language, paths) {
  if (language !== "js" && !(language === "py" && paths.length === 1))
    throw Error("Expected js FILE... or py FILE");
  const files = [];
  for (const file of paths) {
    const source = readFileSync(file, "utf8");
    const lines = source.split(/\r\n?|\n/);
    const common = {
      file,
      lines: source ? lines.length - Number(!lines.at(-1)) : 0,
      nonblank: lines.filter((line) => line.trim()).length,
    };
    if (language === "py") {
      const script = fileURLToPath(new URL("./analyzers/python.py", import.meta.url));
      const result = execFileSync("python3", ["-I", "-B", script], { input: source, encoding: "utf8" });
      files.push({ ...common, ...JSON.parse(result) });
    } else {
      const { measure } = await import("./analyzers/javascript.mjs");
      files.push({ ...common, ...measure(source) });
    }
  }
  return { language, files, architecture: files.length > 1 ? graph(files) : null };
}
