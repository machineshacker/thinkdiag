@echo off
rem Start the Think Diag web tool (Windows). Double-click or run from a terminal.
cd /d "%~dp0"
where node >nul 2>nul
if errorlevel 1 (
  echo Node.js is not installed. Get Node 22 LTS or newer from https://nodejs.org and run this again.
  pause
  exit /b 1
)
node scripts\start.mjs %*
if errorlevel 1 pause
