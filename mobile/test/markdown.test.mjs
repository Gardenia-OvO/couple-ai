// Markdown 渲染 + 消毒。
//
// 两条不同的责任：
//   ① 该渲染的要渲染（否则屏幕上全是星号，像程序出错）
//   ② 不该执行的要洗掉（模型可以在提问诱导下吐出 <script>、onerror=、javascript:）

import assert from "node:assert/strict";
import test from "node:test";

import { renderMarkdown } from "../src/markdown.js";

test("加粗和列表都渲染成标签", () => {
  const html = renderMarkdown("**重要**\n\n- 第一项\n- 第二项");

  assert.match(html, /<strong>重要<\/strong>/);
  assert.match(html, /<li>第一项<\/li>/);
  assert.doesNotMatch(html, /\*\*/); // 不该留下裸星号
});

test("普通换行也当换行（聊天里更符合直觉）", () => {
  assert.match(renderMarkdown("第一行\n第二行"), /<br\s*\/?>/);
});

test("代码块保留原文", () => {
  const html = renderMarkdown("```js\nconst a = 1;\n```");
  assert.match(html, /<pre><code class="language-js">/);
  assert.match(html, /const a = 1;/);
});

test("script 标签被洗掉", () => {
  const html = renderMarkdown("你好<script>alert(1)</script>");
  assert.doesNotMatch(html, /<script/i);
});

test("事件属性被洗掉", () => {
  const html = renderMarkdown('<img src=x onerror="alert(1)">');
  assert.doesNotMatch(html, /onerror/i);
});

test("javascript: 链接被换成占位", () => {
  const html = renderMarkdown("[点我](javascript:alert(1))");
  assert.doesNotMatch(html, /javascript:/i);
});

test("空字符串不炸", () => {
  assert.equal(renderMarkdown(""), "");
  assert.equal(renderMarkdown(undefined), "");
});
