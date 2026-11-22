#!/usr/bin/env bash
# 把手机屏幕投到电脑上，并用**电脑的键盘鼠标**操作手机（scrcpy）。
#
#   ./mobile/scripts/mirror-phone.sh
#
# 前置（只做一次）：
#   1. 手机：设置 → 关于手机 → 连点「版本号」7 次，打开开发者选项
#   2. 手机：开发者选项 → 打开「USB 调试」
#   3. 数据线连电脑，手机上弹「允许 USB 调试吗」→ 允许
set -euo pipefail

ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
ADB="$ANDROID_HOME/platform-tools/adb"
export ADB   # scrcpy 通过这个变量找 adb，避免它去用一个不存在的自带 adb

command -v scrcpy >/dev/null || { echo "没装 scrcpy：brew install scrcpy" >&2; exit 1; }

SERIAL="$("$ADB" devices | awk 'NR>1 && $2=="device" && $1 !~ /^emulator-/ {print $1; exit}')"
if [ -z "$SERIAL" ]; then
  cat >&2 <<'MSG'
没找到真机。检查三件事：
  1. 数据线插上了吗（有些线只能充电，不能传数据）
  2. 手机「开发者选项 → USB 调试」打开了吗
  3. 手机上有没有弹「允许 USB 调试」——点了允许吗
再看看 adb 有没有认到：
  /opt/homebrew/share/android-commandlinetools/platform-tools/adb devices
MSG
  exit 1
fi

echo "投屏设备：$SERIAL"
# --stay-awake：投屏时不锁屏；--max-size 控制清晰度，太大反而卡
exec scrcpy --serial "$SERIAL" --stay-awake --max-size 1600 --window-title "Couple AI（真机）"
