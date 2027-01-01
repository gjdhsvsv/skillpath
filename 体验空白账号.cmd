@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".tools\local-demo.ps1" (
    echo This shortcut requires the local SkillPath installation.
    pause
    exit /b 1
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0.tools\local-demo.ps1" -Action learner
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
