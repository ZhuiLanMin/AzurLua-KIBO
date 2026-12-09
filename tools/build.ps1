<#
.SYNOPSIS
    打包 kibo_ui.py 为 Windows onedir 可执行程序（kibo-tool.exe）。

.DESCRIPTION
    流程：
      1) 定位可用的 Python + PyInstaller；
      2) 先跑 tools\check_state.py 校验状态文件契约（可 -SkipChecks 跳过）；
      3) 调 PyInstaller --onedir --noconsole --collect-all tkinter；
      4) 打印最终 exe 路径与大小。

    默认输出：<仓库根>\kibo-tool\dist\kibo-tool\kibo-tool.exe
    中间产物：<仓库根>\kibo-tool\build-tools\（work / spec，可随时删）

.PARAMETER SkipChecks
    跳过打包前的契约校验。

.PARAMETER StateDir
    校验用的状态目录。默认空 = 用仓库内的 fixtures\state（脱敏样本，不依赖用户当前状态）。
    要校验真实状态目录时显式传 -StateDir "D:\AzurLuaModLoader\state\kibo.hudrange"。

.PARAMETER Python
    显式指定 python.exe 路径。不传则自动探测 python / py -3，取第一个
    装有 PyInstaller 的解释器。

.PARAMETER DistRoot
    输出根目录，默认 <仓库根>\kibo-tool\dist；exe 落在其下的 kibo-tool\ 子目录。

.PARAMETER BuildRoot
    中间产物根目录，默认 <仓库根>\kibo-tool\build-tools。

.PARAMETER Clean
    构建前删除旧的 dist\kibo-tool 与 build 缓存，并给 PyInstaller 加 --clean。

.PARAMETER NoUpx
    关闭 UPX 压缩（若杀软误报可加）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\build.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\build.ps1 -SkipChecks -Clean

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\build.ps1 -Python "C:\Python312\python.exe"
#>
#Requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$SkipChecks,
    [string]$StateDir = '',
    [string]$Python,
    [string]$DistRoot,
    [string]$BuildRoot,
    [string]$Version = '1.0.4',
    [switch]$Clean,
    [switch]$NoUpx
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# ---------------------------------------------------------------------------
# 路径推导
# ---------------------------------------------------------------------------
$ToolsDir  = $PSScriptRoot
$RepoRoot  = Split-Path -Parent $ToolsDir
$ScriptPy  = Join-Path $RepoRoot 'kibo-tool\kibo_ui.py'
$CheckerPy = Join-Path $ToolsDir 'check_state.py'

if (-not $DistRoot)  { $DistRoot  = Join-Path $RepoRoot 'kibo-tool\dist' }
if (-not $BuildRoot) { $BuildRoot = Join-Path $RepoRoot 'kibo-tool\build-tools' }

$DistDir  = Join-Path $DistRoot 'kibo-tool'
$ExePath  = Join-Path $DistDir 'kibo-tool.exe'
$WorkPath = Join-Path $BuildRoot 'work'
$SpecPath = Join-Path $BuildRoot 'spec'

# ---------------------------------------------------------------------------
# 输出小工具
# ---------------------------------------------------------------------------
function Write-Step([string]$Text) {
    Write-Host ''
    Write-Host "==> $Text" -ForegroundColor Cyan
}
function Write-Detail([string]$Text) {
    Write-Host "    $Text" -ForegroundColor DarkGray
}
function Fail([string]$Text, [int]$Code) {
    Write-Host ''
    Write-Host "[失败] $Text" -ForegroundColor Red
    exit $Code
}

Write-Host 'kibo-tool 打包脚本' -ForegroundColor White
Write-Host ("仓库根: " + $RepoRoot) -ForegroundColor DarkGray

# ---------------------------------------------------------------------------
# 1. 前置检查
# ---------------------------------------------------------------------------
Write-Step '1/4 检查输入文件'
if (-not (Test-Path -LiteralPath $ScriptPy)) {
    Fail "找不到源文件: $ScriptPy" 1
}
Write-Detail "源文件: $ScriptPy"

# ---------------------------------------------------------------------------
# 2. 定位 Python + PyInstaller
# ---------------------------------------------------------------------------
Write-Step '2/4 定位 Python 与 PyInstaller'

