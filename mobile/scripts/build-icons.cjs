// 单独生成已入库的图标。常规应用构建无需安装 sharp。
// cd mobile && npm install --prefix scripts --no-save --package-lock=false sharp@0.35.6
// node scripts/build-icons.cjs
const fs = require("node:fs/promises");
const path = require("node:path");
const sharp = require("sharp");
const root = path.resolve(__dirname, "..");
const android = "android/app/src/main/res";
const ios = "ios/App/App/Assets.xcassets";
const densities = [
  ["mdpi", 1, 480, 320], ["hdpi", 1.5, 800, 480], ["xhdpi", 2, 1280, 720],
  ["xxhdpi", 3, 1600, 960], ["xxxhdpi", 4, 1920, 1280],
];

async function main() {
  const svg = await fs.readFile(path.join(root, "assets/icon-source.svg"), "utf8");
  const background = svg.match(/<rect [^>]*fill="(#[0-9A-F]{6})"\/>/);
  if (!background) throw Error("缺少图标背景色");
  const teal = background[1];
  const mark = svg.replace(background[0], "").replace("<svg ", '<svg width="460" height="460" ');
  const mono = mark.replace(/fill="#[0-9A-F]{6}"/g, 'fill="#FFFFFF"');

  // 直接渲染矢量前景，让两枚 i 保持相同的比例和基线。圆角由各系统施加。
  async function render(file, width, { height = width, size = width, transparent, round, white } = {}) {
    const x = (width - size) / 2;
    const y = (height - size) / 2;
    const bg = transparent ? "" : round
      ? `<circle cx="${width/2}" cy="${width/2}" r="${width/2}" fill="${teal}"/>`
      : `<rect width="100%" height="100%" fill="${teal}"/>`;
    const layer = `<g transform="translate(${x} ${y}) scale(${size/460})">${white ? mono : mark}</g>`;
    const source = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">${bg}${layer}</svg>`;
    const out = path.join(root, file);
    await fs.mkdir(path.dirname(out), { recursive: true });
    const image = sharp(Buffer.from(source), { density: width > 512 ? 72 : 288 }).resize(width, height);
    if (!transparent && !round) image.removeAlpha();
    await image.png({ compressionLevel: 9 }).toFile(out);
  }

  await render("assets/icon-source.png", 1024);
  for (const [name, size] of [["favicon", 32], ["apple-touch-icon", 180], ["icon-192", 192], ["icon-512", 512]]) {
    await render(`public/${name}.png`, size);
  }
  await render(`${ios}/AppIcon.appiconset/AppIcon-512@2x.png`, 1024);
  for (const suffix of ["", "-1", "-2"]) {
    await render(`${ios}/Splash.imageset/splash-2732x2732${suffix}.png`, 2732, { size: 520 });
  }
  for (const [name, scale, w, h] of densities) {
    const dir = `${android}/mipmap-${name}`;
    await render(`${dir}/ic_launcher.png`, 48 * scale);
    await render(`${dir}/ic_launcher_round.png`, 48 * scale, { round: true });
    // 108dp 前景中图形距中心不超过 33dp，适配圆形等不同启动器遮罩。
    await render(`${dir}/ic_launcher_foreground.png`, 108 * scale, { size: 78 * scale, transparent: true });
    await render(`${android}/drawable-${name}/ic_stat_insync.png`, 24 * scale, { transparent: true, white: true, size: 28 * scale });
    await render(`${android}/drawable-land-${name}/splash.png`, w, { height: h, size: 96 * scale });
    await render(`${android}/drawable-port-${name}/splash.png`, h, { height: w, size: 96 * scale });
  }
  await render(`${android}/drawable/splash.png`, 480, { height: 320, size: 96 });
  await fs.writeFile(path.join(root, android, "values/ic_launcher_background.xml"),
    `<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">${teal}</color>\n</resources>\n`);
}

main().catch(error => { console.error(error); process.exitCode = 1; });
