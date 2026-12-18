// Checks that every interface text has an English and a Ukrainian translation.
// Usage: node scripts/check_i18n.mjs [--list]
import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';

const root = path.resolve(import.meta.dirname, '..');
// Sample data for running the interface in a plain browser stays Russian.
const SAMPLES = new Set(['mockData.ts', 'ipc.ts', 'i18n.ts']);
const keys = new Map();
const errors = [];

function scan(file) {
  const source = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
  const at = (node) => `${path.relative(root, file)}:${source.getLineAndCharacterOfPosition(node.getStart()).line + 1}`;
  const visit = (node) => {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression)) {
      const texts = node.arguments.filter(ts.isStringLiteralLike).map((a) => a.text);
      if (node.expression.text === 't') {
        if (ts.isStringLiteralLike(node.arguments[0])) keys.set(texts[0], at(node));
        else errors.push(`${at(node)}: t() needs a plain text`);
      }
      if (/^plural(Word)?$/.test(node.expression.text) && texts.length === 3) keys.set(texts.join('|'), at(node));
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
}

(function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full);
    else if (/\.tsx?$/.test(entry.name) && !SAMPLES.has(entry.name)) scan(full);
  }
})(path.join(root, 'src'));

if (process.argv.includes('--list')) {
  console.log([...keys.keys()].join('\n'));
  process.exit(0);
}

const placeholders = (text) => [...text.matchAll(/\{\d\}/g)].map((m) => m[0]).sort().join();
const edges = (text) => `${/^\s/.test(text)}${/\s$/.test(text)}`;
for (const lang of ['en', 'uk']) {
  const dictionary = JSON.parse(fs.readFileSync(path.join(root, 'src/i18n', `${lang}.json`), 'utf8'));
  for (const [key, where] of keys) {
    const text = dictionary[key];
    if (!text) errors.push(`${lang}: no translation for "${key}" (${where})`);
    else if (placeholders(text) !== placeholders(key)) errors.push(`${lang}: other placeholders in "${text}"`);
    else if (edges(text) !== edges(key)) errors.push(`${lang}: other spaces around "${text}"`);
  }
  for (const key of Object.keys(dictionary)) if (!keys.has(key)) errors.push(`${lang}: unused text "${key}"`);
}

if (errors.length > 0) {
  console.error(errors.join('\n'));
  process.exit(1);
}
console.log(`${keys.size} texts, all translated`);
