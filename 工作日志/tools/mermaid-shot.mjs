#!/usr/bin/env node
/**
 * mermaid-shot.mjs — 把 Markdown 里的 mermaid 代码块渲染成 PNG，供 Word 等不支持
 * mermaid 的文档格式引用。
 *
 * 做法：把本机 mermaid 的 UMD 包内联进一个临时 HTML，用无头 Chrome 截图，再用
 * sharp 按"哨兵色"裁掉多余边距（与 ~/.dsh/tools/archify-shot.mjs 同一套思路）。
 * 不依赖网络，也不依赖 puppeteer。
 *
 * 用法：
 *   node mermaid-shot.mjs <input.md|input.mmd> <out.png> [--index N] [--scale N]
 *     --index  md 中第 N 个 mermaid 代码块（从 1 开始，默认 1）
 *     --scale  输出倍率，默认 2（保证 Word 里缩放后仍然清晰）
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";

const require = createRequire(import.meta.url);

const MERMAID_UMD = process.env.HOME + "/.dsh/profiles/desktop/node_modules/mermaid/dist/mermaid.min.js";
const SHARP_CANDIDATES = [
  process.env.HOME + "/.dsh/profiles/desktop/node_modules/sharp",
  process.env.HOME + "/.dsh/profiles/node_modules/sharp",
  "sharp",
];
const CHROME_CANDIDATES = [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
];
const SENTINEL = "#ff00ff";

let sharp;
for (const candidate of SHARP_CANDIDATES) {
  try { sharp = require(candidate); break; } catch { /* 试下一个 */ }
}

function parseArgs(argv) {
  const positional = [];
  const flags = { index: 1, scale: 2 };
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === "--index") flags.index = Number(argv[++i]);
    else if (argv[i] === "--scale") flags.scale = Number(argv[++i]);
    else positional.push(argv[i]);
  }
  return { positional, flags };
}

/** 取出 Markdown 中第 index 个 ```mermaid 代码块。 */
function extractBlock(text, index) {
  const blocks = [...text.matchAll(/```mermaid\n([\s\S]*?)```/g)].map((m) => m[1].trim());
  if (blocks.length === 0) throw new Error("输入文件里没有 ```mermaid 代码块");
  if (index < 1 || index > blocks.length) {
    throw new Error(`--index ${index} 超出范围（共 ${blocks.length} 个 mermaid 块）`);
  }
  return blocks[index - 1];
}

const { positional, flags } = parseArgs(process.argv.slice(2));
const [inputPath, outPath] = positional;
if (inputPath === undefined || outPath === undefined) {
  console.error("用法: node mermaid-shot.mjs <input.md|input.mmd> <out.png> [--index N] [--scale N]");
  process.exit(2);
}

const source = inputPath.endsWith(".md")
  ? extractBlock(fs.readFileSync(inputPath, "utf8"), flags.index)
  : fs.readFileSync(inputPath, "utf8").trim();

const mermaidUmd = fs.readFileSync(MERMAID_UMD, "utf8");
const resolvedOut = path.resolve(outPath);
fs.mkdirSync(path.dirname(resolvedOut), { recursive: true });

const workDir = fs.mkdtempSync(path.join(os.tmpdir(), "mermaid-shot-"));
const wrapperPath = path.join(workDir, "diagram.html");
const rawPath = path.join(workDir, "raw.png");
const profileDir = path.join(workDir, "chrome-profile");

// 用一个足够大的窗口截图，多出来的哨兵色边距由 sharp 裁掉。
const shotWidth = 2400;
const shotHeight = 3200;

const wrapper = `<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8">
<style>
  html, body { margin: 0; padding: 0; background: ${SENTINEL}; }
  #wrap { display: inline-block; background: #ffffff; padding: 34px 40px; }
  #wrap pre.mermaid { margin: 0; }
  .mermaid svg { font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; }
</style>
</head>
<body>
<div id="wrap"><pre class="mermaid">${source.replace(/&/g, "&amp;").replace(/</g, "&lt;")}</pre></div>
<script>${mermaidUmd}</script>
<script>
  mermaid.initialize({
    startOnLoad: true,
    theme: "base",
    fontFamily: '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
    themeVariables: {
      fontSize: "18px",
      primaryColor: "#eef3ff",
      primaryTextColor: "#101828",
      primaryBorderColor: "#3b6ff5",
      secondaryColor: "#f1f5f9",
      tertiaryColor: "#f8fafc",
      lineColor: "#64748b",
      textColor: "#101828",
      edgeLabelBackground: "#ffffff",
      clusterBkg: "#ffffff",
      clusterBorder: "#cbd5e1"
    },
    flowchart: { curve: "basis", nodeSpacing: 42, rankSpacing: 52, useMaxWidth: false, htmlLabels: true },
    mindmap: { useMaxWidth: false }
  });
</script>
</body>
</html>`;
fs.writeFileSync(wrapperPath, wrapper);

const chrome = CHROME_CANDIDATES.find((candidate) => fs.existsSync(candidate));
if (chrome === undefined) throw new Error("找不到 Chrome/Chromium，无法截图");

const result = spawnSync(chrome, [
  "--headless=new",
  "--disable-gpu",
  "--no-sandbox",
  "--hide-scrollbars",
  `--user-data-dir=${profileDir}`,
  "--force-device-scale-factor=1",
  `--window-size=${shotWidth},${shotHeight}`,
  "--virtual-time-budget=15000",
  `--screenshot=${rawPath}`,
  `file://${wrapperPath}`,
], { encoding: "utf8", timeout: 180000 });

if (!fs.existsSync(rawPath)) {
  const noise = (result.stderr ?? "").split("\n").filter((l) => l.includes("ERROR")).slice(0, 6);
  console.error(noise.join("\n"));
  throw new Error(`Chrome 没有生成截图（退出码 ${result.status}）`);
}

if (sharp === undefined) {
  fs.copyFileSync(rawPath, resolvedOut);
  console.log(`WARN: 没有找到 sharp，保留哨兵色边距 → ${resolvedOut}`);
} else {
  const trimmed = await sharp(rawPath).trim({ background: SENTINEL, threshold: 12 }).toBuffer();
  const meta = await sharp(trimmed).metadata();
  const scale = flags.scale;
  const info = await sharp(trimmed)
    .resize({ width: Math.round(meta.width * scale), kernel: "lanczos3" })
    .png()
    .toFile(resolvedOut);
  console.log(`wrote ${resolvedOut} ${info.width}x${info.height} ${info.width * info.height}px ${info.size} bytes（裁剪后 ${meta.width}x${meta.height}，放大 ${scale}x）`);
}

fs.rmSync(workDir, { recursive: true, force: true });
