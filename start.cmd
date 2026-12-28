@echo off
rem Starts everything on this computer: Docker, the map engine, and Natro Navigation. Close the window to stop the last.
cd /d "%~dp0"
docker info >nul 2>&1
if not errorlevel 1 goto engine
echo Starting Docker...
start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
:wait
timeout /t 3 /nobreak >nul
docker info >nul 2>&1
if errorlevel 1 goto wait
:engine
docker compose -f deploy\compose.yaml up -d
if errorlevel 1 goto failed
rem The roads as your own drives have shown them, when there are new ones.
uv run python -m natro_navigation.learn
start "" /b cmd /c "timeout /t 6 /nobreak >nul & start http://127.0.0.1:8093"
uv run python -m natro_navigation
:failed
pause
