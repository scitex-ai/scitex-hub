/**
 * Finds text that is put into HTML source without being escaped.
 *
 * Looked at: every template string (or "a" + b) that reads as HTML, wherever it
 * stands, and everything assigned to innerHTML and its relatives. Each value in
 * it is followed inside its own file: literals, numbers, escaped values, and
 * strings, functions and lists built only from those are fine. Anything else is
 * reported by its source text.
 */
import ts from "typescript";

export interface Finding {
  line: number;
  expression: string;
}

/** Escape &, <, > and both quotes. Sanitizers of a whole piece: SANITIZES. */
const ESCAPES = new Set(["escapeHtml", "encodeURIComponent"]);
const SANITIZES = /(?:purify|sanitizer)\.sanitize$/i;
const NUMBERS = new Set([
  "Number", "parseInt", "parseFloat", "toFixed", "indexOf", "round", "floor", "ceil", "min", "max", "abs",
  "toLocaleString", "toLocaleDateString", "toLocaleTimeString",
]);
/** What these give is made of what they were called on (and of their arguments). */
const PASSES_ON = new Set([
  "join", "filter", "slice", "sort", "reverse", "trim", "concat", "repeat", "substring", "split", "replace",
  "toUpperCase", "toLowerCase",
]);
const HTML_PROPERTIES = new Set(["innerHTML", "outerHTML", "srcdoc"]);
const HTML_CALLS: Record<string, number> = {
  insertAdjacentHTML: 1, createContextualFragment: 0, write: 0, writeln: 0,
};
const LOOKS_LIKE_HTML = /<\/?[a-z][a-z0-9-]*(?:[\s>/]|$)/i;
const KEYWORDS = [ts.SyntaxKind.TrueKeyword, ts.SyntaxKind.FalseKeyword, ts.SyntaxKind.NullKeyword];
const ASSIGNS = [ts.SyntaxKind.EqualsToken, ts.SyntaxKind.PlusEqualsToken];
const EITHER = [ts.SyntaxKind.BarBarToken, ts.SyntaxKind.QuestionQuestionToken, ts.SyntaxKind.PlusToken];

const nameOf = (node: ts.Node): string =>
  ts.isIdentifier(node) ? node.text : ts.isPropertyAccessExpression(node) ? node.name.text : "";

const isFunction = (node: ts.Node | undefined): node is ts.ArrowFunction | ts.FunctionExpression =>
  !!node && (ts.isArrowFunction(node) || ts.isFunctionExpression(node));

/** The running number of a forEach or map callback. */
const isPosition = (node: ts.ParameterDeclaration): boolean =>
  node.parent.parameters[1] === node && ts.isCallExpression(node.parent.parent) &&
  ["forEach", "map"].includes(nameOf(node.parent.parent.expression));

const isNumber = (node: ts.ParameterDeclaration | ts.PropertySignature): boolean =>
  !!node.type && (ts.isUnionTypeNode(node.type) ? [...node.type.types] : [node.type]).every((type) =>
    [ts.SyntaxKind.NumberKeyword, ts.SyntaxKind.UndefinedKeyword].includes(type.kind) || type.getText() === "null");

/** The fixed text of a string expression, with 0 for each value in it. */
function text(node: ts.Expression): string {
  if (ts.isParenthesizedExpression(node)) return text(node.expression);
  if (ts.isStringLiteralLike(node)) return node.text;
  if (ts.isTemplateExpression(node)) return [node.head.text, ...node.templateSpans.map((s) => s.literal.text)].join("0");
  return ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken
    ? text(node.left) + text(node.right) : "";
}

function returned(fn: ts.FunctionLikeDeclaration): ts.Expression[] {
  const { body } = fn as ts.FunctionDeclaration;
  if (!body) return [];
  if (!ts.isBlock(body)) return [body as unknown as ts.Expression];
  const out: ts.Expression[] = [];
  (function walk(node: ts.Node): void {
    if (ts.isReturnStatement(node) && node.expression) out.push(node.expression);
    if (!ts.isFunctionLike(node)) ts.forEachChild(node, walk);
  })(body);
  return out;
}

