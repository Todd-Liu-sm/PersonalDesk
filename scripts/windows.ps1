# 在全新工作目录中打包，保留原始运行时和依赖声明。产物不附带个人配置。
[CmdletBinding()]
param([string]$Runtime = $env:DESK_ELECTRON, [string]$Backend)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (!$IsWindows -or $PSVersionTable.PSVersion -lt [version]'7.4') { throw '需要 Windows PowerShell 7.4+' }
$root = Split-Path $PSScriptRoot -Parent
Push-Location -LiteralPath $root
try {
    $python = Join-Path $root '.venv/Scripts/python.exe'
    $version = (Get-Content -Raw client/desk/package.json | ConvertFrom-Json).version
    $dir = Join-Path $root "release/PersonalDesk-$version-win-x64"
    if ((Test-Path -LiteralPath $dir) -or (Test-Path -LiteralPath "$dir.zip")) { throw '此版本已存在，请在干净工作目录中构建' }
    if (!$Runtime) {
        $Runtime = Join-Path $root 'build/electron-44.11.5'
        $file = Join-Path $root 'build/electron-v44.11.5-win32-x64.zip'
        if (Test-Path -LiteralPath $Runtime) { throw '请提供核验过的 -Runtime 目录或使用空白构建目录' }
        $null = New-Item -ItemType Directory -Path $Runtime
        if (!(Test-Path -LiteralPath $file)) {
            curl.exe --fail --location --retry 3 --output $file 'https://github.com/electron/electron/releases/download/v44.11.5/electron-v44.11.5-win32-x64.zip'
        }
        if ((Get-FileHash -LiteralPath $file).Hash -ne '2938040ee81382bb8a99954425a316fee17f23d55f5be0ef413275f7e793c8af') { throw 'Electron SHA-256 不匹配' }
        tar.exe -xf $file -C $Runtime
    }
    if (!$Backend) {
        & ./scripts/build.ps1 -Label win03
        $Backend = Join-Path $root 'release/win03/Cangye'
    }
    $env:DESK_CANGYE = (Resolve-Path -LiteralPath $Backend).Path
    $env:DESK_ELECTRON = (Resolve-Path -LiteralPath $Runtime).Path
    & $python -B -X utf8 scripts/notices.py
    npm.cmd run build --prefix client/desk
    node client/desk/package.cjs
    [IO.Compression.ZipFile]::CreateFromDirectory($dir,"$dir.zip",'Optimal',$true)
    Get-FileHash -LiteralPath "$dir.zip"
} finally { Pop-Location }
