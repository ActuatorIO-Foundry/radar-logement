@echo off
setlocal
pushd "%~dp0" || exit /b 1
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 goto use_py
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 goto use_python
echo Installe Python 3.10 ou superieur depuis https://www.python.org/downloads/windows/.
set "radar_status=1"
goto finish

:use_py
py -3 server.py --host 127.0.0.1 --open
goto save_status

:use_python
python server.py --host 127.0.0.1 --open

:save_status
set "radar_status=%errorlevel%"

:finish
popd
if not "%radar_status%"=="0" pause
exit /b %radar_status%
