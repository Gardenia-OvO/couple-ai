#!/usr/bin/env bash
# 启动（或复用）一台安卓模拟器。
#
#   ./mobile/scripts/emulator.sh          # 有窗口
#   HEADLESS=1 ./mobile/scripts/emulator.sh   # 不开窗口（CI 或只截图时用）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
ADB="$ANDROID_HOME/platform-tools/adb"
EMULATOR="$ANDROID_HOME/emulator/emulator"
AVD="${AVD:-couple}"

if "$ADB" devices | grep -q "emulator-.*device$"; then
  echo "模拟器已经在跑：$(  "$ADB" devices | grep emulator | head -1 )"
  exit 0
fi

ARGS=(-avd "$AVD" -no-boot-anim -netdelay none -netspeed full)
[ "${HEADLESS:-0}" = "1" ] && ARGS+=(-no-window -gpu swiftshader_indirect)

echo "启动 ${AVD} …（首次启动要 1–2 分钟）"
"$EMULATOR" "${ARGS[@]}" >/tmp/emulator.log 2>&1 &
"$ADB" wait-for-device

# 等系统真正开完机，而不是只要设备上线
until [ "$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; do sleep 2; done
echo "已就绪：$("$ADB" shell getprop ro.build.version.release | tr -d '\r') $("$ADB" shell wm size | tr -d '\r')"
