import {readFileSync, readdirSync, writeFileSync} from "node:fs";
import {parse} from "acorn";
import postcss from "postcss";

const root = new URL("../../learning_web/static/", import.meta.url);
const names = readdirSync(root).sort();
const scripts = names.filter(name => name.endsWith(".js"));
const functions = [], references = new Set(), bodies = new Map();
const assets = names.filter(name => /[.](?:html|js)$/.test(name))
  .map(name => readFileSync(new URL(name, root), "utf8")).join("\n");

function visit(node, parent, file, tokens) {
  if (!node || typeof node.type !== "string") return;
  const isFunction = ["FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"].includes(node.type);
  if (isFunction) {
    const name = node.id?.name || parent?.id?.name || parent?.key?.name;
    const location = file + ":" + node.loc.start.line;
    functions.push({name: name || null, location});
    const parts = tokens.filter(t => t.start >= node.body.start && t.end <= node.body.end)
      .map(t => [t.type.label, t.value]);
    if (parts.length >= 12) {
      const key = JSON.stringify(parts);
      if (!bodies.has(key)) bodies.set(key, []);
      bodies.get(key).push(location);
    }
  }
  if (node.type === "Identifier" && parent?.id !== node) references.add(node.name);
  for (const child of Object.values(node)) {
    if (Array.isArray(child)) child.forEach(item => visit(item, node, file, tokens));
    else if (child?.type) visit(child, node, file, tokens);
  }
}
for (const name of scripts) {
  const tokens = [];
  const tree = parse(readFileSync(new URL(name, root), "utf8"),
    {ecmaVersion: "latest", locations: true, onToken: tokens});
  visit(tree, null, name, tokens);
}
const cssCandidates = [];
for (const file of names.filter(n => n.endsWith(".css"))) {
  const sheet = postcss.parse(readFileSync(new URL(file, root), "utf8"));
  sheet.walkRules(rule => {
    for (const match of rule.selector.matchAll(/[.#]([a-zA-Z_][\w-]*)/g)) {
      if (!assets.includes(match[1])) cssCandidates.push({file, line: rule.source.start.line, selector: match[0]});
    }
  });
}
writeFileSync(process.argv[2], JSON.stringify({scripts, functions, cssCandidates,
  duplicateCandidates: [...bodies.values()].filter(group => group.length > 1),
  unusedNameCandidates: functions.filter(f => f.name && !references.has(f.name))
}, null, 2));
