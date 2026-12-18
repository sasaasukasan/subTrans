$ErrorActionPreference = 'SilentlyContinue'
$since = (Get-Date).AddHours(-2)
$evts = Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=$since} |
        Where-Object { $_.Message -like '*subTrans*' }
if (-not $evts) {
    Write-Output "no subTrans entries in Application log (last 2h)"
} else {
    $evts | Select-Object -First 8 | ForEach-Object {
        $first = ($_.Message -split "`r?`n")[0]
        Write-Output ("{0:HH:mm:ss}  Id={1}  {2}  |  {3}" -f $_.TimeCreated, $_.Id, $_.ProviderName, $first)
    }
}
