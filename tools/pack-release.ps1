#requires -Version 5.1
<#
.SYNOPSIS
    组装发行包 kibo-<version>.zip（GUI + Server + Mod + 地图 + 说明）。

.DESCRIPTION
    / 发行包必须从当前构建产物现取，并且自带可追溯清单：

      - GUI  exe 来自 kibo-tool\dist\kibo-tool\（build.ps1 产物）
      - Server exe 来自 dist\server\（build-server.ps1 产物）
      - mod 三件套来自 kibo.hudrange-0.5.29\
      - 地图来自 docs\map.html + docs\mapdata\
      - 清单合并 GUI / Server 两份 RELEASE-MANIFEST，并写入每个顶层文件的 SHA256

    任一带版本号的 manifest 与 -Version 不一致就中止，避免把 1.0.1 的 exe 塞进 1.0.2 的包。

.PARAMETER Version
    产品版本号，默认 1.0.4。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\pack-release.ps1
#>
[CmdletBinding()]
param(
    [string]$Version = '1.0.4',
    [switch]$SkipVersionCheck,
    # 仅用于本地排查：允许把 checks!=passed 的构建打进包。
    # 正式发行绝不应带这个开关（第三方评估 P1-1 的整改点）。
    [switch]$AllowSkippedChecks
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PkgName  = "kibo-$Version"
$Stage    = Join-Path $RepoRoot ("dist\_stage\$PkgName")
$ZipPath  = Join-Path $RepoRoot ("dist\$PkgName.zip")

function Fail([string]$msg, [int]$code = 1) {
    Write-Host ''
    Write-Host ('[中止] ' + $msg) -ForegroundColor Red
    exit $code
}

function Read-ManifestField([string]$path, [string]$key) {
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    foreach ($line in (Get-Content -LiteralPath $path -Encoding UTF8)) {
        if ($line -match ('^' + [regex]::Escape($key) + '\s*=\s*(\S+)')) { return $Matches[1].Trim() }
    }
    return ''
}

function Read-ManifestVersion([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    foreach ($line in (Get-Content -LiteralPath $path -Encoding UTF8)) {
        if ($line -match '^version\s*=\s*(\S+)') { return $Matches[1].Trim() }
    }
    return ''
}

# ---------------------------------------------------------------------------
# 1. 校验输入
# ---------------------------------------------------------------------------
Write-Host ''
Write-Host '[1/4] 校验构建产物' -ForegroundColor Cyan

$GuiDir    = Join-Path $RepoRoot 'kibo-tool\dist\kibo-tool'
$GuiExe    = Join-Path $GuiDir 'kibo-tool.exe'
$GuiManif  = Join-Path $GuiDir 'RELEASE-MANIFEST.txt'
$SrvExe    = Join-Path $RepoRoot 'dist\server\kibo-server.exe'
$SrvManif  = Join-Path $RepoRoot 'dist\server\RELEASE-MANIFEST-server.txt'
$ModDir    = Join-Path $RepoRoot 'kibo.hudrange-0.5.29'
$DocsDir   = Join-Path $RepoRoot 'docs'
$Manual    = Join-Path $RepoRoot '使用说明.md'
$Notice    = Join-Path $RepoRoot 'NOTICE.md'
$StartMap  = Join-Path $RepoRoot 'tools\start-map.cmd'
$CfgSample = Join-Path $RepoRoot 'tools\server-config.example.json'

foreach ($p in @($GuiExe, $SrvExe, $Manual, $Notice, $StartMap)) {
    if (-not (Test-Path -LiteralPath $p)) { Fail ('缺少构建产物: ' + $p) }
}
foreach ($p in @((Join-Path $ModDir 'main.lua'), (Join-Path $ModDir 'mod.ini'), (Join-Path $ModDir 'config.ui.json'))) {
    if (-not (Test-Path -LiteralPath $p)) { Fail ('缺少 mod 文件: ' + $p) }
}

if (-not $SkipVersionCheck) {
    $guiVer = Read-ManifestVersion $GuiManif
    $srvVer = Read-ManifestVersion $SrvManif
    if ($guiVer -and $guiVer -ne $Version) {
        Fail ("GUI manifest 版本是 $guiVer，与 -Version $Version 不一致（先重打 GUI）")
    }
    if ($srvVer -and $srvVer -ne $Version) {
        Fail ("Server manifest 版本是 $srvVer，与 -Version $Version 不一致（先重打 Server）")
    }
    Write-Host ('  GUI manifest 版本    : ' + $(if ($guiVer) { $guiVer } else { '（缺失）' })) -ForegroundColor DarkGray
    Write-Host ('  Server manifest 版本 : ' + $(if ($srvVer) { $srvVer } else { '（缺失）' })) -ForegroundColor DarkGray
}

# 构建门禁：哈希只能证明文件与清单一致，证明不了「构建时跑过契约检查」。
# GUI 用 build.ps1 -SkipChecks、Server 用 build-server.ps1 -SkipSmoke 时 manifest 会记 skipped，
# 这类产物不得进入正式发行包（第三方评估 P1-1）。
$guiChecks = Read-ManifestField $GuiManif 'checks'
$srvChecks = Read-ManifestField $SrvManif 'checks'
Write-Host ('  GUI checks           : ' + $(if ($guiChecks) { $guiChecks } else { '（缺失）' })) -ForegroundColor DarkGray
Write-Host ('  Server checks        : ' + $(if ($srvChecks) { $srvChecks } else { '（缺失）' })) -ForegroundColor DarkGray
if (-not $AllowSkippedChecks) {
    # manifest 里可能写成 "passed" 或 "passed (state)"，都算通过
    if ($guiChecks -notlike 'passed*') {
        Fail (('GUI 构建清单 checks={0}，正式发行包要求 passed。请去掉 build.ps1 的 -SkipChecks 重新构建后再打包。' -f $(if ($guiChecks) { $guiChecks } else { '缺失' })))
    }
    if ($srvChecks -notlike 'passed*') {
        Fail (('Server 构建清单 checks={0}，正式发行包要求 passed。请去掉 build-server.ps1 的 -SkipSmoke 重新构建后再打包。' -f $(if ($srvChecks) { $srvChecks } else { '缺失' })))
    }
} else {
    Write-Host '  [警告] 已指定 -AllowSkippedChecks：跳过 checks 门禁（仅限本地排查）' -ForegroundColor Yellow
}

# ---------------------------------------------------------------------------
# 2. 铺目录
# ---------------------------------------------------------------------------
Write-Host '[2/4] 铺发行目录' -ForegroundColor Cyan
if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
foreach ($d in @($Stage, (Join-Path $Stage 'gui'), (Join-Path $Stage 'mod'), (Join-Path $Stage 'docs'))) {
    New-Item -ItemType Directory -Path $d -Force | Out-Null
}

# GUI：exe + 清单 + _internal
Copy-Item -LiteralPath $GuiExe -Destination (Join-Path $Stage 'gui\kibo-tool.exe') -Force
if (Test-Path -LiteralPath $GuiManif) {
    Copy-Item -LiteralPath $GuiManif -Destination (Join-Path $Stage 'gui\RELEASE-MANIFEST.txt') -Force
}
$GuiInternal = Join-Path $GuiDir '_internal'
if (-not (Test-Path -LiteralPath $GuiInternal)) { Fail '_internal 不存在，GUI 不是 onedir 产物' }
Copy-Item -LiteralPath $GuiInternal -Destination (Join-Path $Stage 'gui\_internal') -Recurse -Force

# Server
Copy-Item -LiteralPath $SrvExe -Destination (Join-Path $Stage 'kibo-server.exe') -Force
if (Test-Path -LiteralPath $SrvManif) {
    Copy-Item -LiteralPath $SrvManif -Destination (Join-Path $Stage 'RELEASE-MANIFEST-server.txt') -Force
}

# 注意：发行包**不放** docs\board.json —— 那是内部项目看板的数据文件，
# 属于内部管理内容，不允许随外发包流出。对外地图服务（map_server.py）根本不 import
# 内部看板处理器，/api/board 等路由因而不存在（GET 返回 404），与 board.json 在不在无关。

# 配置样例 -> 实配置（去掉 _comment 之类的说明字段，发行包里只留真实配置）
$cfgSample = Get-Content -LiteralPath $CfgSample -Raw -Encoding UTF8 | ConvertFrom-Json
$cleanCfg = [ordered]@{ state_dir = [string]$cfgSample.state_dir }
$cleanCfg | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Stage 'server-config.json') -Encoding UTF8

# mod
Copy-Item -LiteralPath (Join-Path $ModDir 'main.lua')       -Destination (Join-Path $Stage 'mod\main.lua') -Force
Copy-Item -LiteralPath (Join-Path $ModDir 'mod.ini')        -Destination (Join-Path $Stage 'mod\mod.ini') -Force
Copy-Item -LiteralPath (Join-Path $ModDir 'config.ui.json') -Destination (Join-Path $Stage 'mod\config.ui.json') -Force

# 地图
Copy-Item -LiteralPath (Join-Path $DocsDir 'map.html') -Destination (Join-Path $Stage 'docs\map.html') -Force
$MapData = Join-Path $DocsDir 'mapdata'
if (-not (Test-Path -LiteralPath $MapData)) { Fail 'docs\mapdata 不存在' }
Copy-Item -LiteralPath $MapData -Destination (Join-Path $Stage 'docs\mapdata') -Recurse -Force

# 启动脚本与说明
Copy-Item -LiteralPath $StartMap -Destination (Join-Path $Stage '启动地图.cmd') -Force
Copy-Item -LiteralPath $Manual   -Destination (Join-Path $Stage '使用说明.md') -Force
Copy-Item -LiteralPath $Notice   -Destination (Join-Path $Stage 'NOTICE.md') -Force

# ---------------------------------------------------------------------------
# 3. 汇总清单
# ---------------------------------------------------------------------------
Write-Host '[3/4] 生成顶层构建清单' -ForegroundColor Cyan
$mline = New-Object System.Collections.ArrayList
[void]$mline.Add('# kibo 发行包清单')
[void]$mline.Add('')
[void]$mline.Add('version   = ' + $Version)
[void]$mline.Add('builtAt   = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
[void]$mline.Add('gui       = gui\kibo-tool.exe')
[void]$mline.Add('server    = kibo-server.exe')
[void]$mline.Add('')
[void]$mline.Add('## 顶层文件（全量 SHA256）')
[void]$mline.Add('')
[void]$mline.Add(('{0,-24} {1,12}  {2}' -f 'file', 'bytes', 'sha256'))
foreach ($f in (Get-ChildItem -LiteralPath $Stage -File | Sort-Object Name)) {
    [void]$mline.Add(('{0,-24} {1,12}  {2}' -f $f.Name, $f.Length,
        (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash))
}
[void]$mline.Add('')
[void]$mline.Add('NOTE: GUI / Server 各自的完整清单见 gui\RELEASE-MANIFEST.txt 与 RELEASE-MANIFEST-server.txt。')
$mline | Set-Content -LiteralPath (Join-Path $Stage 'RELEASE-MANIFEST.txt') -Encoding UTF8

# ---------------------------------------------------------------------------
# 4. 压缩 + 自检
# ---------------------------------------------------------------------------
Write-Host '[4/4] 压缩' -ForegroundColor Cyan
# 断言：内部管理内容不得进发行包
foreach ($forbidden in @('docs\board.json', 'docs\bugs.json', 'docs\kb', 'tools')) {
    if (Test-Path -LiteralPath (Join-Path $Stage $forbidden)) {
        Fail ('内部内容不允许进发行包: ' + $forbidden)
    }
}
if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
Compress-Archive -Path $Stage -DestinationPath $ZipPath -CompressionLevel Optimal
if (-not (Test-Path -LiteralPath $ZipPath)) { Fail '没有生成 zip' }

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
try {
    $bad = @($zip.Entries | Where-Object { $_.Name -and $_.Length -eq 0 -and -not $_.FullName.EndsWith('/') })
} finally { $zip.Dispose() }

$zipSha  = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash
$zipSize = (Get-Item -LiteralPath $ZipPath).Length

Write-Host ''
Write-Host ('  包名   : ' + $PkgName + '.zip') -ForegroundColor White
Write-Host ('  路径   : ' + $ZipPath) -ForegroundColor White
Write-Host ('  字节数 : ' + $zipSize) -ForegroundColor White
Write-Host ('  sha256 : ' + $zipSha) -ForegroundColor White
Write-Host ''
Write-Host '完成' -ForegroundColor Green
