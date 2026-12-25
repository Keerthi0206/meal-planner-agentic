@echo off
rem Windows: double-click this file
cd /d "%~dp0"
if exist .venv\ready goto run
echo First start: installing what the app needs. This takes a few minutes.
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" || goto nopython
py -3 -m venv .venv || goto failed
.venv\Scripts\python -m pip install --quiet -r requirements.txt || goto failed
type nul > .venv\ready
:run
.venv\Scripts\python run.py
pause
exit /b
:nopython
echo Please install Python 3.11 or newer from https://www.python.org/downloads/ and start this again.
pause
exit /b 1
:failed
echo The install did not finish. Check your internet connection and start this again.
pause
exit /b 1
