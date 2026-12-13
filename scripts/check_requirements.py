"""本地核对 requirements.txt 和当前解释器里装的版本，**不联网**。

为什么不用 `pip install --dry-run` 判断「已经装好了吗」：它看着像只检查，
实际会去问索引（走代理的慢网络上能卡三分钟），然后你看到的效果就是
「又在下载、又卡住了」——但其实一个包都不缺。这里只读 importlib.metadata
的本地元数据，几百毫秒出结果。

用法：

    .venv\\Scripts\\python.exe scripts\\check_requirements.py

退出码 0 = 全部对齐；1 = 有缺的或有版本不一致（缺的会列出来）。

注意：只认 `名字==版本` 这种钉死的写法（requirements.txt 就是这种）。
出现 >=、~= 之类的行会被跳过并提示，因为「满足区间」和「版本一致」
不是一回事，含糊地判成「装好了」比不判更危险。
"""

from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = ROOT / "requirements.txt"

# PEP 503：比较名字前先归一化，`PyMySQL` 和 `pymysql` 是同一个包。
def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


_PINNED = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*(?P<version>[^\s;]+)")


def parse(lines: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """拆出 (pinned, skipped)。先剥注释，再匹配 `name==version`。"""
    pinned: list[tuple[str, str]] = []
    skipped: list[str] = []

    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = _PINNED.match(line)
        if match:
            pinned.append((match.group("name"), match.group("version")))
        else:
            skipped.append(line)

    return pinned, skipped


def installed_versions() -> dict[str, str]:
    """本地已装包的 {归一化名字: 版本}。"""
    return {normalize(dist.metadata["Name"]): dist.version for dist in metadata.distributions()}


def main() -> int:
    if not REQUIREMENTS.exists():
        print(f"找不到 {REQUIREMENTS}")
        return 1

    pinned, skipped = parse(REQUIREMENTS.read_text(encoding="utf-8").splitlines())
    have = installed_versions()

    missing: list[str] = []
    mismatched: list[str] = []

    for name, want in pinned:
        got = have.get(normalize(name))
        if got is None:
            missing.append(f"{name}=={want}")
        elif got != want:
            mismatched.append(f"{name}: 要 {want}，装的是 {got}")

    for line in skipped:
        print(f"跳过（不是 == 钉死的，没法本地判定）：{line}")

    if not missing and not mismatched:
        print(f"全部对齐：{len(pinned)} 个直接依赖都已按 requirements.txt 装好。")
        return 0

    if missing:
        print(f"缺少 {len(missing)} 个：")
        for one in missing:
            print(f"  · {one}")
    if mismatched:
        print(f"版本不一致 {len(mismatched)} 个：")
        for one in mismatched:
            print(f"  · {one}")

    print("\n跑 install-requirements.ps1 装/升到 requirements.txt 的版本。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
