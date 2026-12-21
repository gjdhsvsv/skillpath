@echo off
setlocal
cd /d "%~dp0"
set "PYEXE=py -3"
where py.exe >nul 2>nul
if errorlevel 1 set "PYEXE=python"
%PYEXE% -B -c "import sys;sys.exit(sys.version_info[:2] < (3,10))"
if errorlevel 1 (
  echo Please install Python 3.10 or newer.
  goto failed
)
echo SkillPath - Group 33 - temporary synthetic data only
for %%T in (check_foundation check_feedback_http check_rubric check_report_action check_trial_readout check_delete_confirmation check_recovery_order check_compact_state) do (
  echo.
  echo Running %%T
  %PYEXE% -B -X utf8 validation\%%T.py
  if errorlevel 1 goto failed
)
echo.
echo PASS - local checks only. Human trials and hosted deployment are separate.
if /I not "%~1"=="quiet" pause
exit /b 0
:failed
echo.
echo FAIL - read the first error above.
if /I not "%~1"=="quiet" pause
exit /b 1