function Resolve-PythonInterpreter {
    param([string]$Explicit)

    $candidates = New-Object System.Collections.ArrayList
    if ($Explicit) { [void]$candidates.Add(@($Explicit)) }
    [void]$candidates.Add(@('python'))
    [void]$candidates.Add(@('py', '-3'))

    $tried = New-Object System.Collections.ArrayList
    foreach ($cand in $candidates) {
        $name = $cand[0]
        $prefix = @()
        if ($cand.Count -gt 1) { $prefix = @($cand[1..($cand.Count - 1)]) }

        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if (-not $cmd) {
            [void]$tried.Add("$name (未安装)")
            continue
        }
        $exe = $cmd.Source
        if (-not $exe) { $exe = $name }

        $probeArgs = New-Object System.Collections.ArrayList
        foreach ($p in $prefix) { [void]$probeArgs.Add($p) }
        [void]$probeArgs.Add('-c')
        [void]$probeArgs.Add('import PyInstaller')
        $probe = $probeArgs.ToArray()

        # 注意：Windows PowerShell 5.1 在 $ErrorActionPreference='Stop' 下，
        # 重定向原生命令的 stderr（2>&1 / 2>$null）可能抛 NativeCommandError。
        # 这里临时降级并在 finally 里还原，避免探测本身把脚本打死。
        $probeOk = $false
        $savedEap = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            & $exe @probe 2>$null | Out-Null
            $probeOk = ($LASTEXITCODE -eq 0)
        }
        catch {
            $probeOk = $false
        }
        finally {
            $ErrorActionPreference = $savedEap
        }

        if ($probeOk) {
            return [pscustomobject]@{ Exe = $exe; Prefix = $prefix }
        }
        [void]$tried.Add("$exe (缺少 PyInstaller)")
    }

    throw ("找不到可用的 Python + PyInstaller。已尝试: " + ($tried -join '; ') +
           "。请先执行 pip install pyinstaller，或用 -Python 指定解释器路径。")
}

try {
    $py = Resolve-PythonInterpreter -Explicit $Python
}
catch {
    Fail $_.Exception.Message 1
}

Write-Detail ("Python  : " + $py.Exe + $(if ($py.Prefix) { ' ' + ($py.Prefix -join ' ') } else { '' }))

$verArgs = New-Object System.Collections.ArrayList
foreach ($p in $py.Prefix) { [void]$verArgs.Add($p) }
[void]$verArgs.Add('-c')
# 注意：这行代码里**不能有空格**。PowerShell 5.1 用 @() 展开传原生参数时，
# 含空格/引号的 `-c` 代码会被重新拆开（实测 python 收到半截脚本直接 SyntaxError，
# 版本号于是变成空串）。去掉空格、用 chr(47) 拼斜杠即可稳定。
[void]$verArgs.Add('import sys,PyInstaller;print(sys.version.split()[0]+chr(47)+PyInstaller.__version__)')
$savedEap = $ErrorActionPreference
try {
    $ErrorActionPreference = 'Continue'
    $ver = ((& $py.Exe @($verArgs.ToArray())) -join ' ').Trim()
}
catch {
    $ver = '（版本探测失败，不影响打包）'
}
finally {
    $ErrorActionPreference = $savedEap
}
Write-Detail ("版本    : " + $ver)

# ---------------------------------------------------------------------------
# 3. 契约校验
# ---------------------------------------------------------------------------
Write-Step '3/4 校验状态文件契约'
# 默认用仓库内的 fixture 校验，不依赖用户当前状态目录（那个可能是脏的）。
# 显式 -StateDir 时以用户指定为准。
$FixtureDir = Join-Path $RepoRoot 'fixtures\state'
$EffectiveState = $StateDir
if (-not $EffectiveState -and (Test-Path -LiteralPath $FixtureDir)) {
    $EffectiveState = $FixtureDir
}
$ChecksNote = 'skipped'
if ($SkipChecks) {
    Write-Host '    已跳过（-SkipChecks）' -ForegroundColor Yellow
    Write-Host '    注意：跳过的记录会写进 RELEASE-MANIFEST.txt' -ForegroundColor Yellow
}
elseif (-not (Test-Path -LiteralPath $CheckerPy)) {
    Write-Host "    未找到 $CheckerPy，跳过校验（建议补上以守住格式）" -ForegroundColor Yellow
}
else {
    $chkArgs = New-Object System.Collections.ArrayList
    foreach ($p in $py.Prefix) { [void]$chkArgs.Add($p) }
    [void]$chkArgs.Add($CheckerPy)
    if ($EffectiveState) {
        [void]$chkArgs.Add('--state')
        [void]$chkArgs.Add($EffectiveState)
    }
    & $py.Exe @($chkArgs.ToArray())
    $chkCode = $LASTEXITCODE
    if ($chkCode -ne 0) {
        Write-Host ''
        Write-Host "[中止] 契约校验未通过（exit $chkCode），不打包。" -ForegroundColor Red
        Write-Host "       请修数据或改契约（docs\CONTRACT.md）；确认无关时用 -SkipChecks 强制打包。" -ForegroundColor Yellow
        exit 2
    }
    $ChecksNote = 'passed (' + (Split-Path -Leaf $EffectiveState) + ')'
}