export function scanScript(source: string, fileName = "script.ts"): Finding[] {
  const file = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true,
    fileName.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const values = new Map<string, ts.Expression[]>();
  const functions = new Map<string, ts.FunctionLikeDeclaration[]>();
  const opaque = new Set<string>(); // parameters, loop variables, taken-apart objects
  const positions = new Set<string>(); // and parameters declared as numbers
  const numbers = new Set<string>(); // fields this file declares as numbers
  const others = new Set<string>();
  const push = <T>(map: Map<string, T[]>, key: string, value: T) => map.set(key, [...(map.get(key) ?? []), value]);

  (function collect(node: ts.Node): void {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name)) {
      const { initializer: init, parent } = node;
      if (isFunction(init)) push(functions, node.name.text, init);
      else if (init) push(values, node.name.text, init);
      else if (ts.isForOfStatement(parent.parent) || ts.isForInStatement(parent.parent)) opaque.add(node.name.text);
    } else if (ts.isBindingElement(node) && ts.isIdentifier(node.name)) {
      const from = node.parent.parent;
      if (ts.isVariableDeclaration(from) && from.initializer) push(values, node.name.text, from.initializer);
      else opaque.add(node.name.text);
    } else if (ts.isParameter(node) && ts.isIdentifier(node.name)) {
      (isPosition(node) || isNumber(node) ? positions : opaque).add(node.name.text);
    } else if (ts.isPropertySignature(node)) {
      (isNumber(node) ? numbers : others).add(node.name.getText(file));
    } else if ((ts.isFunctionDeclaration(node) || ts.isMethodDeclaration(node)) && node.name) {
      push(functions, node.name.getText(file), node);
    } else if (ts.isBinaryExpression(node) && ts.isIdentifier(node.left) && ASSIGNS.includes(node.operatorToken.kind)) {
      push(values, node.left.text, node.right);
    } else if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) &&
      node.expression.name.text === "push" && ts.isIdentifier(node.expression.expression)) {
      for (const argument of node.arguments) push(values, node.expression.expression.text, argument);
    }
    ts.forEachChild(node, collect);
  })(file);

  /** True when only this file's own literals, numbers and escaped values get through. */
  const busy = new Set<ts.Node>();
  let root: ts.Node | null = null;
  function plain(node: ts.Expression): boolean {
    if (busy.has(node)) return true; // html = html + ...
    busy.add(node);
    const result = check(node);
    busy.delete(node);
    return result;
  }
  function check(node: ts.Expression): boolean {
    if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node)) return plain(node.expression);
    if (ts.isStringLiteralLike(node) || ts.isNumericLiteral(node) || ts.isRegularExpressionLiteral(node)) return true;
    if (KEYWORDS.includes(node.kind) || isFunction(node)) return true;
    if (ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node) || ts.isTypeOfExpression(node)) return true;
    // HTML inside HTML is looked at by itself, see the walk below.
    if (node !== root && LOOKS_LIKE_HTML.test(text(node))) return true;
    if (ts.isTemplateExpression(node)) return node.templateSpans.every((span) => plain(span.expression));
    if (ts.isArrayLiteralExpression(node)) return node.elements.every((e) => plain(ts.isSpreadElement(e) ? e.expression : e));
    if (ts.isObjectLiteralExpression(node)) return node.properties.every((p) => ts.isPropertyAssignment(p) && plain(p.initializer));
    if (ts.isConditionalExpression(node)) return plain(node.whenTrue) && plain(node.whenFalse);
    if (ts.isBinaryExpression(node)) {
      const kind = node.operatorToken.kind;
      if (EITHER.includes(kind)) return plain(node.left) && plain(node.right);
      const right = [ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.EqualsToken].includes(kind);
      return right ? plain(node.right) : true; // comparison or arithmetic
    }
    if (ts.isIdentifier(node)) {
      if (node.text === "undefined") return true;
      if (opaque.has(node.text)) return false;
      return positions.has(node.text) || !!values.get(node.text)?.every(plain);
    }
    if (ts.isPropertyAccessExpression(node)) {
      if (["length", "size", "innerHTML"].includes(node.name.text)) return true;
      if (numbers.has(node.name.text) && !others.has(node.name.text)) return true;
      return ts.isIdentifier(node.expression) && plain(node.expression); // a table written in this file
    }
    if (ts.isElementAccessExpression(node)) return plain(node.expression);
    if (!ts.isCallExpression(node)) return false;
    const name = nameOf(node.expression);
    if (ESCAPES.has(name) || NUMBERS.has(name) || SANITIZES.test(node.expression.getText(file))) return true;
    if (ts.isPropertyAccessExpression(node.expression)) {
      const callback = node.arguments[0];
      if (name === "map" && callback) return isFunction(callback) ? returned(callback).every(plain) : own(nameOf(callback));
      if (PASSES_ON.has(name)) return plain(node.expression.expression) && node.arguments.every(plain);
    }
    return own(name);
  }
  /** Calls of a function of this file: what it returns. */
  function own(name: string): boolean {
    return ESCAPES.has(name) || !!functions.get(name)?.every((fn) => {
      const results = returned(fn);
      return results.length > 0 && results.every(plain);
    });
  }

  const found = new Map<number, Finding>();
  /** Report the smallest parts that are not plain. */
  function parts(node: ts.Expression): void {
    root = node;
    if (plain(node)) return;
    if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node)) return parts(node.expression);
    if (ts.isTemplateExpression(node)) return node.templateSpans.forEach((span) => parts(span.expression));
    if (ts.isConditionalExpression(node)) return [node.whenTrue, node.whenFalse].forEach(parts);
    if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken) return [node.left, node.right].forEach(parts);
    const start = node.getStart(file);
    found.set(start, {
      line: file.getLineAndCharacterOfPosition(start).line + 1,
      expression: node.getText(file).replace(/\s+/g, " "),
    });
  }

  (function walk(node: ts.Node): void {
    if (ts.isBinaryExpression(node) && ts.isPropertyAccessExpression(node.left) &&
      HTML_PROPERTIES.has(node.left.name.text) && ASSIGNS.includes(node.operatorToken.kind)) {
      parts(node.right);
    } else if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) &&
      Object.hasOwn(HTML_CALLS, node.expression.name.text)) {
      const { expression, name } = node.expression;
      const argument = node.arguments[HTML_CALLS[name.text]];
      if (argument && (!name.text.startsWith("write") || /doc(?:ument)?$/i.test(expression.getText(file)))) parts(argument);
    } else if (ts.isPropertyAssignment(node) && node.name.getText(file) === "__html") {
      parts(node.initializer);
    } else if ((ts.isTemplateExpression(node) || ts.isBinaryExpression(node)) && LOOKS_LIKE_HTML.test(text(node))) {
      parts(node);
    }
    ts.forEachChild(node, walk);
  })(file);

  return [...found.values()].sort((a, b) => a.line - b.line);
}

/** The scripts written inside an HTML page, at the lines they have there. */
export function scanPage(html: string): Finding[] {
  const found: Finding[] = [];
  for (const match of html.matchAll(/(<script\b([^>]*)>)([\s\S]*?)<\/script[^>]*>/gi)) {
    if (/type=["'](?!module|text\/javascript)/i.test(match[2])) continue;
    const before = html.slice(0, match.index + match[1].length).split("\n").length - 1;
    const code = match[3]
      .replace(/\{%[\s\S]*?%\}|\{#[\s\S]*?#\}/g, (tag) => tag.replace(/[^\n]/g, " "))
      .replace(/\{\{[\s\S]*?\}\}/g, (tag) => "0".repeat(tag.length));
    for (const { line, expression } of scanScript(code)) found.push({ line: line + before, expression });
  }
  return found;
}
