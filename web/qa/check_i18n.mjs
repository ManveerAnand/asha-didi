#!/usr/bin/env node
/**
 * CI / QA guard (uses the TypeScript AST already installed in web/node_modules):
 * 1. Fails if any JsxText node in web/src/*.tsx contains letters (must come from i18n t()).
 * 2. Fails if any string literal in aria-label / placeholder / title JsxAttribute contains letters.
 * 3. Verifies identical keys and zero script mixing inside web/src/i18n.ts.
 */
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const SRC = join(ROOT, "src");

const errors = [];
const CHECKED_ATTRS = new Set(["aria-label", "placeholder", "title"]);
const HAS_LETTERS = /[A-Za-z\u0900-\u097F]/;

function checkTsx(file) {
  const sourceText = readFileSync(file, "utf8");
  const sf = ts.createSourceFile(file, sourceText, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const rel = relative(ROOT, file).replaceAll("\\", "/");

  function pos(node) {
    const { line } = sf.getLineAndCharacterOfPosition(node.getStart(sf));
    return `${rel}:${line + 1}`;
  }

  function visit(node) {
    if (ts.isJsxText(node)) {
      const text = node.getText(sf).trim();
      const withoutSymbols = text.replace(/[0-9₹·•—–\-+/:().,!?"'’‘…⇄→←\s]/g, "");
      if (HAS_LETTERS.test(withoutSymbols)) {
        errors.push(`${pos(node)} literal JSX text: ${JSON.stringify(text)}`);
      }
    } else if (ts.isJsxAttribute(node)) {
      const name = node.name.getText(sf);
      if (CHECKED_ATTRS.has(name) && node.initializer && ts.isStringLiteral(node.initializer)) {
        const val = node.initializer.text;
        if (HAS_LETTERS.test(val)) {
          errors.push(`${pos(node)} literal ${name}=${JSON.stringify(val)}`);
        }
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);
}

function checkI18n() {
  const file = join(SRC, "i18n.ts");
  const src = readFileSync(file, "utf8");

  const extractBlock = (name) => {
    const startRe = new RegExp(`const ${name}(?::\\s*Record<[^>]+>)?\\s*=\\s*\\{`);
    const match = startRe.exec(src);
    if (!match) {
      errors.push(`src/i18n.ts: could not find dict "${name}"`);
      return {};
    }
    let i = match.index + match[0].length;
    let depth = 1;
    while (i < src.length && depth > 0) {
      if (src[i] === "{") depth++;
      else if (src[i] === "}") depth--;
      i++;
    }
    const body = src.slice(match.index + match[0].length, i - 1);
    const entries = {};
    const entryRe = /^\s*([A-Za-z0-9_]+)\s*:\s*"((?:\\.|[^"\\])*)"/gm;
    let m;
    while ((m = entryRe.exec(body))) {
      entries[m[1]] = m[2];
    }
    return entries;
  };

  const hi = extractBlock("hi");
  const hinglish = extractBlock("hinglish");
  const en = extractBlock("en");

  // Copy rule: no dashes or dot chains in anything she reads.
  for (const [name, dict] of [["hi", hi], ["hinglish", hinglish], ["en", en]]) {
    for (const [k, v] of Object.entries(dict)) {
      if (/[—–·]| - /.test(v)) errors.push(`src/i18n.ts: ${name}.${k} has a dash or dot chain: "${v}"`);
    }
  }

  const hiKeys = new Set(Object.keys(hi));
  for (const [name, dict] of [["hinglish", hinglish], ["en", en]]) {
    for (const k of hiKeys) {
      if (!(k in dict)) errors.push(`src/i18n.ts: missing key "${k}" in ${name}`);
    }
    for (const k of Object.keys(dict)) {
      if (!hiKeys.has(k)) errors.push(`src/i18n.ts: extra key "${k}" in ${name}`);
    }
  }

  for (const [k, v] of Object.entries(hi)) {
    const cleaned = v.replace(/\{[a-zA-Z0-9_]+\}/g, "").replace(/\b(?:BP|Hb)\b/g, "");
    if (/[A-Za-z]/.test(cleaned)) {
      errors.push(`src/i18n.ts: hi.${k} contains Latin letters: "${v}"`);
    }
  }
  for (const [name, dict] of [["hinglish", hinglish], ["en", en]]) {
    for (const [k, v] of Object.entries(dict)) {
      if (/[\u0900-\u097F]/.test(v)) {
        errors.push(`src/i18n.ts: ${name}.${k} contains Devanagari: "${v}"`);
      }
    }
  }
}

for (const entry of readdirSync(SRC)) {
  if (entry.endsWith(".tsx")) checkTsx(join(SRC, entry));
}
checkI18n();

if (errors.length) {
  console.error(`i18n check failed with ${errors.length} issue(s):`);
  for (const e of errors) console.error("  - " + e);
  process.exit(1);
}
console.log("i18n check passed: 0 hard-coded JSX strings, 0 script-mixing issues.");