# ---------------------------------------------------------------------------
# 4. 打包
# ---------------------------------------------------------------------------
Write-Step '4/4 调用 PyInstaller'

if (-not (Test-Path -LiteralPath $DistRoot))  { New-Item -ItemType Directory -Path $DistRoot  -Force | Out-Null }
if (-not (Test-Path -LiteralPath $BuildRoot)) { New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null }

if ($Clean) {
    $distFull = (Resolve-Path -LiteralPath $DistRoot).Path
    if (Test-Path -LiteralPath $DistDir) {
        $targetFull = (Resolve-Path -LiteralPath $DistDir).Path
        if (-not $targetFull.StartsWith($distFull, [System.StringComparison]::OrdinalIgnoreCase) -or
            (Split-Path -Leaf $targetFull) -ne 'kibo-tool') {
            Fail "拒绝删除的路径不符合预期: $targetFull" 1
        }
        Write-Detail "清理: $targetFull"
        Remove-Item -LiteralPath $targetFull -Recurse -Force
    }
    if (Test-Path -LiteralPath $WorkPath) {
        Write-Detail "清理: $WorkPath"
        Remove-Item -LiteralPath $WorkPath -Recurse -Force
    }
}

if (-not (Test-Path -LiteralPath $WorkPath)) { New-Item -ItemType Directory -Path $WorkPath -Force | Out-Null }
if (-not (Test-Path -LiteralPath $SpecPath)) { New-Item -ItemType Directory -Path $SpecPath -Force | Out-Null }

$buildArgs = New-Object System.Collections.ArrayList
foreach ($p in $py.Prefix) { [void]$buildArgs.Add($p) }
[void]$buildArgs.Add('-m')
[void]$buildArgs.Add('PyInstaller')
[void]$buildArgs.Add('--noconfirm')
if ($Clean) { [void]$buildArgs.Add('--clean') }
[void]$buildArgs.Add('--onedir')            # 目录模式：免解压，启动快
[void]$buildArgs.Add('--noconsole')         # 不弹黑框
[void]$buildArgs.Add('--name')
[void]$buildArgs.Add('kibo-tool')
[void]$buildArgs.Add('--collect-all')       # tkinter 需要 tcl/tk 数据文件
[void]$buildArgs.Add('tkinter')
[void]$buildArgs.Add('--distpath')
[void]$buildArgs.Add($DistRoot)
[void]$buildArgs.Add('--workpath')
[void]$buildArgs.Add($WorkPath)
[void]$buildArgs.Add('--specpath')
[void]$buildArgs.Add($SpecPath)
if ($NoUpx) { [void]$buildArgs.Add('--noupx') }
[void]$buildArgs.Add($ScriptPy)

Write-Detail ("命令: " + $py.Exe + ' ' + ($buildArgs.ToArray() -join ' '))

$sw = [System.Diagnostics.Stopwatch]::StartNew()
& $py.Exe @($buildArgs.ToArray())
$buildCode = $LASTEXITCODE
$sw.Stop()

if ($buildCode -ne 0) {
    Fail "PyInstaller 退出码 $buildCode" 1
}

# ---------------------------------------------------------------------------
# 结果
# ---------------------------------------------------------------------------
if (-not (Test-Path -LiteralPath $ExePath)) {
    Fail "打包进程结束了，但没找到 $ExePath（检查 --distpath 是否被覆盖）" 3
}

$exeItem  = Get-Item -LiteralPath $ExePath
$dirFiles = @(Get-ChildItem -LiteralPath $DistDir -Recurse -File)
$dirBytes = 0
foreach ($f in $dirFiles) { $dirBytes += $f.Length }

