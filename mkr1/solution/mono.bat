@echo off
%SystemRoot%\System32\chcp.com 65001 >nul
rem Usage: mono categorize ^| mono report --public ^| mono stats ^| mono review
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
set PY="%~dp0.venv\Scripts\python.exe" "%~dp0main.py"
rem review is interactive: run without the output filter
if /i "%~1"=="review" (%PY% %* & goto :eof)
if /i "%~1"=="label" (%PY% %* & goto :eof)
%PY% %* 2>&1 | %SystemRoot%\System32\findstr.exe /v /c:"platform independent libraries"
