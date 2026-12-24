# Wispr Flow 상시 구동 설치 (Windows)
# - 로그인 즉시 Wispr Flow 실행, 꺼지면 5초 안에 다시 실행 (작업 스케줄러 + 감시 스크립트)
# - 감시 스크립트가 실행되는 동안 화면/시스템 절전 차단
# - 전원 설정: 절전·최대 절전·덮개 닫기 동작 끄기
# 실행: 관리자 권한 PowerShell에서
#   powershell -ExecutionPolicy Bypass -File install-keepalive.ps1

$ErrorActionPreference = 'Stop'
$TaskName   = 'WisprFlowKeepAlive'
$SupportDir = Join-Path $env:LOCALAPPDATA 'WisprFlowKeepAlive'
$Watchdog   = Join-Path $SupportDir 'watchdog.ps1'
$LogFile    = Join-Path $SupportDir 'watchdog.log'

# 0) 관리자 권한 확인 (전원 설정 변경에 필요)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host '관리자 권한이 필요합니다. 관리자 권한으로 다시 실행합니다...' -ForegroundColor Yellow
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -NoExit -File `"$PSCommandPath`""
    exit
}

# 1) Wispr Flow 실행 파일 찾기
$exe = $null
$running = Get-Process -Name 'Wispr Flow' -ErrorAction SilentlyContinue | Select-Object -First 1
if ($running -and $running.Path) { $exe = $running.Path }
if (-not $exe) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'WisprFlow\Wispr Flow.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Wispr Flow\Wispr Flow.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\wispr-flow\Wispr Flow.exe'),
        (Join-Path $env:ProgramFiles 'Wispr Flow\Wispr Flow.exe')
    )
    $exe = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $exe) {
    $exe = Get-ChildItem -Path $env:LOCALAPPDATA, $env:ProgramFiles -Filter 'Wispr Flow.exe' -Recurse -ErrorAction SilentlyContinue |
           Select-Object -First 1 -ExpandProperty FullName
}
if (-not $exe) { throw "'Wispr Flow.exe'를 찾지 못했습니다. Wispr Flow를 실행한 상태에서 다시 시도하세요." }
Write-Host "앱 위치: $exe"

# Squirrel 설치본이면 Update.exe 런처로 실행해야 업데이트 후에도 최신 버전이 켜짐
$updateExe = Join-Path (Split-Path (Split-Path $exe -Parent) -Parent) 'Update.exe'
$launchExe = $exe; $launchArgs = ''
if ((Test-Path $updateExe) -and ((Split-Path (Split-Path $exe -Parent) -Leaf) -like 'app-*')) {
    $launchExe = $updateExe; $launchArgs = '--processStart "Wispr Flow.exe"'
}

New-Item -ItemType Directory -Force -Path $SupportDir | Out-Null

# 2) 감시 스크립트
@"
`$ErrorActionPreference = 'SilentlyContinue'
Add-Type -Namespace Win32 -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
# ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED : 이 스크립트가 사는 동안 절전 차단
[Win32.Power]::SetThreadExecutionState(0x80000003) | Out-Null
while (`$true) {
    if (-not (Get-Process -Name 'Wispr Flow' -ErrorAction SilentlyContinue)) {
        Add-Content -Path '$LogFile' -Value ("{0} Wispr Flow 미실행 감지 -> 재실행" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')) -Encoding UTF8
        if ('$launchArgs') { Start-Process -FilePath '$launchExe' -ArgumentList '$launchArgs' }
        else { Start-Process -FilePath '$launchExe' }
        Start-Sleep -Seconds 10
    }
    Start-Sleep -Seconds 5
}
"@ | Set-Content -Path $Watchdog -Encoding UTF8

# 3) 작업 스케줄러: 로그인 시 시작, 죽으면 1분마다 무제한 재시작, 시간 제한 없음, 배터리여도 실행
$user = "$env:USERDOMAIN\$env:USERNAME"
$action    = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Watchdog`""
$trigger   = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
             -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
             -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'Wispr Flow가 항상 실행되도록 감시합니다.' | Out-Null
Start-ScheduledTask -TaskName $TaskName

# 4) 전원 설정 (현재 전원 계획, 전원 연결/배터리 모두)
powercfg /change standby-timeout-ac 0      # 절전 안 함
powercfg /change standby-timeout-dc 0
powercfg /change hibernate-timeout-ac 0    # 최대 절전 안 함
powercfg /change hibernate-timeout-dc 0
powercfg /change monitor-timeout-ac 0      # 화면 끄지 않음 (전원 연결 시)
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0   # 덮개 닫아도 아무것도 안 함
powercfg /setdcvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
powercfg /setactive SCHEME_CURRENT
powercfg /hibernate off 2>$null            # 최대 절전 기능 끄기

Write-Host ''
Write-Host '설치 완료. Wispr Flow는 로그인 시 자동 실행되고, 꺼지면 5초 안에 다시 켜집니다.' -ForegroundColor Green
Write-Host "  상태 확인: Get-ScheduledTask -TaskName $TaskName | Select-Object State"
Write-Host "  로그:      $LogFile"
