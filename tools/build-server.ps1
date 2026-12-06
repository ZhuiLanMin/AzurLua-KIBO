#requires -Version 5.1
<#
.SYNOPSIS
    把 tools\map_server.py 打成 kibo-server.exe，并出具独立构建清单与冒烟测试。

.DESCRIPTION
    1.0.2 的发行包里 kibo-server.exe 与 1.0.1 字节完全相同——源码已经加了
    heartbeat 白名单和 Host/Origin 校验，但二进制没重打，地图因此持续判为数据过期。
    这个脚本把 server 的构建从"手工记得打"变成"可重复执行 + 可追溯"。

    步骤：
      1) PyInstaller onefile 打包 map_server.py（地图服务，不含内部看板代码）；
      2) 生成 RELEASE-MANIFEST-server.txt（version / buildId / script / sha256 / checks）；
      3) 起一个临时端口做冒烟：/api/health、/api/state?file=heartbeat.txt、越界路径。

    冒烟失败会返回非 0，避免把坏二进制发出去。

.PARAMETER Version
    产品版本号。默认 1.0.2（正式封包）；临时修 bug 时仍用 1.0.1。

.PARAMETER Port
    冒烟用的临时端口，默认 8899。

.PARAMETER SkipSmoke
    只打包不做冒烟（仅用于排查构建问题）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\build-server.ps1
