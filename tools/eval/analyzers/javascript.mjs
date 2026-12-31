import { parse } from "acorn";
import { Linter } from "eslint";
import sonarjs from "eslint-plugin-sonarjs";

const linter = new Linter({ configType: "flat" });
function complexity(source) {
  const messages = linter.verify(
    source,
    [
      {
        plugins: { sonarjs },
        rules: { complexity: ["error", 0], "sonarjs/cognitive-complexity": ["error", 0] },
      },
    ],
    { allowInlineConfig: false },
  );
  const cyclomatic = [],
    cognitive = [];
  for (const m of messages) {
    if (m.ruleId === "complexity") cyclomatic.push(Number(m.message.match(/complexity of (\d+)/)[1]));
    else if (m.ruleId === "sonarjs/cognitive-complexity")
      cognitive.push(Number(m.message.match(/from (\d+)/)[1]));
    else throw Error("Analysis failed: " + m.message);
  }
  while (cognitive.length < cyclomatic.length) cognitive.push(0);
  return { cyclomatic, cognitive };
}
export function measure(source) {
  const tree = parse(source, { ecmaVersion: 2024, sourceType: "module" });
  const statements = new Set(),
    dependencies = [];
  const counts = { decisions: 0, loops: 0, functions: 0, imports: 0, nesting: 0, statements: 0 };
  function visit(n, parent, depth) {
    if (!n?.type) return;
    const loop = /^(For(Of|In)?|While|DoWhile)Statement$/.test(n.type);
    const control = loop || ["IfStatement", "CatchClause", "ConditionalExpression"].includes(n.type);
    if (loop) counts.loops++;
    if (control || n.type === "LogicalExpression" || (n.type === "SwitchCase" && n.test)) counts.decisions++;
    if (control || n.type === "SwitchStatement") depth++;
    counts.nesting = Math.max(counts.nesting, depth);
    if (["FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"].includes(n.type))
      counts.functions++;
    if (n.type === "ImportDeclaration" || n.type === "ImportExpression") counts.imports++;
    if (n.source && ["ImportDeclaration", "ExportNamedDeclaration", "ExportAllDeclaration"].includes(n.type))
      dependencies.push(n.source.value);
    if (
      loop ||
      /^(Expression|Return|If|Throw|Switch|Try|Break|Continue)Statement$/.test(n.type) ||
      (n.type === "VariableDeclaration" && !/^For/.test(parent.type))
    ) {
      counts.statements++;
      statements.add(source.slice(n.start, n.end).replace(/\s+/g, " "));
    }
    for (const v of Object.values(n)) {
      if (Array.isArray(v)) v.forEach((child) => visit(child, n, depth));
      else if (v?.type) visit(v, n, depth);
    }
  }
  visit(tree, null, 0);
  return {
    ...counts,
    duplicateExtraStatements: counts.statements - statements.size,
    dependencies,
    ...complexity(source),
  };
}
