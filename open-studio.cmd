@echo off
setlocal
set "kit=%LOCALAPPDATA%\DouyinReviewKit"
if not exist "%kit%\studio2\studio.py" (
  echo Please run install.cmd first.
  pause
  exit /b 1
)
echo Jingdu Studio 2.0 is running locally. Close this window to stop the local server.
"%kit%\.venv\Scripts\python.exe" -X utf8 -I "%kit%\studio2\studio.py" ui
if errorlevel 1 (
  echo Could not start Jingdu Studio.
  pause
  exit /b 1
)
