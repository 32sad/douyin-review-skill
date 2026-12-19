@echo off
setlocal
cd /d "%~dp0"
echo.
echo  Jingdu 2.0  -  Douyin Review Skill for Windows
echo.
echo  1. Codex
echo  2. Antigravity
echo  3. Both
echo  4. Studio only
echo.
choice /C 1234 /M "Choose your AI client"
if errorlevel 5 exit /b 1
if not errorlevel 1 exit /b 1
if errorlevel 4 (set "client=standalone") else if errorlevel 3 (set "client=both") else if errorlevel 2 (set "client=antigravity") else (set "client=codex")
echo.
echo  N = Motion, editing, OCR and fast review
echo  Y = Also add story, speech and stem analysis
choice /C NY /M "Install extra models?"
if errorlevel 3 exit /b 1
if not errorlevel 1 exit /b 1
if errorlevel 2 (set "extra=--speech") else (set "extra=")
py -3.11 -X utf8 -I install.py %client% %extra%
if errorlevel 1 (
  echo Install failed. Check Python 3.11, FFmpeg and network.
  pause
  exit /b 1
)
echo Installed. Double-click open-studio.cmd.
pause
exit /b 0
