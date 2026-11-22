#!/usr/bin/env bash
# 改完代码后一条命令：打包 → 同步 → 装进模拟器/真机 → 启动。
#
#   ./mobile/scripts/dev-android.sh                 # 装进模拟器（后端用 10.0.2.2）
#   API_BASE=http://192.168.31.11:8000 ./mobile/scripts/dev-android.sh   # 装进真机
#
# `adb install -r` 是**覆盖安装**：App 的 localStorage（登录态、服务器地址）都会保留，
# 所以不存在「每次都从头登录」。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TOOLS="$ROOT/.tools"
ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
ADB="$ANDROID_HOME/platform-tools/adb"
GRADLE="${GRADLE:-$TOOLS/gradle/bin/gradle}"
JAVA_HOME="${JAVA_HOME:-$TOOLS/jdk21/Contents/Home}"

# 模拟器里访问宿主机的固定地址是 10.0.2.2（不是 localhost，也不是 192.168.x.x）
API_BASE="${API_BASE:-http://10.0.2.2:8000}"

export JAVA_HOME ANDROID_HOME

cd "$ROOT/mobile"

echo "① 打包网页（后端地址 ${API_BASE}）"
VITE_API_BASE="$API_BASE" pnpm build >/dev/null

echo "② 同步到 Android 工程"
npx cap sync android >/dev/null

echo "③ 出 APK"
(cd android && GRADLE_USER_HOME="$TOOLS/gradle-home" "$GRADLE" assembleDebug --no-daemon -q)

echo "④ 装到设备"
"$ADB" install -r android/app/build/outputs/apk/debug/app-debug.apk | tail -1

echo "⑤ 启动"
"$ADB" shell am start -n ai.couple.app/.MainActivity >/dev/null
echo "完成。改完代码再跑一次这条命令即可。"
