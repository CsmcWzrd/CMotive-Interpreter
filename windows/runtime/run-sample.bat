@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "runtime-initialized.txt" (
    echo Run initialize-runtime.bat first.
    popd
    exit /b 1
)
set "OUT=sample-example-%RANDOM%-%RANDOM%.exz"
"bin\CMotiveBCC.exe" "examples\sample-example.CMOT" --link "share\cmotive\stdlib\CMotiveAndObjective.exz" -o "%OUT%"
if errorlevel 1 (
    popd
    exit /b 1
)
"bin\CMotive.exe" "%OUT%"
set "RC=%ERRORLEVEL%"
echo Sample EXZ: %OUT%
popd
exit /b %RC%
