#requires -Version 5.1
<#
.SYNOPSIS
    从工作区当前文件打源码审查包，逐文件自校验。

.DESCRIPTION
    1.0.2 的源码包里 docs\CONTRACT.md 与 tools\check_state.py 是旧版
    （契约 1.0 / mod 0.5.19），其余 17 个文件却和工作区一致——说明打包时复用了
    旧的 staging 目录，而不是从工作区现取。第三方因此按 1.0 契约审查，
    得出「契约与校验器没跟上」的结论（部分成立、部分是我们的打包 bug）。

    这个脚本只做一件事：按白名单从工作区现取，复制后逐文件比对 SHA256，
    有任何不一致就失败。SHA256SUMS.txt 由脚本生成，并再自校验一遍。

.PARAMETER Version
    产品版本号，默认 1.0.4（正式封包）。

.PARAMETER OutDir
    产物目录，默认 dist。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\pack-source.ps1
#>
[CmdletBinding()]
param(
    [string]$Version = '1.0.4',
    [string]$OutDir = 'dist'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Stamp    = Get-Date -Format 'yyyyMMdd-HHmm'
$PkgName  = "kibo-src-$Version"
$Stage    = Join-Path $RepoRoot ("dist\_stage\$PkgName")
$OutPath  = Join-Path $RepoRoot $OutDir
$ZipPath  = Join-Path $OutPath "$PkgName.zip"

function Fail([string]$msg, [int]$code = 1) {
    Write-Host ''
    Write-Host ('[中止] ' + $msg) -ForegroundColor Red
    exit $code
}

# ---------------------------------------------------------------------------
# 白名单：工作区相对路径 -> 包内相对路径（不给映射就同名）
# ---------------------------------------------------------------------------
$Files = @(
    @('SOURCE-README.md',            'README.md'),
    @('NOTICE.md',                   'NOTICE.md'),
    @('使用说明.md',                  '使用说明.md'),
    @('docs\CONTRACT.md',            'docs\CONTRACT.md'),
    @('docs\map.html',               'docs\map.html'),
    @('docs\mapdata\maps.json',      'docs\mapdata\maps.json'),
    @('kibo-tool\kibo_tool.py',      'kibo-tool\kibo_tool.py'),
    @('kibo-tool\kibo_ui.py',        'kibo-tool\kibo_ui.py'),
    @('kibo.hudrange-0.5.29\config.ui.json', 'kibo.hudrange-0.5.29\config.ui.json'),
    @('kibo.hudrange-0.5.29\main.lua',       'kibo.hudrange-0.5.29\main.lua'),
    @('kibo.hudrange-0.5.29\mod.ini',        'kibo.hudrange-0.5.29\mod.ini'),
    @('tools\map_server.py',         'tools\map_server.py'),
    @('tools\webcore.py',            'tools\webcore.py'),
    @('tools\build.ps1',             'tools\build.ps1'),
    @('tools\build-server.ps1',      'tools\build-server.ps1'),
    @('tools\check_state.py',        'tools\check_state.py'),
    @('tools\mapdata.py',            'tools\mapdata.py'),
    @('tools\pack-release.ps1',      'tools\pack-release.ps1'),
    @('tools\pack-source.ps1',       'tools\pack-source.ps1'),
    @('tools\selftest.py',           'tools\selftest.py'),
    @('tools\lua-harness\param_restore_spec.lua', 'tools\lua-harness\param_restore_spec.lua'),
    @('tools\lua-harness\run_param_restore.py',   'tools\lua-harness\run_param_restore.py'),
    @('tools\lua-harness\snapshot_spec.lua',      'tools\lua-harness\snapshot_spec.lua'),
    @('tools\lua-harness\run_snapshot.py',        'tools\lua-harness\run_snapshot.py'),
    @('tools\server-config.example.json', 'tools\server-config.example.json'),
    @('tools\start-map.cmd',         'tools\start-map.cmd')
)

# 明确排除的内部内容（白名单机制本来就取不到，这里再断言一次，防止以后误加回白名单）：
#   docs\board.json        项目看板数据
#   docs\bugs.json         缺陷库（含内部任务号与审查往来）
#   docs\kb\*              知识库
#   tools\board.py         看板生成脚本
#   tools\board_server.py  看板服务（地图服务的超集，只留在地工作区）
#   tools\start-board*.cmd 看板启动脚本
#   tools\README.md        内部开发文档（含看板章节）
$Forbidden = @('docs\board.json', 'docs\bugs.json', 'tools\board.py', 'tools\board_server.py',
               'tools\start-board.cmd', 'tools\start-board-app.cmd', 'tools\README.md')

# fixture 整目录一起带上（构建校验要用）
$FixtureDir = Join-Path $RepoRoot 'fixtures\state'
if (Test-Path -LiteralPath $FixtureDir) {
    Get-ChildItem -LiteralPath $FixtureDir -File | ForEach-Object {
        $Files += ,@(('fixtures\state\' + $_.Name), ('fixtures\state\' + $_.Name))
    }
}
# 证据样本（判据来源的实测记录，审查方需要它来判断 P1-2 的结论）
$EvidenceDir = Join-Path $RepoRoot 'fixtures\evidence'
if (Test-Path -LiteralPath $EvidenceDir) {
    Get-ChildItem -LiteralPath $EvidenceDir -File | ForEach-Object {
        $Files += ,@(('fixtures\evidence\' + $_.Name), ('fixtures\evidence\' + $_.Name))
    }
}
# legacy fixture：只用于「旧协议必须拒绝提交」的回归用例（正式校验不读它）
$LegacyFixtureDir = Join-Path $RepoRoot 'fixtures\state-legacy'
if (Test-Path -LiteralPath $LegacyFixtureDir) {
    Get-ChildItem -LiteralPath $LegacyFixtureDir -File | ForEach-Object {
        $Files += ,@(('fixtures\state-legacy\' + $_.Name), ('fixtures\state-legacy\' + $_.Name))
    }
}

Write-Host ''
Write-Host ('[1/4] 从工作区现取 ' + $Files.Count + ' 个文件') -ForegroundColor Cyan

if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
New-Item -ItemType Directory -Path $Stage -Force | Out-Null

foreach ($pair in $Files) {
    $srcRel = $pair[0]
    $dstRel = $pair[1]
    $src = Join-Path $RepoRoot $srcRel
    if (-not (Test-Path -LiteralPath $src)) { Fail ('白名单里的源文件不存在: ' + $srcRel) }
    if ($Forbidden -contains $dstRel) { Fail ('内部内容不允许进外发包: ' + $dstRel) }
    $dst = Join-Path $Stage $dstRel
    $dstDir = Split-Path -Parent $dst
    if (-not (Test-Path -LiteralPath $dstDir)) { New-Item -ItemType Directory -Path $dstDir -Force | Out-Null }
    Copy-Item -LiteralPath $src -Destination $dst -Force
}

# ---------------------------------------------------------------------------
# 逐文件比对：包内必须与工作区逐字节一致
# ---------------------------------------------------------------------------
Write-Host '[2/4] 逐文件比对 SHA256' -ForegroundColor Cyan
$mismatch = @()
foreach ($pair in $Files) {
    $srcRel = $pair[0]
    $dstRel = $pair[1]
    $a = (Get-FileHash -LiteralPath (Join-Path $RepoRoot $srcRel) -Algorithm SHA256).Hash
    $b = (Get-FileHash -LiteralPath (Join-Path $Stage $dstRel) -Algorithm SHA256).Hash
    if ($a -ne $b) { $mismatch += $srcRel }
}
if ($mismatch.Count -gt 0) {
    Fail ('以下文件复制后与工作区不一致：' + ($mismatch -join ', '))
}
Write-Host ('  ' + $Files.Count + ' 个文件全部一致') -ForegroundColor DarkGray

# ---------------------------------------------------------------------------
# SHA256SUMS.txt + 自校验
# ---------------------------------------------------------------------------
Write-Host '[3/4] 生成 SHA256SUMS.txt 并自校验' -ForegroundColor Cyan
$sums = New-Object System.Collections.ArrayList
foreach ($pair in ($Files | Sort-Object { $_[1] })) {
    $dstRel = $pair[1]
    $hash = (Get-FileHash -LiteralPath (Join-Path $Stage $dstRel) -Algorithm SHA256).Hash
    [void]$sums.Add(($hash.ToLower() + '  ' + ($dstRel -replace '\\', '/')))
}
$sumsPath = Join-Path $Stage 'SHA256SUMS.txt'
# 必须 UTF-8 无 BOM：文件名里有中文（使用说明.md），用 ASCII 会变成 ????，
# 后面的自校验就找不到文件了。
$sumsText = ($sums -join "`n") + "`n"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($sumsPath, $sumsText, $utf8NoBom)

$bad = @()
foreach ($line in (Get-Content -LiteralPath $sumsPath -Encoding UTF8)) {
    if ($line -notmatch '^([0-9a-f]{64})  (.+)$') { continue }
    $want = $Matches[1]
    $rel = $Matches[2]
    $p = Join-Path $Stage ($rel -replace '/', '\')
    if (-not (Test-Path -LiteralPath $p)) { $bad += $rel; continue }
    $got = (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLower()
    if ($got -ne $want) { $bad += $rel }
}
if ($bad.Count -gt 0) { Fail ('SHA256SUMS 自校验失败：' + ($bad -join ', ')) }
Write-Host '  自校验通过' -ForegroundColor DarkGray

# ---------------------------------------------------------------------------
# 压缩
# ---------------------------------------------------------------------------
Write-Host '[4/4] 压缩' -ForegroundColor Cyan
if (-not (Test-Path -LiteralPath $OutPath)) { New-Item -ItemType Directory -Path $OutPath -Force | Out-Null }
if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }

# Compress-Archive 会把 Stage 目录本身包进去，得到一个顶层目录；正是我们要的。
Compress-Archive -Path $Stage -DestinationPath $ZipPath -CompressionLevel Optimal
if (-not (Test-Path -LiteralPath $ZipPath)) { Fail '没有生成 zip' }

$zipSha  = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash
$zipSize = (Get-Item -LiteralPath $ZipPath).Length

Write-Host ''
Write-Host ('  包名   : ' + $PkgName + '.zip') -ForegroundColor White
Write-Host ('  路径   : ' + $ZipPath) -ForegroundColor White
Write-Host ('  字节数 : ' + $zipSize) -ForegroundColor White
Write-Host ('  sha256 : ' + $zipSha) -ForegroundColor White
Write-Host ('  buildId: ' + $Stamp) -ForegroundColor DarkGray
Write-Host ''
Write-Host '完成' -ForegroundColor Green
