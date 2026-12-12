#!/usr/bin/env bash
# 一条命令跑完两套测试。CI 跑的就是这一份（见 .github/workflows/ci.yml），
# 本机和 CI 用同一个入口，才不会出现「本地绿、CI 红」。
#
#   ./scripts/check.sh
#
# 想连真 MySQL 跑那 6 条冒烟，先给地址：
#
#   MYSQL_TEST_URL='mysql+pymysql://root@127.0.0.1:3306/couple_ai_test?charset=utf8mb4' \
#     ./scripts/check.sh
#
# 没给就跳过（那 6 条默认 skip，不会失败）。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# 解释器优先级：显式 PYTHON > 项目 .venv > PATH 上的 python3。
# CI 里没有 .venv（依赖直接装进 setup-python 那个环境），所以第三条不能少。
if [ -n "${PYTHON:-}" ]; then
  :
elif [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON="$ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "找不到 Python：本机建 .venv，或设 PYTHON=/path/to/python。" >&2
  echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

if ! command -v node >/dev/null 2>&1; then
  echo "找不到 node：前端那 88 条测试跑不了。" >&2
  exit 1
fi

echo "── 后端 ──"
if [ -n "${MYSQL_TEST_URL:-}" ]; then
  echo "（带 MYSQL_TEST_URL，MySQL 冒烟一起跑）"
fi
# 不要再加 -q：pytest.ini 的 addopts 已经有一个 -q，再传一个变成 -qq，
# 最后那行「N passed」会被吞掉，日志里只剩一串点。
"$PYTHON" -m pytest

echo
echo "── 前端 ──"
cd "$ROOT/mobile"
node --test test/*.test.mjs
