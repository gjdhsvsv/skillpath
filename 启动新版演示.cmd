@echo off
setlocal EnableExtensions
cd /d "%~dp0" || exit /b 1
echo SkillPath R5 - local synthetic demo
echo Guide: docs\R5-local.md
if not exist ".tools\local-demo.ps1" goto standard
set "MODE=planner"
if /i "%~1"=="--check" set "MODE=check"
if /i "%~1"=="--stop" set "MODE=stop"
if /i "%~1"=="--learner" set "MODE=learner"
if /i "%~1"=="--start" set "MODE=start"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0.tools\local-demo.ps1" -Action %MODE%
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" if /i not "%~1"=="--check" pause
exit /b %RC%
:standard
if /i "%~1"=="--stop" exit /b 1
set "MISSING="
for %%T in (powershell.exe docker.exe node.exe npm.cmd) do (
    where.exe /q %%T
    if errorlevel 1 (
        echo Missing tool: %%T
        set "MISSING=1"
    )
)
if not exist ".tools\uv\bin\uv.exe" (
    where.exe /q uv.exe
    if errorlevel 1 (
        echo Missing tool: uv.exe
        set "MISSING=1"
    )
)
where.exe /q node.exe && (
    node.exe -e "process.exit(process.versions.node.split('.')[0]==='24'?0:1)"
    if errorlevel 1 (
        echo This version requires Node.js 24.
        set "MISSING=1"
    )
)
if defined MISSING goto missing
echo Tool check passed. Docker Desktop, Compose and Python 3.12 must be available.
if /i "%~1"=="--check" exit /b 0
echo Existing demo databases are migrated on startup. Back up first.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\start.ps1" -Environment demo
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
:missing
echo Install missing tools before starting the demo. No database was started.
if /i not "%~1"=="--check" pause
exit /b 1