#>
[CmdletBinding()]
param(
    [string]$Version = '1.0.2',
    [int]$Port = 8899,
    [switch]$SkipSmoke
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$RepoRoot  = Split-Path -Parent $PSScriptRoot
$ServerPy  = Join-Path $RepoRoot 'tools\map_server.py'
$OutDir    = Join-Path $RepoRoot 'dist\server'
$WorkDir   = Join-Path $RepoRoot 'build\server'
$SpecDir   = Join-Path $WorkDir 'spec'
$ExePath   = Join-Path $OutDir 'kibo-server.exe'

function Fail([string]$msg, [int]$code = 1) {
    Write-Host ''
    Write-Host ('[中止] ' + $msg) -ForegroundColor Red
    exit $code
}

if (-not (Test-Path -LiteralPath $ServerPy)) {
    Fail ('找不到源文件: ' + $ServerPy)
}

# ---------------------------------------------------------------------------
# 1. 版本信息
# ---------------------------------------------------------------------------
$buildId = Get-Date -Format 'yyyyMMdd-HHmm'
Write-Host ''
Write-Host '[1/3] 构建 kibo-server.exe' -ForegroundColor Cyan
Write-Host ('  源文件 : ' + $ServerPy) -ForegroundColor DarkGray
Write-Host ('  版本   : ' + $Version) -ForegroundColor DarkGray
Write-Host ('  buildId: ' + $buildId) -ForegroundColor DarkGray

$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { Fail 'PATH 里找不到 python' }

$verOut = & $python.Source -c "import sys, PyInstaller; print(sys.version.split()[0] + ' / PyInstaller ' + PyInstaller.__version__)" 2>&1
if ($LASTEXITCODE -ne 0) { Fail ('PyInstaller 不可用: ' + ($verOut -join ' ')) }
Write-Host ('  python : ' + ($verOut -join ' ')) -ForegroundColor DarkGray

# ---------------------------------------------------------------------------
# 2. PyInstaller
# ---------------------------------------------------------------------------
foreach ($d in @($OutDir, $WorkDir, $SpecDir)) {
    if (-not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
}
if (Test-Path -LiteralPath $ExePath) { Remove-Item -LiteralPath $ExePath -Force }

$buildArgs = @(
    '--noconfirm',
    '--clean',
    '--onefile',
    '--name', 'kibo-server',
    '--distpath', $OutDir,
    '--workpath', $WorkDir,
    '--specpath', $SpecDir,
    $ServerPy
)
& $python.Source '-m' 'PyInstaller' @buildArgs
if ($LASTEXITCODE -ne 0) { Fail ('PyInstaller 失败（exit ' + $LASTEXITCODE + '）') }
if (-not (Test-Path -LiteralPath $ExePath)) { Fail ('没有生成 ' + $ExePath) }

# ---------------------------------------------------------------------------
# 3. 冒烟测试
# ---------------------------------------------------------------------------
$smokeNote = 'skipped'
if (-not $SkipSmoke) {
    Write-Host ''
    Write-Host '[2/3] 冒烟测试（临时端口 ' -NoNewline -ForegroundColor Cyan
    Write-Host ($Port.ToString() + '）') -ForegroundColor Cyan

    $proc = $null
    $savedTemp = $null
    $savedTmp  = $null
    $savedDocs = $null
    $savedState = $null
    try {
        # 冒烟环境：exe 在 dist\server，docs 在仓库根，用 KIBO_DOCS 指过去。
        # TEMP 必须给长路径：本机 %TEMP% 是 8.3 短名（C:\Users\<用户>~1\...），
        # PyInstaller onefile 的 bootloader 在这个路径下报 "Could not create temporary directory"。
        $smokeTmp = Join-Path $WorkDir 'temp'
        if (-not (Test-Path -LiteralPath $smokeTmp)) { New-Item -ItemType Directory -Path $smokeTmp -Force | Out-Null }
        # 冒烟环境要和发行包一致：只有 map.html + mapdata，没有 board.json。
        # 用工作区的 docs 做冒烟会漏掉「发行包缺看板数据」这类问题（真实踩过一次）。
        $smokeDocs = Join-Path $WorkDir 'smoke-docs'
        if (Test-Path -LiteralPath $smokeDocs) { Remove-Item -LiteralPath $smokeDocs -Recurse -Force }
        New-Item -ItemType Directory -Path $smokeDocs -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $RepoRoot 'docs\map.html') -Destination $smokeDocs -Force
        $mapData = Join-Path $RepoRoot 'docs\mapdata'
        if (Test-Path -LiteralPath $mapData) {
            Copy-Item -LiteralPath $mapData -Destination (Join-Path $smokeDocs 'mapdata') -Recurse -Force
        }
        $savedTemp = $env:TEMP
        $savedTmp  = $env:TMP
        $savedDocs = $env:KIBO_DOCS
        $savedState = $env:KIBO_STATE
        $env:TEMP = $smokeTmp
        $env:TMP  = $smokeTmp
        $env:KIBO_DOCS = $smokeDocs
        # 状态目录固定用仓库里的脱敏样本：不依赖构建机是否装了 AzurLua，
        # 也不会因为构建机的真实目录里 has 什么而让冒烟结果飘。
        $env:KIBO_STATE = (Join-Path $RepoRoot 'fixtures\state')

        $proc = Start-Process -FilePath $ExePath -ArgumentList @('--port', $Port.ToString(), '--no-browser') -PassThru
        $base = 'http://127.0.0.1:' + $Port
        # 用 curl.exe 而不是 Invoke-WebRequest：本机的 PowerShell HTTP 栈会先试 IPv6 / 走代理，
        # 在 server 还没起来时能挂几十秒，冒烟测试会假死。
        $curl = (Get-Command curl.exe -ErrorAction SilentlyContinue)
        if (-not $curl) { Fail '找不到 curl.exe，无法做 HTTP 冒烟' }

        $ready = $false
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Milliseconds 250
            $code = & $curl.Source -s -o NUL -w '%{http_code}' --max-time 3 ($base + '/api/health') 2>$null
            if ("$code".Trim() -eq '200') { $ready = $true; break }
        }
        if (-not $ready) { Fail 'server 在 10 秒内没有起来' }

        # 3.1 健康检查
        $healthRaw = & $curl.Source -s --max-time 5 ($base + '/api/health') 2>$null
        $health = $healthRaw | ConvertFrom-Json
        if (-not $health.ok) { Fail '/api/health 返回 ok=false' }
        Write-Host ('  health        : ok, stateDir=' + $health.stateDirName + ' (' + $health.stateDirSource + '), contract=' + $health.contractVersion) -ForegroundColor DarkGray

        # 3.2 heartbeat 必须是 200（1.0.2 的旧二进制在这里被拒）
        $hbCode = & $curl.Source -s -o NUL -w '%{http_code}' --max-time 5 ($base + '/api/state?file=heartbeat.txt') 2>$null
        if ("$hbCode".Trim() -ne '200') { Fail ('/api/state?file=heartbeat.txt 返回 ' + $hbCode) }
        $hbBody = & $curl.Source -s --max-time 5 ($base + '/api/state?file=heartbeat.txt') 2>$null
        # 注意：$array -notmatch 返回的是"不匹配的元素数组"，非空即真，必须先 join 成字符串
        $hbText = ($hbBody -join "`n")
        if ($hbText -notmatch '#ts=') { Fail 'heartbeat.txt 内容里没有 #ts=（白名单放行了但内容不对）' }
        Write-Host '  heartbeat     : 200, 含 #ts=' -ForegroundColor DarkGray

        # 3.3 越界路径必须被拒绝
        $badCode = & $curl.Source -s -o NUL -w '%{http_code}' --max-time 5 ($base + '/api/state?file=..%2F..%2Fenabled.ini') 2>$null
        if ("$badCode".Trim() -eq '200') { Fail '越界路径 ..%2F..%2Fenabled.ini 没有被拒绝' }
        Write-Host ('  越界路径      : 已拒绝 (' + "$badCode".Trim() + ')') -ForegroundColor DarkGray

        # 3.4 内部看板路由必须不存在：对外包的 map_server 不注册这些接口。
        # 这条是回归保护 —— 防止哪天又把 board_server 的处理器带进发行版。
        foreach ($p in @('/api/board', '/api/board/')) {
            $boardCode = & $curl.Source -s -o NUL -w '%{http_code}' --max-time 5 ($base + $p) 2>$null
            if ("$boardCode".Trim() -ne '404') {
                Fail ('内部路由 ' + $p + ' 返回 ' + "$boardCode".Trim() + '（对外包必须是 404）')
            }
        }
        Write-Host '  内部路由      : /api/board 与 /api/board/ 均 404' -ForegroundColor DarkGray

        $smokeNote = 'passed'
    }
    finally {
        $env:TEMP = $savedTemp
        $env:TMP  = $savedTmp
        $env:KIBO_DOCS = $savedDocs
        if ($null -ne $savedState) { $env:KIBO_STATE = $savedState }
        else { Remove-Item Env:KIBO_STATE -ErrorAction SilentlyContinue }
        if ($proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
            Start-Sleep -Milliseconds 300
        }
    }
}

