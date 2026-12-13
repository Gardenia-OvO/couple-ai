# 出安卓 debug 安装包（Windows / 本机便携工具链）
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\build-android.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build-android.ps1 -ApiBase http://192.168.31.49:8000
#
# 为什么需要这个脚本：
#   1. 这台机器的系统 JAVA_HOME 指向一个不存在的目录（D:\Java\bin），必须临时覆盖；
#   2. JDK / Gradle / Android SDK 都是项目内便携版（.tools/），不装进系统；
#   3. 系统代理（HTTP_PROXY=127.0.0.1:7897）会让 Gradle 的下载握手挂死，必须清掉；
#   4. Gradle 在本机偶发「Could not move temporary workspace ... to immutable location」
#      （原子重命名被拒），每跑一次会推进一点，重试 2~3 次即可稳定通过。

param(
    [string]$ApiBase = ""
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$tools = Join-Path $root ".tools"

if (-not $ApiBase) {
    # 不能直接取 ipconfig 里的第一个 IPv4：虚拟网卡（VPN、VMware、手机热点共享）经常排在前面，
    # 打进包里就是一条手机根本连不上的地址。取默认路由那条记录的接口地址才是「这个网段真正在用的那块网卡」。
    $routeLine = route print -4 | Select-String -Pattern "^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+\S+\s+(\d+\.\d+\.\d+\.\d+)" | Select-Object -First 1
    if ($routeLine) {
        $ip = $routeLine.Matches[0].Groups[1].Value
    } else {
        $line = ipconfig | Select-String -Pattern "IPv4.*: (\d+\.\d+\.\d+\.\d+)" | Select-Object -First 1
        $ip = if ($line) { $line.Matches[0].Groups[1].Value } else { "127.0.0.1" }
    }
    $ApiBase = "http://${ip}:8000"
}
Write-Host "后端地址（写进 App）：$ApiBase" -ForegroundColor Cyan
Write-Host "提示：手机必须和这台电脑在同一个 Wi-Fi；IP 变了在 App 登录页底部的「服务器」改，不用重装。" -ForegroundColor DarkGray

$env:JAVA_HOME = Join-Path $tools "jdk21"
$env:ANDROID_HOME = Join-Path $tools "android-sdk"
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
$env:ANDROID_USER_HOME = Join-Path $tools "android-home"
$env:GRADLE_USER_HOME = Join-Path $tools "gradle-home"
foreach ($v in "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy") {
    Set-Item -Path "Env:$v" -Value ""
}
$env:NO_PROXY = "*"

$env:VITE_API_BASE = $ApiBase
Push-Location (Join-Path $root "mobile")
try {
    Write-Host "1/3 打包网页产物…" -ForegroundColor Cyan
    node "node_modules\vite\bin\vite.js" build
    if ($LASTEXITCODE -ne 0) { throw "vite build 失败" }

    Write-Host "2/3 同步进 Android 工程…" -ForegroundColor Cyan
    node "node_modules\@capacitor\cli\bin\capacitor" sync android
    if ($LASTEXITCODE -ne 0) { throw "cap sync 失败" }
}
finally {
    Pop-Location
}

$gradle = Join-Path $tools "gradle-8.14.3\bin\gradle.bat"
$androidDir = Join-Path $root "mobile\android"
$log = Join-Path $root ".tmp\build-android.log"

Push-Location $androidDir
try {
    for ($i = 1; $i -le 4; $i++) {
        Write-Host "3/3 编译 APK（第 $i 次尝试）…" -ForegroundColor Cyan
        # 用 cmd 重定向：PowerShell 5.1 会把 native stderr 当成 ErrorRecord，
        # 加上 *> 重定向反而会让脚本自己抛错（Gradle 的 file watcher 总会往 stderr 写一行
        # "Couldn't open current thread"，那是无害的警告）。
        cmd /c "`"$gradle`" assembleDebug --no-daemon --console=plain > `"$log`" 2>&1"
        if ($LASTEXITCODE -eq 0) { break }
        if ($i -eq 4) {
            Get-Content $log -Tail 20
            throw "Gradle 构建失败，完整日志：$log"
        }
    }
}
finally {
    Pop-Location
}

$apk = Join-Path $androidDir "app\build\outputs\apk\debug\app-debug.apk"
if (-not (Test-Path $apk)) { throw "没有产出 APK：$apk" }

$version = [regex]::Match((Get-Content "$androidDir\app\build.gradle" -Raw), 'versionName\s+"([\d.]+)"').Groups[1].Value
if (!$version) { throw "Missing Android versionName" }
$out = Join-Path $root "CoupleAI-Android-v$version.apk"
Copy-Item $apk $out -Force
$size = (Get-Item $out).Length / 1MB
$sha = (Get-FileHash $out -Algorithm SHA256).Hash
Write-Host ("完成：{0}  {1:N2} MB" -f $out, $size) -ForegroundColor Green
Write-Host "SHA-256：$sha"
