#!/usr/bin/env bash
# 把 .docx 渲染成 PDF，用来肉眼检查排版（表格有没有错位、段落有没有重复）。
#
#   ./工作日志/tools/render-docx.sh Couple_AI_项目企划书.docx [输出目录]
#
# 这台机器上「装好 LibreOffice 也渲染不出中文」有两个坑，这个脚本把两个都绕了：
#
#   坑 1：LibreOffice 默认往 ~/Library/Application Support 写用户配置，
#         在某些环境（沙箱 / 权限不足）下直接报
#         "User installation could not be completed"，一个字节都转不出来。
#         绕法：-env:UserInstallation 指到一个临时目录。
#
#   坑 2：文档里写的是 Windows 字体（微软雅黑 / 宋体），macOS 没有这两个字体，
#         fontconfig 又因为缓存目录不可写而扫描不到系统字体，于是中文全变成方框（tofu）。
#         绕法：给一份自己的 fonts.conf，把这两个字体名映射到 Hiragino Sans GB / Songti SC，
#         并把缓存目录指到可写位置。
#
# 想再看图（而不是只看 PDF）：用带 PyMuPDF 的解释器逐页导出
#   /Users/ahs/.ppt-master/venv/bin/python -c "import pymupdf; d=pymupdf.open('x.pdf'); [p.get_pixmap(dpi=100).save(f'page{i+1}.png') for i,p in enumerate(d)]"

set -euo pipefail

DOCX="${1:?用法: render-docx.sh <docx 文件> [输出目录]}"
OUT="${2:-/tmp/render}"
SOFFICE="/Applications/LibreOffice.app/Contents/MacOS/soffice"
WORK="$(mktemp -d /tmp/render-docx.XXXXXX)"
PROFILE="$WORK/profile"      # 坑 1：用户配置放临时目录
FCCONF="$WORK/fonts.conf"    # 坑 2：自定义字体映射

[ -x "$SOFFICE" ] || { echo "没装 LibreOffice：brew install --cask libreoffice" >&2; exit 1; }

mkdir -p "$OUT" "$PROFILE" "$WORK/fc-cache"

cat > "$FCCONF" <<'XML'
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>/System/Library/Fonts</dir>
  <dir>/System/Library/Fonts/Supplemental</dir>
  <dir>/Library/Fonts</dir>
  <dir>~/Library/Fonts</dir>
  <cachedir>FC_CACHE_PLACEHOLDER</cachedir>
  <match target="pattern">
    <test name="family"><string>微软雅黑</string></test>
    <edit name="family" mode="assign" binding="same"><string>Hiragino Sans GB</string></edit>
  </match>
  <match target="pattern">
    <test name="family"><string>Microsoft YaHei</string></test>
    <edit name="family" mode="assign" binding="same"><string>Hiragino Sans GB</string></edit>
  </match>
  <match target="pattern">
    <test name="family"><string>宋体</string></test>
    <edit name="family" mode="assign" binding="same"><string>Songti SC</string></edit>
  </match>
  <match target="pattern">
    <test name="family"><string>SimSun</string></test>
    <edit name="family" mode="assign" binding="same"><string>Songti SC</string></edit>
  </match>
</fontconfig>
XML
sed -i '' "s#FC_CACHE_PLACEHOLDER#$WORK/fc-cache#" "$FCCONF"

FONTCONFIG_FILE="$FCCONF" XDG_CACHE_HOME="$WORK/fc-cache" \
  "$SOFFICE" -env:UserInstallation="file://$PROFILE" \
  --headless --norestore --convert-to pdf --outdir "$OUT" "$DOCX" 2>&1 | tail -3

echo "→ $OUT/$(basename "${DOCX%.*}").pdf"
