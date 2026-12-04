import {readFileSync, readdirSync, writeFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {parse} from "acorn";
import postcss from "postcss";

const root = process.argv[3] ? pathToFileURL(resolve(process.argv[3]) + "/") : new URL("../../learning_web/static/", import.meta.url);
const names = readdirSync(root).sort();
const scripts = names.filter(name => name.endsWith(".js"));
const functions = [], references = new Set(), bodies = new Map();
const assets = names.filter(name => /[.](?:html|js)$/.test(name))
  .map(name => readFileSync(new URL(name, root), "utf8")).join("\n");

function visit(node, parent, file, tokens, owner) {
  if (!node || typeof node.type !== "string") return;
  const isFunction = ["FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"].includes(node.type);
  if (isFunction) {
    const name = node.id?.name || parent?.id?.name || parent?.key?.name;
    const location = file + ":" + node.loc.start.line;
    owner = {name: name || null, location, calls: new Set(), complexity: 1};
    functions.push(owner);
    const parts = tokens.filter(t => t.start >= node.body.start && t.end <= node.body.end)
      .map(t => [t.type.label, t.value]);
    if (parts.length >= 12) {
      const key = JSON.stringify(parts);
      if (!bodies.has(key)) bodies.set(key, []);
      bodies.get(key).push(location);
    }
  }
  if (owner && node.type === "CallExpression" && node.callee.type === "Identifier") owner.calls.add(node.callee.name);
  if (owner && ["IfStatement", "ConditionalExpression", "ForStatement", "ForOfStatement", "ForInStatement",
    "WhileStatement", "DoWhileStatement", "SwitchCase", "CatchClause", "LogicalExpression"].includes(node.type)) {
    owner.complexity++;
  }
  if (node.type === "Identifier" && parent?.id !== node) references.add(node.name);
  for (const child of Object.values(node)) {
    if (Array.isArray(child)) child.forEach(item => visit(item, node, file, tokens, owner));
    else if (child?.type) visit(child, node, file, tokens, owner);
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
const namesToLocations = new Map();
for (const item of functions.filter(f => f.name)) {
  if (!namesToLocations.has(item.name)) namesToLocations.set(item.name, []);
  namesToLocations.get(item.name).push(item);
}
const callEdges = Object.fromEntries(functions.map(f => [f.location, [...f.calls]
  .flatMap(name => namesToLocations.get(name)?.length === 1 ? [namesToLocations.get(name)[0].location] : [])])
  .filter(([, links]) => links.length));
const callResolution = {identifierExpressions: functions.reduce((total, f) => total + f.calls.size, 0),
  resolvedPairs: Object.values(callEdges).reduce((total, links) => total + links.length, 0)};
writeFileSync(process.argv[2], JSON.stringify({scripts, functions: functions.map(({calls, ...item}) => item),
  callEdges, callResolution, cssCandidates,
  duplicateCandidates: [...bodies.values()].filter(group => group.length > 1),
  unusedNameCandidates: functions.filter(f => f.name && !references.has(f.name))
}, null, 2));
