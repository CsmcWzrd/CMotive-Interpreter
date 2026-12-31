@echo off
setlocal EnableExtensions DisableDelayedExpansion
echo EXPERIMENTAL PORTABLE BINARY80 - not production-qualified.
call "%~dp0build-windows.bat" --experimental-portable-ldouble %*
exit /b %ERRORLEVEL%
