// 把模型回的 Markdown 变成 HTML。
//
// 为什么非做不可：模型默认就用 Markdown 说话（`**加粗**`、`- 列表`、代码块）。
// 不渲染的话，屏幕上会出现一堆星号，看起来像程序出错了。
//
// 为什么还要「洗一遍」：marked 不做任何消毒，而模型输出里可能出现
// `<script>`、`onerror=`、`javascript:` 这类东西（用户可以在提问里诱导它写出来）。
// 下面三段正则不是安全边界，只是「自己也用」这一档的下限；
// 真要开放给陌生人用，换 DOMPurify。

import { marked } from "marked";

marked.setOptions({
  gfm: true,      // 表格、删除线
  breaks: true,   // 单个换行也当换行 —— 聊天里更符合直觉
});

const DANGEROUS_TAGS = /<\/?(script|iframe|object|embed|style|link|meta|form)\b[^>]*>/gi;
const EVENT_HANDLERS = /\son[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi;
const JS_URLS = /(href|src)\s*=\s*("|')\s*javascript:[^"']*\2/gi;

export function renderMarkdown(text) {
  if (!text) return "";
  return marked
    .parse(text)
    .replace(DANGEROUS_TAGS, "")
    .replace(EVENT_HANDLERS, "")
    .replace(JS_URLS, '$1="#"');
}
