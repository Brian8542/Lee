# Wispr Flow 현재 설정 점검 (Windows, 읽기 전용) - 로그인 정보 등 민감한 값은 출력하지 않음
$cfg = Join-Path $env:APPDATA 'Wispr Flow\config.json'
if (-not (Test-Path $cfg)) {
    $cfg = Get-ChildItem -Path $env:APPDATA, $env:LOCALAPPDATA -Filter config.json -Recurse -Depth 2 -ErrorAction SilentlyContinue |
           Where-Object { $_.DirectoryName -match 'wispr' } | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $cfg) { Write-Host 'Wispr Flow 설정 파일을 찾지 못했습니다.' -ForegroundColor Red; exit 1 }
$u = (Get-Content $cfg -Raw -Encoding UTF8 | ConvertFrom-Json).prefs.user
$mic = ($u.rankedAudioDevices | Where-Object { $_.deviceId -eq $u.overrideAudioDeviceId } | Select-Object -First 1).name
Write-Host "설정 파일: $cfg"
Write-Host ''
Write-Host "선택 언어      : $($u.selectedLanguages -join ', ')"
Write-Host "사용한 언어    : $($u.usedLanguages -join ', ')"
Write-Host "지정 마이크    : $(if ($mic) { $mic } else { '자동 (지정 안 함)' })"
Write-Host "마이크 목록    : $(($u.rankedAudioDevices | ForEach-Object { $_.name }) -join ' | ')"
Write-Host "효과음         : $($u.enableSounds)"
Write-Host '단축키 (키 코드 = 기능):'
$u.shortcuts.PSObject.Properties | ForEach-Object { Write-Host ("  {0,-14} = {1}" -f $_.Name, $_.Value) }
