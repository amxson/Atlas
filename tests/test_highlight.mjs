import assert from "node:assert/strict";
import test from "node:test";

import { highlightPythonLine } from "../atlas/static/highlight.js";

test("highlightPythonLine highlights decorators, keywords, defs, strings, numbers, and comments", () => {
  assert.equal(
    highlightPythonLine('    @app.get("/books") # list'),
    '    <span class="tok-dec">@app.get</span>(<span class="tok-str">&quot;/books&quot;</span>) <span class="tok-com"># list</span>'
  );
  assert.equal(
    highlightPythonLine("async def list_books(limit: int = 20):"),
    '<span class="tok-kw">async</span> <span class="tok-kw">def</span> <span class="tok-def">list_books</span>(limit: int = <span class="tok-num">20</span>):'
  );
  assert.equal(
    highlightPythonLine("class BookOut(BaseModel):"),
    '<span class="tok-kw">class</span> <span class="tok-def">BookOut</span>(BaseModel):'
  );
  assert.equal(
    highlightPythonLine('return f"hi {name}"'),
    '<span class="tok-kw">return</span> <span class="tok-str">f&quot;hi {name}&quot;</span>'
  );
});

test("highlightPythonLine escapes HTML to prevent XSS", () => {
  const out = highlightPythonLine('msg = "<script>alert(1)</script>" # <img src=x>');
  assert.ok(!out.includes("<script>"));
  assert.ok(!out.includes("<img"));
  assert.ok(out.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  assert.ok(out.includes("&lt;img src=x&gt;"));
});

test("highlightPythonLine handles empty input and escaped quotes cleanly", () => {
  assert.equal(highlightPythonLine(""), "");
  assert.equal(
    highlightPythonLine('x = "a\\"b" + 1'),
    'x = <span class="tok-str">&quot;a\\&quot;b&quot;</span> + <span class="tok-num">1</span>'
  );
});
