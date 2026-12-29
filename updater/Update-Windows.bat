@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto python
if "%~1"=="" (
  py -3 project_update.py menu
) else (
  py -3 project_update.py apply "%~1"
)
goto done
:python
if "%~1"=="" (
  python project_update.py menu
) else (
  python project_update.py apply "%~1"
)
:done
if errorlevel 1 pause
endlocal
