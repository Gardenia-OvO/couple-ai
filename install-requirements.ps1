# 装后端依赖（只在真的缺东西时才联网下载）。
#
#   powershell -ExecutionPolicy Bypass -File D:\couple-ai\install-requirements.ps1
#
# 为什么不是直接 `pip install -r requirements.txt`：
#
#   1. 先说清楚「已装的够不够」。这台机器 .venv 里 234 个包早就齐了，
#      再跑一遍 pip 只会把几十个包重新问一遍索引——网络慢的时候看起来
#      就像「又卡住了」，其实什么都没缺。所以先跑 scripts/check_requirements.py
#      （纯本地比对版本，不联网），全对齐就直接返回。
#   2. 真要下载时才换源。清华源超时不是源坏了，是这条线路对
#      files.pythonhosted.org 的 CDN 断流；多等一会儿、换阿里源，
#      比反复重试同一个源有效。
#   3. 超时和重试显式写死。pip 默认 15 秒超时 + 5 次重试，
#      在家庭宽带 + 代理的环境下，15 秒是不够一个 90MB wheel 的。

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$requirements = Join-Path $PSScriptRoot "requirements.txt"
$check = Join-Path $PSScriptRoot "scripts\check_requirements.py"

if (-not (Test-Path $python)) {
    Write-Host "没有 .venv，先建一个（Python 3.13）…" -ForegroundColor Yellow
    $base = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $base) {
        throw "系统里找不到 python：先装 Python 3.13，或手动建好 .venv 再跑这个脚本。"
    }
    & $base -m venv (Join-Path $PSScriptRoot ".venv")
}

# ── ① 先看缺不缺（本地比对，不联网）──────────────────────────
Write-Host "核对已装的包 …" -ForegroundColor Cyan
& $python $check
if ($LASTEXITCODE -eq 0) {
    Write-Host "不需要下载任何东西。" -ForegroundColor Green
    & $python -m pip check
    exit 0
}

# ── ② 真要下载：换源 + 放宽超时 ───────────────────────────────
$mirrors = @(
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple/"
)

# pip 解包用的是系统临时目录。这台机器上 TEMP 落在一个写不进去的位置，
# 表现是「包已经下完了，却在解包时 WinError 5」——看着像网络问题，其实不是。
# 换成项目内的 .tmp（run_backend.py 对运行时也做了同样的事）。
# 用 TMPDIR 而不是 TEMP：Windows 上 tempfile 先看 TMPDIR，这个变量没有被
# 系统策略占住。
$pipTemp = Join-Path $PSScriptRoot ".tmp\pip"
New-Item -ItemType Directory -Force -Path $pipTemp | Out-Null
$env:TMPDIR = $pipTemp

$watch = [Diagnostics.Stopwatch]::StartNew()
$ok = $false

foreach ($mirror in $mirrors) {
    Write-Host "从 $mirror 安装（超时 120 秒 / 重试 10 次）…" -ForegroundColor Cyan
    & $python -m pip install -r $requirements `
        --index-url $mirror `
        --timeout 120 `
        --retries 10 `
        --prefer-binary `
        --disable-pip-version-check
    if ($LASTEXITCODE -eq 0) { $ok = $true; break }
    Write-Host "这个源失败了，换下一个。" -ForegroundColor Yellow
}

$watch.Stop()

if (-not $ok) {
    Write-Host "两个源都没装成功（用时 $([int]$watch.Elapsed.TotalSeconds) 秒）。" -ForegroundColor Red
    Write-Host "先试试关掉代理再跑一次；还不行就把上面的报错原样发出来。" -ForegroundColor Red
    exit 1
}

Write-Host ("装完，用时 {0} 秒。自检：" -f [int]$watch.Elapsed.TotalSeconds) -ForegroundColor Green
& $python $check
& $python -m pip check
