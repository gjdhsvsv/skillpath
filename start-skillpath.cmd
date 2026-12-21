@echo off
setlocal
cd /d "%~dp0"
set "PROFILE=%USERPROFILE%\.skillpath-demo\group33-poc.sqlite3"
set "MODE=--phase3-poc"
if /I "%~1"=="fresh" set "PROFILE=%TEMP%\skillpath-demo-%RANDOM%-%RANDOM%-%RANDOM%.sqlite3"
if /I "%~1"=="learner" (
  set "PROFILE=%USERPROFILE%\.skillpath-demo\group33-learner.sqlite3"
  set "MODE=--learner"
)
echo SkillPath - Group 33
echo Profile file: %PROFILE%
echo To stop the local server press Ctrl+C.
where py.exe >nul 2>nul
if errorlevel 1 (
  python -B design\demo_server.py %MODE% --db "%PROFILE%" --open-browser
) else (
  py -3 -B design\demo_server.py %MODE% --db "%PROFILE%" --open-browser
)
if errorlevel 1 pause
endlocal
