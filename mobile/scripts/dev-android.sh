#!/usr/bin/env bash
# 改完代码后一条命令：打包 → 同步 → 装进设备 → 启动。
#
#   ./mobile/scripts/dev-android.sh                 # 自动挑设备（优先模拟器）
#   TARGET=phone ./mobile/scripts/dev-android.sh    # 强制装到真机（自动用电脑局域网 IP）
#   TARGET=emulator ./mobile/scripts/dev-android.sh # 强制装到模拟器（后端用 10.0.2.2）
#
# `adb install -r` 是**覆盖安装**：App 里的登录态、服务器地址都会保留，
# 所以不存在「每次都从头登录」。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TOOLS="$ROOT/.tools"
ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
ADB="$ANDROID_HOME/platform-tools/adb"
GRADLE="${GRADLE:-$TOOLS/gradle/bin/gradle}"
JAVA_HOME="${JAVA_HOME:-$TOOLS/jdk21/Contents/Home}"
TARGET="${TARGET:-auto}"
export JAVA_HOME ANDROID_HOME

# ① 挑设备
DEVICES="$("$ADB" devices | awk 'NR>1 && $2=="device" {print $1}')"
if [ -z "$DEVICES" ]; then
  echo "没有可用的设备。" >&2
  echo "  模拟器：./mobile/scripts/emulator.sh" >&2
  echo "  真机：  数据线连上 + 手机里打开「USB 调试」并允许这台电脑" >&2
  exit 1
fi

SERIAL=""
KIND=""
while IFS= read -r d; do
  [ -z "$d" ] && continue
  case "$d" in
    emulator-*)
      if [ -z "$SERIAL" ] && [ "$TARGET" != "phone" ]; then SERIAL="$d"; KIND="emulator"; fi
      ;;
    *)
      if [ "$TARGET" != "emulator" ]; then SERIAL="$d"; KIND="phone"; break; fi
      ;;
  esac
done <<< "$DEVICES"
[ -z "$SERIAL" ] && { echo "找不到符合 TARGET=$TARGET 的设备（现有：$(echo $DEVICES)）" >&2; exit 1; }

# ② 后端地址：模拟器用 10.0.2.2（指向宿主机），真机用电脑的局域网 IP
if [ "$KIND" = "emulator" ]; then
  DEFAULT_API="http://10.0.2.2:8000"
else
  LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
  [ -z "$LAN_IP" ] && { echo "拿不到电脑的局域网 IP（没连 WiFi？）" >&2; exit 1; }
  DEFAULT_API="http://$LAN_IP:8000"
fi
API_BASE="${API_BASE:-$DEFAULT_API}"

echo "设备：${SERIAL}（${KIND}）"
echo "后端：$API_BASE"

cd "$ROOT/mobile"
echo "① 打包网页"
VITE_API_BASE="$API_BASE" pnpm build >/dev/null

echo "② 同步 Android 工程"
npx cap sync android >/dev/null

echo "③ 出 APK"
(cd android && GRADLE_USER_HOME="$TOOLS/gradle-home" "$GRADLE" assembleDebug --no-daemon -q 2>&1 | grep -v "SDK XML" || true)

echo "④ 装到 $SERIAL"
"$ADB" -s "$SERIAL" install -r android/app/build/outputs/apk/debug/app-debug.apk | tail -1

echo "⑤ 启动"
"$ADB" -s "$SERIAL" shell am start -n ai.couple.app/.MainActivity >/dev/null
echo "完成。改完代码再跑一次即可。"