# ---------------------------------------------------------------------------
# 4. 清单
# ---------------------------------------------------------------------------
Write-Host ''
Write-Host '[3/3] 生成构建清单' -ForegroundColor Cyan
$sha = (Get-FileHash -LiteralPath $ExePath -Algorithm SHA256).Hash
$size = (Get-Item -LiteralPath $ExePath).Length
$manifest = Join-Path $OutDir 'RELEASE-MANIFEST-server.txt'
$mline = New-Object System.Collections.ArrayList
[void]$mline.Add('# kibo-server 构建清单')
[void]$mline.Add('')
[void]$mline.Add('version   = ' + $Version)
[void]$mline.Add('buildId   = ' + $buildId)
[void]$mline.Add('builtAt   = ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
[void]$mline.Add('script    = tools/map_server.py')
[void]$mline.Add('python    = ' + ($verOut -join ' '))
[void]$mline.Add('checks    = ' + $smokeNote)
[void]$mline.Add('')
[void]$mline.Add('## 产物')
[void]$mline.Add('')
[void]$mline.Add(('{0,-20} {1,12}  {2}' -f 'file', 'bytes', 'sha256'))
[void]$mline.Add(('{0,-20} {1,12}  {2}' -f 'kibo-server.exe', $size, $sha))
[void]$mline.Add('')
[void]$mline.Add('NOTE: version = product version (temp builds stay 1.0.1; 1.0.2 = official seal).')
[void]$mline.Add('buildId is the identity of this exact binary.')
$mline | Set-Content -LiteralPath $manifest -Encoding UTF8

Write-Host ''
Write-Host '  exe    : ' + $ExePath -ForegroundColor White
Write-Host '  清单   : ' + $manifest -ForegroundColor White
Write-Host ('  sha256 : ' + $sha) -ForegroundColor White
Write-Host ''
Write-Host '完成' -ForegroundColor Green
