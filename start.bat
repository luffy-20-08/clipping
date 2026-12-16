@echo off
echo ========================================================
echo        Starting AutoShorts AI (Free Local Clipper)
echo ========================================================
echo.

echo Starting FastAPI Backend on http://localhost:8000 ...
start "AutoShorts Backend" cmd /k "cd /d %~dp0backend && venv\Scripts\python.exe run.py"

echo Starting Next.js Frontend on http://localhost:3000 ...
start "AutoShorts Frontend" cmd /k "cd /d %~dp0frontend && npm run dev"

echo.
echo Both servers started!
echo Open your browser at: http://localhost:3000
echo ========================================================
pause
