# 只构建本机发布目录。不会触碰资料库、真实宿主配置或远端仓库。
[CmdletBinding()]
param([string]$Label = ("local-" + (Get-Date -Format "yyyyMMdd-HHmmss")))
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
if (-not $IsWindows -or $PSVersionTable.PSVersion -lt [version]'7.4') {throw '需要 Windows 和 PowerShell 7.4+'}
if ($Label -notmatch '^[a-zA-Z0-9][\w.-]{0,49}$') {throw '构建标记有误'}
$root = Split-Path $PSScriptRoot -Parent
$dir = Join-Path $root "build/$Label"
$out = Join-Path $root "release/$Label"
if ((Test-Path -LiteralPath $dir) -or (Test-Path -LiteralPath $out)) {throw '构建目录已存在，请换一个新标记。'}
$python = Join-Path $root '.venv/Scripts/python.exe'
Push-Location -LiteralPath $root
try {
    $env:PYTHONUTF8='1'
    $env:PYTHONDONTWRITEBYTECODE='1'
    $null=New-Item -ItemType Directory -Path $dir
    $null=New-Item -ItemType Directory -Path $out
    npm.cmd --prefix client run build
    & $python -B -X utf8 scripts/make_icon.py "$dir/icon.png"
    $argsBuild=@(
        '--onedir','--name','Cangye','--console','--hide-console','hide-early',
        '--log-level','WARN','--noupx','--distpath',$out,'--workpath',"$dir/cache",'--specpath',$dir,
        '--paths',$root,'--paths',"$root/scripts",'--paths',"$root/duoagent",'--paths',"$root/duoagent/mcp_idle",
        '--add-data',"$root/duoagent/ui:ui",'--add-data',"$root/duoagent/routes.json:.",
        '--add-data',"$root/duoagent/mcp_idle/restore.ps1:.",'--icon',"$dir/icon.png",'--add-data',"$root/client/dist:client/dist",
        '--hidden-import','uvicorn.protocols.websockets.websockets_sansio_impl',
        '--hidden-import','uvicorn.protocols.http.h11_impl','--hidden-import','uvicorn.lifespan.on',
        '--hidden-import','anyio._backends._asyncio','--collect-data','jsonschema_specifications',
        '--copy-metadata','PyYAML','--copy-metadata','mcp','--copy-metadata','mcp-types','--copy-metadata','uvicorn',
        '--copy-metadata','httpx','--copy-metadata','httpx2','--copy-metadata','fastapi',
        '--copy-metadata','bagit','--copy-metadata','watchfiles','--copy-metadata','filelock',
        '--copy-metadata','anyio','--copy-metadata','python-multipart','--copy-metadata','starlette',
        '--exclude-module','PIL','--exclude-module','playwright','--exclude-module','pytest',
        '--exclude-module','tkinter','--exclude-module','PyInstaller',"$root/start.py"
    )
    & $python -B -X utf8 -m PyInstaller @argsBuild
    Write-Output "构建完成 $out/Cangye/Cangye.exe"
} finally {Pop-Location}
