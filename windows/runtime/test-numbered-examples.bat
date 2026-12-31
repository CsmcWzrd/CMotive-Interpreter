@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "runtime-initialized.txt" (
    echo Run initialize-runtime.bat first.
    popd
    exit /b 1
)
python tests\run_numbered_examples.py --examples share\cmotive\examples\numbered --headers share\cmotive\examples\numbered\headers --stdlib-include share\cmotive\stdlib\include --bin bin --out test-receipts --unique-output
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
