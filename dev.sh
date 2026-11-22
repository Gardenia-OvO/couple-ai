#!/usr/bin/env bash
# 一键把整套东西跑起来：后端 → 安卓模拟器 → 打包装包 → 打开 App。
#
#   ./dev.sh
#
# 三步都是「已经在跑就跳过」，所以随时重复执行都安全。
# 在 PyCharm 里对应 Run 配置「一键跑起来」。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
ADB="$ANDROID_HOME/platform-tools/adb"
BACKEND="http://127.0.0.1:8000"

cd "$ROOT"

# ① 后端：跑着就不动，没跑就后台起一个（日志在 /tmp/uvicorn.log）
if curl -sf -m 2 "$BACKEND/health" >/dev/null; then
  echo "① 后端已在运行：$BACKEND"
else
  echo "① 启动后端 …"
  nohup .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 >/tmp/uvicorn.log 2>&1 &
  for _ in $(seq 1 30); do
    curl -sf -m 1 "$BACKEND/health" >/dev/null && break
    sleep 0.5
  done
  curl -sf -m 2 "$BACKEND/health" >/dev/null || { echo "后端没起来，看 /tmp/uvicorn.log"; exit 1; }
  echo "   后端就绪：$BACKEND"
fi

# ② 模拟器：没有设备就开一台（首次约 1–2 分钟）
if "$ADB" devices | grep -q "emulator-.*device$"; then
  echo "② 模拟器已在运行"
else
  echo "② 启动模拟器 …"
  ./mobile/scripts/emulator.sh
fi

# ③ 打包 + 装进模拟器 + 启动
echo "③ 打包并安装"
./mobile/scripts/dev-android.sh

echo
echo "全部就绪。"
echo "  手机/模拟器访问后端：http://10.0.2.2:8000（真机换成电脑局域网 IP）"
echo "  网页版（电脑浏览器）：http://localhost:5173（需要另开：cd mobile && pnpm dev）"
