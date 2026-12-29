param([switch]$Apply)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security
function Get-ByteHash([byte[]]$Value) {
    [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($Value)).Replace('-','')
}
$rows=Get-Content -LiteralPath "$PSScriptRoot\manifest.json" -Raw|ConvertFrom-Json
$queue=@()
foreach($row in $rows){
    $encrypted=[IO.File]::ReadAllBytes((Join-Path $PSScriptRoot ($row.key+'.dpapi')))
    $original=[Security.Cryptography.ProtectedData]::Unprotect($encrypted,$null,'CurrentUser')
    if((Get-ByteHash $original) -ne $row.before){throw 'Backup damaged'}
    $actual=(Get-FileHash -LiteralPath $row.file -Algorithm SHA256).Hash
    if($actual -eq $row.before){continue}
    if($actual -ne $row.after){throw "File changed since update, aborting. $($row.key)"}
    $queue+=@{row=$row;bytes=$original}
}
if($Apply){
    foreach($item in $queue){
        $path=$item.row.file
        if((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $item.row.after){throw 'Concurrent change'}
        $tmp=$path+'.'+([guid]::NewGuid().ToString('N'))+'.tmp'
        [IO.File]::WriteAllBytes($tmp,$item.bytes)
        [IO.File]::Replace($tmp,$path,[NullString]::Value)
        if((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $item.row.before){throw 'Restore failed'}
    }
}
Write-Output ("Verified "+$rows.Count+" backups. Pending files at start "+$queue.Count)
