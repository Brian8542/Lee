# Wispr Flow for Windows

| 파일 | 하는 일 |
|---|---|
| `install-keepalive.ps1` | 로그인 시 자동 실행, 꺼지면 5초 안에 재실행, 절전·최대 절전·덮개 닫기 절전 끄기 |
| `uninstall-keepalive.ps1` | 위 설정 해제, 절전 설정을 기본값으로 복구 |
| `check-settings.ps1` | 현재 언어·마이크·단축키 설정 확인 (읽기 전용) |
| `../wispr-flow-usage/usage.py` | 하루·주별 사용량, 마이크별 성공률 분석 (읽기 전용, Python 필요) |

## 1. 내려받기 (PowerShell)
```powershell
$d="$env:USERPROFILE\wispr-flow-windows"; New-Item -ItemType Directory -Force $d | Out-Null; $b="https://raw.githubusercontent.com/brian8542/lee/claude/relaxed-ritchie-f1xv1s/scripts"; "windows/install-keepalive.ps1","windows/uninstall-keepalive.ps1","windows/check-settings.ps1","wispr-flow-usage/usage.py" | ForEach-Object { Invoke-WebRequest "$b/$_" -OutFile (Join-Path $d (Split-Path $_ -Leaf)) }; cd $d
```

## 2. 꺼지지 않게 설치 (관리자 권한으로 자동 전환됨)
```powershell
powershell -ExecutionPolicy Bypass -File .\install-keepalive.ps1
```

## 3. 설정 확인
```powershell
powershell -ExecutionPolicy Bypass -File .\check-settings.ps1
```

## 4. 사용량 분석 (Python이 없으면 먼저 `winget install Python.Python.3.12`)
```powershell
python .\usage.py
```

## 해제
```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall-keepalive.ps1
```
