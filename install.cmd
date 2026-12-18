@echo off
setlocal
cd /d "%~dp0"
echo 1. Codex
echo 2. Antigravity
echo 3. Both
choice /C 123 /M "Choose your AI client"
if errorlevel 4 exit /b 1
if errorlevel 3 (set "client=both") else if errorlevel 2 (set "client=antigravity") else (set "client=codex")
choice /C NY /M "Add speech and OCR? Downloads a local model. N for fast visual review"
if errorlevel 3 exit /b 1
if errorlevel 2 (set "speech=--speech") else (set "speech=")
py -3.11 install.py %client% %speech%
if errorlevel 1 (echo Install failed. Check Python 3.11, FFmpeg and network.) else (echo Installed. Open a new AI chat.)
pause
