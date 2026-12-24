@echo off
setlocal
title EET433 Electric Field Viewer
cd /d "%~dp0"

rem ===== SETTINGS: edit here if the box changes =====
set "LENGTH=16"
set "WIDTH=14"
set "AVG=3"
rem Leave PORT empty to auto-detect, or write it like: set "PORT=COM4"
set "PORT="
rem Leave empty = probe grid centered in the box. Otherwise distance in cm.
set "FIRST_X="
set "FIRST_Y="
rem ==================================================

set "SCRIPT=field_viewer (2).py"
if not exist "%SCRIPT%" set "SCRIPT=field_viewer.py"
if not exist "%SCRIPT%" goto noscript

set "PY=py -3"
%PY% -c "import sys" >nul 2>&1
if not errorlevel 1 goto havepy
set "PY=python"
%PY% -c "import sys" >nul 2>&1
if not errorlevel 1 goto havepy
goto nopython

:havepy
%PY% -c "import serial, numpy, scipy, matplotlib" >nul 2>&1
if not errorlevel 1 goto start
echo First run: installing the needed libraries, please wait...
%PY% -m pip install pyserial numpy scipy matplotlib
if errorlevel 1 goto nopip

:start
set "OPTS=--length %LENGTH% --width %WIDTH% --avg %AVG% --theory-from-fit"
if defined PORT set "OPTS=%OPTS% --port %PORT%"
if defined FIRST_X set "OPTS=%OPTS% --first-x %FIRST_X%"
if defined FIRST_Y set "OPTS=%OPTS% --first-y %FIRST_Y%"
%PY% "%SCRIPT%" %OPTS%
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo The viewer stopped with an error. Check:
echo   1. The Arduino Mega USB cable is connected.
echo   2. The Serial Monitor in the Arduino IDE is closed.
echo   3. If the wrong port was opened, write yours in the PORT line of this file.
pause
exit /b 1

:noscript
echo field_viewer.py was not found. Keep this file in the same folder as it.
pause
exit /b 1

:nopython
echo Python was not found. Install it from python.org and tick "Add to PATH".
pause
exit /b 1

:nopip
echo Could not install the libraries. Check the internet connection and try again.
pause
exit /b 1
