@echo off
%SystemRoot%\System32\chcp.com 65001 >nul
rem Demo for the video: categorize new transactions, public report, stats.
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
set PY="%~dp0.venv\Scripts\python.exe" "%~dp0main.py"
set F=%SystemRoot%\System32\findstr.exe /v /c:"platform independent libraries"

echo === 1. Категоризація нових транзакцій ===
%PY% categorize 2>&1 | %F%
echo.
pause

echo === 2. Звіт за місяць ===
%PY% report --public 2>&1 | %F%
for /f "delims=" %%f in ('dir /b /o-d "%~dp0..\evidence\reports\chart_*.png"') do (
    start "" "%~dp0..\evidence\reports\%%f"
    goto :opened
)
:opened
echo.
pause

echo === 3. Історія запусків ===
%PY% stats 2>&1 | %F%