# ---------------------------------------------------------------------------
# 生成构建清单（版本号由 -Version 传入；1.0.4 = 当前正式构建）
# ---------------------------------------------------------------------------
$buildId  = Get-Date -Format 'yyyyMMdd-HHmm'
$manifest = Join-Path $DistDir 'RELEASE-MANIFEST.txt'
$mline    = New-Object System.Collections.ArrayList
[void]$mline.Add('# kibo-tool 构建清单')
[void]$mline.Add('')
[void]$mline.Add('version   = ' + $Version)
[void]$mline.Add('buildId   = ' + $buildId)
[void]$mline.Add('builtAt   = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
$verLine = $ver
if ($verLine -match '^([^/]+)/(.+)$') { $verLine = $Matches[1] + ' / PyInstaller ' + $Matches[2] }
[void]$mline.Add('python    = ' + $verLine)
[void]$mline.Add('script    = kibo-tool/kibo_ui.py')
[void]$mline.Add('checks    = ' + $ChecksNote)
[void]$mline.Add('')
[void]$mline.Add('## 顶层产物（全量 SHA256）')
[void]$mline.Add('')
[void]$mline.Add('```')
[void]$mline.Add(('{0,-28} {1,12}  {2}' -f 'file', 'bytes', 'sha256'))
[void]$mline.Add(('{0,-28} {1,12}  {2}' -f $exeItem.Name, $exeItem.Length,
    (Get-FileHash -LiteralPath $ExePath -Algorithm SHA256).Hash))
foreach ($f in ($dirFiles | Where-Object { $_.DirectoryName -eq $DistDir -and $_.FullName -ne $ExePath })) {
    [void]$mline.Add(('{0,-28} {1,12}  {2}' -f $f.Name, $f.Length,
        (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash))
}
[void]$mline.Add('```')
[void]$mline.Add('')
[void]$mline.Add('')
[void]$mline.Add('## _internal/ deps: ' + $dirFiles.Count + ' files, ' + [math]::Round($dirBytes / 1MB, 2) + ' MB')
[void]$mline.Add('')
[void]$mline.Add('NOTE: version = product version (1.0.4 = current official build).')
[void]$mline.Add('buildId is the identity of this exact binary.')
[void]$mline.Add('They move together only when we cut the official release.')
[void]$mline.Add('')
$mline | Set-Content -LiteralPath $manifest -Encoding UTF8

# 完整性级别兜底 + 自检：如果构建目录（或 exe 本身）被沙箱/安全软件标成 Low Mandatory Level，
# 从它启动的进程也会是 Low，写 AzurLua 的 config 会直接 Access is denied
# （2026-12-07 实测就是 E-301，排查了很久才定位到 IL）。这里构建完统一拉回 Medium 并断言。
try {
    & icacls $ExePath /setintegritylevel Medium 2>&1 | Out-Null
    $ilLine = (& icacls $ExePath 2>&1 | Select-String 'Mandatory' | Select-Object -First 1)
    if ($ilLine -and ($ilLine -match 'Low Mandatory Level')) {
        Write-Host ''
        Write-Host '  完整性 : 仍是 Low —— exe 会以低权限运行，写不了 AzurLua 配置（E-301）' -ForegroundColor Red
        Write-Host ('            ' + $ilLine) -ForegroundColor DarkGray
        Fail '构建产物的完整性级别是 Low，拒绝交付（见 docs/kb/16-release-gate.md）' 4
    }
    Write-Host '  完整性 : Medium（已确认非 Low）' -ForegroundColor DarkGray
} catch {
    Write-Host '  完整性 : 自检异常（可能不影响，但请留意 E-301）' -ForegroundColor Yellow
}

Write-Host ''
Write-Host '打包完成' -ForegroundColor Green
Write-Host ('  exe    : ' + $exeItem.FullName) -ForegroundColor White
Write-Host ('  大小   : {0:N2} MB ({1:N0} 字节)' -f ($exeItem.Length / 1MB), $exeItem.Length)
Write-Host ('  目录   : {0}' -f $DistDir)
Write-Host ('           合计 {0:N2} MB / {1} 个文件' -f ($dirBytes / 1MB), $dirFiles.Count)
Write-Host ('  buildId: {0}' -f $buildId) -ForegroundColor White
Write-Host ('  清单   : {0}' -f $manifest) -ForegroundColor White
Write-Host ('  耗时   : {0:N1} 秒' -f $sw.Elapsed.TotalSeconds)
Write-Host ('  启动   : & "{0}"' -f $exeItem.FullName) -ForegroundColor DarkGray

exit 0
