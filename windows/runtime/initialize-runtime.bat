@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "ROOT=%CD%"
set "LOG=%ROOT%\initialization.log"
set "PHASE=initial setup"
if exist ".cmotive-initialize.lock\" (
    echo Another initialization is running or a previous run left a lock.
    echo If no initialization is running, remove .cmotive-initialize.lock and retry.
    popd
    exit /b 1
)
mkdir ".cmotive-initialize.lock" 2>nul
if errorlevel 1 (
    popd
    exit /b 1
)
set "STAGE=.cmotive-init-%RANDOM%-%RANDOM%"
if exist "%STAGE%" goto failed
mkdir "%STAGE%\bin" "%STAGE%\libexec" "%STAGE%\stdlib" 2>nul
if errorlevel 1 goto failed
> "%LOG%" echo CMotive target-runtime initialization (exact smoke-output checks)
set "PHASE=staging native binaries"
for %%F in (CMotive.exe CMotiveBCC.exe build-tool-images.exe libparrot.dll) do (
    copy /b /y "bin\%%F" "%STAGE%\bin\%%F" >> "%LOG%" 2>&1
    if errorlevel 1 goto failed
)
rem Copy optional dynamically linked dependencies from this exact package.
for %%F in ("bin\*.dll") do (
    if /i not "%%~nxF"=="libparrot.dll" if exist "%%~fF" (
        copy /b /y "%%~fF" "%STAGE%\bin\%%~nxF" >> "%LOG%" 2>&1
        if errorlevel 1 goto failed
    )
)
set "PHASE=generating command images"
echo Generating native command images...
>> "%LOG%" echo [images] Running build-tool-images.exe
"%STAGE%\bin\build-tool-images.exe" "%ROOT%\%STAGE%\libexec" >> "%LOG%" 2>&1
if errorlevel 1 goto failed
set "PHASE=loading compiler command image"
"%STAGE%\bin\CMotiveBCC.exe" --version >> "%LOG%" 2>&1
if errorlevel 1 goto failed
set "PHASE=checking 64-bit integer literal and XOR support"
echo Checking 64-bit integer support...
"%STAGE%\bin\CMotiveBCC.exe" "%ROOT%\examples\integer-literal-regression.CMOT" --emit-pir "%ROOT%\%STAGE%\integer-regression.pir" -o "%ROOT%\%STAGE%\integer-regression.exz" >> "%LOG%" 2>&1
if errorlevel 1 goto failed
"%STAGE%\bin\CMotive.exe" "%ROOT%\%STAGE%\integer-regression.exz" > "%STAGE%\integer-output.txt" 2>> "%LOG%"
if errorlevel 1 goto failed
type "%STAGE%\integer-output.txt" >> "%LOG%"
call :assert-smoke-output "%STAGE%\integer-output.txt" "Full-width integer and XOR check passed."
if errorlevel 1 goto failed
echo Compiling bundled standard libraries...
for %%L in (CMotiveAndObjective Sys SysSTL) do (
    set "PHASE=compiling %%L"
    echo   Compiling %%L...
    >> "%LOG%" echo [library] %%L
    if not exist "%ROOT%\share\cmotive\stdlib\%%L.CMOT" (
        >> "%LOG%" echo Missing bundled %%L.CMOT
        goto failed
    )
    "%STAGE%\bin\CMotiveBCC.exe" "%ROOT%\share\cmotive\stdlib\%%L.CMOT" -I "%ROOT%\share\cmotive\stdlib\include" --library --module "%%L" --emit-pir "%ROOT%\%STAGE%\stdlib\%%L.pir" -o "%ROOT%\%STAGE%\stdlib\%%L.exz" >> "%LOG%" 2>&1
    if errorlevel 1 goto failed
)
set "PHASE=verifying all three standard-library archives"
for %%L in (CMotiveAndObjective Sys SysSTL) do (
    "%STAGE%\bin\CMotive.exe" --verify "%ROOT%\%STAGE%\stdlib\%%L.exz" >> "%LOG%" 2>&1
    if errorlevel 1 goto failed
)
set "PHASE=compiling and running target smoke sample"
echo Running target smoke test...
"%STAGE%\bin\CMotiveBCC.exe" --version >> "%LOG%" 2>&1
if errorlevel 1 goto failed
"%STAGE%\bin\CMotive.exe" --version >> "%LOG%" 2>&1
if errorlevel 1 goto failed
"%STAGE%\bin\CMotiveBCC.exe" "%ROOT%\examples\sample-example.CMOT" --link "%ROOT%\%STAGE%\stdlib\CMotiveAndObjective.exz" -o "%ROOT%\%STAGE%\sample.exz" >> "%LOG%" 2>&1
if errorlevel 1 goto failed
"%STAGE%\bin\CMotive.exe" "%ROOT%\%STAGE%\sample.exz" > "%STAGE%\sample-output.txt" 2>> "%LOG%"
if errorlevel 1 goto failed
type "%STAGE%\sample-output.txt" >> "%LOG%"
call :assert-smoke-output "%STAGE%\sample-output.txt" "Interpreted SHA-256 check passed."
if errorlevel 1 goto failed
set "PHASE=publishing validated runtime images"
if not exist "%ROOT%\libexec\" mkdir "%ROOT%\libexec"
if errorlevel 1 goto failed
if not exist "%ROOT%\share\cmotive\stdlib\" goto failed
if exist "%ROOT%\runtime-initialized.txt" del "%ROOT%\runtime-initialized.txt"
for %%F in (CMotive.exz CMotiveBCC.exz) do (
    move /y "%STAGE%\libexec\%%F" "libexec\%%F" >> "%LOG%" 2>&1
    if errorlevel 1 goto failed
)
for %%L in (CMotiveAndObjective Sys SysSTL) do (
    move /y "%STAGE%\stdlib\%%L.exz" "share\cmotive\stdlib\%%L.exz" >> "%LOG%" 2>&1
    if errorlevel 1 goto failed
)
"bin\CMotiveBCC.exe" --version >> "%LOG%" 2>&1
if errorlevel 1 goto failed
"bin\CMotive.exe" "%ROOT%\%STAGE%\sample.exz" >> "%LOG%" 2>&1
if errorlevel 1 goto failed
> "runtime-initialized.txt" echo Target initialization and sample smoke completed. Not production qualification.
rmdir /s /q "%STAGE%"
rmdir ".cmotive-initialize.lock"
echo CMotive runtime initialized. Binaries are in bin\.
echo See initialization.log for results.
popd
exit /b 0
:failed
echo Initialization failed during: %PHASE%
echo No successful initialization stamp was published.
if exist "%LOG%" (
    echo -------- initialization.log --------
    type "%LOG%"
    echo ------------------------------------
)
echo See initialization.log and %STAGE% for diagnostics, including generated PIR.
if exist "runtime-initialized.txt" del "runtime-initialized.txt"
rmdir ".cmotive-initialize.lock" 2>nul
popd
exit /b 1

:assert-smoke-output
setlocal EnableExtensions DisableDelayedExpansion
set "CMOTIVE_SMOKE_OUTPUT=%~1"
set "CMOTIVE_SMOKE_EXPECTED=%~2"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; try { foreach ($line in [System.IO.File]::ReadAllLines($env:CMOTIVE_SMOKE_OUTPUT)) { if ([string]::Equals($line,$env:CMOTIVE_SMOKE_EXPECTED,[System.StringComparison]::Ordinal)) { exit 0 } }; [Console]::Error.WriteLine('Expected exact smoke-test line not found: ' + $env:CMOTIVE_SMOKE_EXPECTED); $bytes=[System.IO.File]::ReadAllBytes($env:CMOTIVE_SMOKE_OUTPUT); [Console]::Error.WriteLine('Captured output prefix (hex): ' + [BitConverter]::ToString($bytes,0,[Math]::Min(256,$bytes.Length))); exit 1 } catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }" >> "%LOG%" 2>&1
set "CHECK_RC=%ERRORLEVEL%"
endlocal & exit /b %CHECK_RC%
