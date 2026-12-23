@echo off
setlocal DisableDelayedExpansion
rem CMotive CMake Windows launcher. Native OS architecture is detected by Python.
rem Quoted paths are supported; specify CMOTIVE_PYTHON to select Python 3.10+.
if not defined CMOTIVE_PYTHON set "CMOTIVE_PYTHON=python.exe"
"%CMOTIVE_PYTHON%" "%~dp0tools\build_cmake.py" windows %*
set "CMOTIVE_EXIT=%ERRORLEVEL%"
if not "%CMOTIVE_EXIT%"=="0" echo CMotive Windows build failed with exit %CMOTIVE_EXIT%. See the diagnostic and receipt above. 1>&2
exit /b %CMOTIVE_EXIT%
