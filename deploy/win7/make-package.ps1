<#
.SYNOPSIS
    构建 Windows 7 便携部署包（含 Python 3.8.10 运行时）。

.DESCRIPTION
    Python 官方从 3.9 起不再支持 Windows 7，3.8.10 是最后一个可用的官方版本。
    这个脚本把「看板代码 + Python 3.8 便携运行时 + 启动脚本」打成一个 zip，
    拷到 Win7 上解压即可运行，不需要安装 Python。

    产物默认落在 <仓库>\.deploy\liuliu-dashboard-win7.zip（不进版本库）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\make-package.ps1
    powershell -ExecutionPolicy Bypass -File .\make-package.ps1 -RuntimeZip D:\py\python-3.8.10-embed-win32.zip
#>
[CmdletBinding()]
param(
    # 已下好的 Python 3.8 embeddable zip；不传则从 python.org / 国内镜像下载
    [string]$RuntimeZip,
    # 输出目录
    [string]$OutDir,
    # 内层文件夹名（解压后看到的名字）
    [string]$Name = 'liuliu-dashboard-win7',
    [switch]$KeepStaging
)

$ErrorActionPreference = 'Stop'

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = (Resolve-Path (Join-Path $Here '..\..')).Path
$Dash = Join-Path $Repo 'dashboard'
if (-not (Test-Path (Join-Path $Dash 'server.py'))) {
    throw "找不到 $Dash\server.py —— 请在仓库的 deploy\win7 目录下运行本脚本"
}
if (-not $OutDir) { $OutDir = Join-Path $Repo '.deploy' }
$Staging = Join-Path $OutDir $Name
$ZipPath = Join-Path $OutDir "$Name.zip"

function Get-Runtime {
    param([string]$Target)
    if ($RuntimeZip) {
        if (-not (Test-Path $RuntimeZip)) { throw "指定的运行时 zip 不存在: $RuntimeZip" }
        return (Resolve-Path $RuntimeZip).Path
    }
    $cached = Join-Path $OutDir 'python-3.8.10-embed-amd64.zip'
    if (Test-Path $cached) { Write-Host "  复用已下载的运行时: $cached"; return $cached }

    $urls = @(
        'https://www.python.org/ftp/python/3.8.10/python-3.8.10-embed-amd64.zip',
        'https://registry.npmmirror.com/-/binary/python/3.8.10/python-3.8.10-embed-amd64.zip'
    )
    foreach ($u in $urls) {
        try {
            Write-Host "  下载 $u"
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $u -OutFile $cached -UseBasicParsing -TimeoutSec 120
            if ((Get-Item $cached).Length -gt 1MB) { return $cached }
            Remove-Item $cached -Force
        } catch {
            Write-Host "    失败: $($_.Exception.Message)"
        }
    }
    throw "运行时下载失败。请手动下载 python-3.8.10-embed-amd64.zip，再用 -RuntimeZip 指过来。"
}

function Copy-Dash {
    param([string]$From, [string]$To)
    New-Item -ItemType Directory -Force -Path $To | Out-Null
    $skipDirs = @('logs', '__pycache__', 'data')
    Get-ChildItem $From -Force | ForEach-Object {
        if ($_.PSIsContainer) {
            if ($skipDirs -contains $_.Name) { return }
            Copy-Dash -From $_.FullName -To (Join-Path $To $_.Name)
        } else {
            if ($_.Extension -eq '.pyc') { return }
            Copy-Item $_.FullName -Destination $To -Force
        }
    }
}

# ---------------------------------------------------------------- 组装
Write-Host "[1/5] 清理 $Staging"
if (Test-Path $Staging) { Remove-Item $Staging -Recurse -Force }
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
New-Item -ItemType Directory -Force -Path $Staging | Out-Null

Write-Host "[2/5] 拷贝看板代码"
Copy-Dash -From $Dash -To (Join-Path $Staging 'dashboard')
$plans = Join-Path $Repo 'plans'
if (Test-Path $plans) { Copy-Item $plans -Destination (Join-Path $Staging 'plans') -Recurse -Force }

Write-Host "[3/5] 铺开 Python 3.8 运行时"
$rtZip = Get-Runtime -Target $Staging
$rt = Join-Path $Staging 'runtime'
Expand-Archive -LiteralPath $rtZip -DestinationPath $rt -Force
if (-not (Test-Path (Join-Path $rt 'python.exe'))) { throw "运行时解压后没有 python.exe" }
$pyVer = & (Join-Path $rt 'python.exe') --version 2>&1
Write-Host "      $pyVer"

Write-Host "[4/5] 放启动脚本"
Copy-Item (Join-Path $Here 'start.cmd')              $Staging -Force
Copy-Item (Join-Path $Here 'install-autostart.cmd')  $Staging -Force
Copy-Item (Join-Path $Here 'uninstall-autostart.cmd') $Staging -Force
# run-hidden.vbs 与 start-hidden.cmd 在 dashboard 里，自启需要它们和 start.cmd 同级
# （包里用 deploy\win7 版的 start-hidden.cmd：包布局下日志要写进 dashboard\logs）
Copy-Item (Join-Path $Dash 'run-hidden.vbs')          $Staging -Force
Copy-Item (Join-Path $Here 'start-hidden.cmd')        $Staging -Force
# Win7 记事本按 BOM 认 UTF-8，没有 BOM 的中文会乱码
$readmeSrc = Join-Path $Here 'README-WIN7.md'
$readmeDst = Join-Path $Staging 'README-WIN7.txt'
$text = [System.IO.File]::ReadAllText($readmeSrc, [System.Text.UTF8Encoding]::new($false))
[System.IO.File]::WriteAllText($readmeDst, $text, [System.Text.UTF8Encoding]::new($true))

Write-Host "[5/5] 打包"
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $Staging, $ZipPath,
    [System.IO.Compression.CompressionLevel]::Optimal,
    $true)   # includeBaseDirectory = true

$mb = [math]::Round((Get-Item $ZipPath).Length / 1MB, 1)
Write-Host ""
Write-Host "[ok] $ZipPath  ($mb MB)"
Write-Host "     拷到 Windows 7 上解压，双击 start.cmd 即可。"
Write-Host "     文件清单:"
Get-ChildItem $Staging | ForEach-Object {
    $kind = if ($_.PSIsContainer) { '<DIR>' } else { '{0,8:N0}B' -f $_.Length }
    Write-Host ("       {0,-26} {1}" -f $_.Name, $kind)
}

if (-not $KeepStaging) {
    Remove-Item $Staging -Recurse -Force
    Write-Host "      （已清理临时目录，加 -KeepStaging 可保留以便检查）"
}
