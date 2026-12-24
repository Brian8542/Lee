# Wispr Flow 상시 구동 해제 (Windows) - 관리자 권한 PowerShell에서 실행
$TaskName = 'WisprFlowKeepAlive'
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
    Where-Object { $_.CommandLine -like '*WisprFlowKeepAlive\watchdog.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA 'WisprFlowKeepAlive') -ErrorAction SilentlyContinue
powercfg /change standby-timeout-ac 30
powercfg /change standby-timeout-dc 15
powercfg /change monitor-timeout-ac 10
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 1
powercfg /setdcvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 1
powercfg /setactive SCHEME_CURRENT
Write-Host '해제 완료. 절전 설정을 기본값(전원 연결 30분, 배터리 15분)으로 돌렸습니다.' -ForegroundColor Green
