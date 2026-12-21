/**
 * Zero-dependency, HTML-escaping single-line Python syntax highlighter.
 * Produces safe `<span class="tok-...">` markup suitable for dark code blocks.
 */

const KEYWORDS = new Set([
  "and",
  "as",
  "assert",
  "async",
  "await",
  "break",
  "class",
  "continue",
  "def",
  "del",
  "elif",
  "else",
  "except",
  "False",
  "finally",
  "for",
  "from",
  "global",
  "if",
  "import",
  "in",
  "is",
  "lambda",
  "None",
  "nonlocal",
  "not",
  "or",
  "pass",
  "raise",
  "return",
  "True",
  "try",
  "while",
  "with",
  "yield",
]);

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function wrap(cls, raw) {
  return `<span class="${cls}">${escapeHtml(raw)}</span>`;
}

/**
 * Highlight one line of Python source code with strict HTML escaping.
 * @param {string} line
 * @returns {string}
 */
export function highlightPythonLine(line) {
  const src = String(line ?? "");
  if (!src) return "";

  const parts = [];
  let i = 0;
  const n = src.length;
  let expectDefName = false;
  let seenNonWs = false;

  while (i < n) {
    const ch = src[i];

    if (ch === " " || ch === "\t") {
      let j = i + 1;
      while (j < n && (src[j] === " " || src[j] === "\t")) j += 1;
      parts.push(escapeHtml(src.slice(i, j)));
      i = j;
      continue;
    }

    // Comment runs to end of line.
    if (ch === "#") {
      parts.push(wrap("tok-com", src.slice(i)));
      break;
    }

    // Decorator at start of line.
    if (!seenNonWs && ch === "@") {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_.]/.test(src[j])) j += 1;
      if (j > i + 1) {
        parts.push(wrap("tok-dec", src.slice(i, j)));
        i = j;
        seenNonWs = true;
        continue;
      }
    }

    seenNonWs = true;

    // String literal (with optional prefix like f, r, b, u, fr, rf).
    let strStart = i;
    let quoteIdx = i;
    if (/[furbFURB]/.test(ch)) {
      let p = i;
      while (p < n && p - i < 2 && /[furbFURB]/.test(src[p])) p += 1;
      if (p < n && (src[p] === '"' || src[p] === "'")) {
        quoteIdx = p;
      }
    }
    if (src[quoteIdx] === '"' || src[quoteIdx] === "'") {
      const q = src[quoteIdx];
      const triple = src.slice(quoteIdx, quoteIdx + 3) === q.repeat(3);
      let j = quoteIdx + (triple ? 3 : 1);
      while (j < n) {
        if (src[j] === "\\") {
          j += 2;
          continue;
        }
        if (triple) {
          if (src.slice(j, j + 3) === q.repeat(3)) {
            j += 3;
            break;
          }
          j += 1;
        } else {
          if (src[j] === q) {
            j += 1;
            break;
          }
          j += 1;
        }
      }
      parts.push(wrap("tok-str", src.slice(strStart, Math.min(j, n))));
      i = Math.min(j, n);
      expectDefName = false;
      continue;
    }

    // Number literal.
    if (/[0-9]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[0-9_a-fA-FxXoObBeE.]/.test(src[j])) j += 1;
      parts.push(wrap("tok-num", src.slice(i, j)));
      i = j;
      expectDefName = false;
      continue;
    }

    // Identifier / keyword / definition name.
    if (/[A-Za-z_]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_]/.test(src[j])) j += 1;
      const word = src.slice(i, j);
      if (expectDefName) {
        parts.push(wrap("tok-def", word));
        expectDefName = false;
      } else if (KEYWORDS.has(word)) {
        parts.push(wrap("tok-kw", word));
        if (word === "def" || word === "class") {
          expectDefName = true;
        }
      } else {
        parts.push(escapeHtml(word));
      }
      i = j;
      continue;
    }

    parts.push(escapeHtml(ch));
    i += 1;
    expectDefName = false;
  }

  return parts.join("");
}
