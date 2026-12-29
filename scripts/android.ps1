# 在本机签名。支持环境变量，也支持由当前 Windows 用户保护的独立密码文件。
[CmdletBinding()]
param([string]$OutputDirectory)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
if ($PSVersionTable.PSVersion -lt [version]"7.4") { throw "需要 PowerShell 7.4+" }
$root = Split-Path $PSScriptRoot -Parent
$sign = Join-Path $env:LOCALAPPDATA "PersonalDesk/AndroidSigning"
$localPassword = -not $env:DESK_SIGN_PASSWORD
$localStore = -not $env:DESK_SIGN_STORE
if (!$OutputDirectory) { $OutputDirectory = Join-Path $root 'release' }
$null = New-Item -ItemType Directory -Path $OutputDirectory -Force
$target = Join-Path (Resolve-Path -LiteralPath $OutputDirectory) "PersonalDesk-0.3.0-android-arm64.apk"
if (Test-Path -LiteralPath $target) { throw "已存在同名产物，请指定另一个输出目录" }
Push-Location -LiteralPath (Join-Path $root 'mobile')
try {
    if ($localStore) { $env:DESK_SIGN_STORE = Join-Path $sign "personaldesk.p12" }
    if (!(Test-Path -LiteralPath $env:DESK_SIGN_STORE -PathType Leaf)) { throw "请指定自己的 DESK_SIGN_STORE" }
    if ($localPassword) {
        $secret = ConvertTo-SecureString ([IO.File]::ReadAllText((Join-Path $sign "password.dpapi")))
        $env:DESK_SIGN_PASSWORD = [Net.NetworkCredential]::new('', $secret).Password
    }
    flutter.bat build apk --release --target-platform android-arm64 --no-pub
    $apk = Join-Path $PWD 'build/app/outputs/flutter-apk/app-release.apk'
    if ($localPassword) { Remove-Item -LiteralPath Env:/DESK_SIGN_PASSWORD }
    apksigner.bat verify --verbose --print-certs $apk
    $zip = [IO.Compression.ZipFile]::OpenRead($apk)
    try {
        $abis = @($zip.Entries | Where-Object { $_.FullName -match '^lib/[^/]+/.+\.so$' } |
            ForEach-Object { $_.FullName.Split('/')[1] } | Sort-Object -Unique)
        if ($abis.Count -ne 1 -or $abis[0] -ne 'arm64-v8a') { throw "APK 包含非预期架构" }
        foreach ($file in 'lib/arm64-v8a/libapp.so','lib/arm64-v8a/libflutter.so','assets/flutter_assets/assets/NOTICE.md') {
            if (!$zip.GetEntry($file)) { throw "APK 文件缺失 $file" }
        }
    } finally { $zip.Dispose() }
    [IO.File]::Copy($apk, $target, $false)
    Get-FileHash -LiteralPath $target
} finally {
    Pop-Location
    if ($localPassword) { Remove-Item -LiteralPath Env:/DESK_SIGN_PASSWORD -ErrorAction SilentlyContinue }
    if ($localStore) { Remove-Item -LiteralPath Env:/DESK_SIGN_STORE -ErrorAction SilentlyContinue }
}
