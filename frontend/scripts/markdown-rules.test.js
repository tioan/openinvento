import assert from "node:assert/strict";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import Markdown from "react-markdown";
import { markdownOptions } from "../src/lib/markdown-rules.ts";

const render = (source) => renderToStaticMarkup(createElement(Markdown, markdownOptions, source)).replaceAll("\n", "");

test("plain text stays as written", () => {
  for (const [source, html] of [
    ["10*20*30 cm", "10*20*30 cm"],
    ["M8*1.25*20", "M8*1.25*20"],
    ["2**3**4", "2**3**4"],
    ["5 * 3 = 15 * 1", "5 * 3 = 15 * 1"],
    ["M3_x_10 and my_file_name.pdf", "M3_x_10 and my_file_name.pdf"],
    ["~5 cm to ~7 cm", "~5 cm to ~7 cm"],
    ["3* screws, 5* nuts", "3* screws, 5* nuts"],
    ["two\nlines", "two<br/>lines"],
    ["Title\n===", "Title<br/>==="],
    ["    indented", "indented"],
    ["[Shelf]: basement", "[Shelf]: basement"],
    ["<manual>\nmissing", "&lt;manual&gt;<br/>missing"],
    ["<img src=x onerror=alert(1)>", "&lt;img src=x onerror=alert(1)&gt;"],
    ["#no heading", "#no heading"],
    ["see\n2. floor", "see<br/>2. floor"],
  ]) {
    assert.equal(render(source), `<p>${html}</p>`, source);
  }
});

test("Markdown is rendered", () => {
  assert.equal(render("**bold** and *italic*, ~~gone~~"), "<p><strong>bold</strong> and <em>italic</em>, <del>gone</del></p>");
  assert.equal(render("**Warning**: hot (*very*)"), "<p><strong>Warning</strong>: hot (<em>very</em>)</p>");
  assert.equal(render("*a*\n**b**"), "<p><em>a</em><br/><strong>b</strong></p>");
  assert.equal(render("1995. flea market"), '<ol start="1995"><li>flea market</li></ol>');
  assert.equal(render("# of screws: 4"), "<h1>of screws: 4</h1>");
  assert.equal(render("> 5 V"), "<blockquote><p>5 V</p></blockquote>");
  assert.match(render("a|b\n-|-\n1|2"), /^<table><thead><tr><th>a<\/th><th>b<\/th>/);
  assert.match(render("- [x] done"), /type="checkbox" disabled="" checked=""/);
  assert.equal(render("`10*20*30`"), "<p><code>10*20*30</code></p>");
});

test("only web, mail and local links become links", () => {
  for (const url of ["https://example.org/a_b.pdf", "mailto:someone@example.org", "/app/areas", "#top"]) {
    assert.equal(render(`[go](${url})`), `<p><a href="${url}">go</a></p>`, url);
  }
  assert.match(render("see https://example.org/manual.pdf"), /<a href="https:\/\/example.org\/manual.pdf">/);

  for (const source of [
    "[go](//evil.example)",
    "[go](/\\evil.example)",
    "[go](/&#47;evil.example)",
    "[go](javascript:alert&#40;1&#41;)",
    "[go](data:text/html,x)",
    "[go](manual.pdf)",
    "[go](ftp://example.org)",
  ]) {
    assert.doesNotMatch(render(source), /<a|href/, source);
  }
  assert.equal(render("[go](//evil.example)"), "<p>[go](//evil.example)</p>");
});

test("images are links, so nothing is loaded", () => {
  assert.equal(render("![photo](https://example.org/x.png)"), '<p>!<a href="https://example.org/x.png">photo</a></p>');
  assert.equal(
    render("[![photo](https://example.org/x.png)](/app)"),
    '<p><a href="/app">photo</a></p>',
  );
  assert.equal(render("![photo](//evil.example/x.png)"), "<p>![photo](//evil.example/x.png)</p>");
});
