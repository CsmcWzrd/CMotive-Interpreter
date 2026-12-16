# Native VS 2022 build. Boost Software License 1.0.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ParrotSource,
    [Parameter(Mandatory=$true)][string]$ParrotLibrary,
    [Parameter(Mandatory=$true)][string]$ParrotRuntime,
    [Parameter(Mandatory=$true)][string]$LzmaSdk,
    [string]$LzmaRuntime = '',
    [switch]$StaticLzma,
    [string]$BuildDirectory = 'build/native/windows-vs2022-x64'
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run this script on native Windows from a VS 2022 x64 developer shell.' }
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$buildRoot = [System.IO.Path]::GetFullPath((Join-Path $project $BuildDirectory))
foreach ($command in @('cl.exe','cmake.exe','ctest.exe')) {
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) { throw "Missing native build tool: $command" }
}
if ($env:VSCMD_ARG_TGT_ARCH -and $env:VSCMD_ARG_TGT_ARCH -ne 'x64') {
    throw 'Select the native x64 VS 2022 developer shell; ARM cross builds do not establish native qualification.'
}
foreach ($file in @($ParrotLibrary,$ParrotRuntime)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing native SDK file: $file" }
}
if (-not (Test-Path -LiteralPath (Join-Path $ParrotSource 'include/parrot/config.h'))) { throw 'Build Parrot on this Windows host before configuring CMotive.' }
if (-not $StaticLzma -and -not (Test-Path -LiteralPath $LzmaRuntime -PathType Leaf)) { throw 'Provide the native liblzma DLL or select -StaticLzma for a static SDK.' }
New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
$log = Join-Path $buildRoot 'native-build.log'
$commands = [System.Collections.Generic.List[object]]::new()
function Invoke-Recorded([string]$Program,[string[]]$Arguments) {
    $started = [DateTime]::UtcNow
    & $Program @Arguments 2>&1 | Tee-Object -FilePath $log -Append
    $status = $LASTEXITCODE
    $commands.Add(@{ program=$Program; arguments=$Arguments; exit_code=$status; seconds=([DateTime]::UtcNow-$started).TotalSeconds })
    if ($status -ne 0) { throw "Native command failed with exit $status : $Program" }
}
$receipt = @{ status='RUNNING'; scope='native Windows build and CTest components'; host=[Environment]::OSVersion.VersionString; architecture=$env:PROCESSOR_ARCHITECTURE; target_architecture='x64'; commands=$commands; limitations=@('This receipt does not substitute for the complete language and stdlib suites.','No other OS or architecture is qualified by this execution.') }
function Save-Receipt {
    $destination = Join-Path $buildRoot 'native-Windows-x64-build.json'
    $temporary = Join-Path $buildRoot ('.native-receipt-' + [Guid]::NewGuid().ToString('N') + '.json')
    try {
        $receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $temporary -Encoding UTF8
        if (Test-Path -LiteralPath $destination) {
            [System.IO.File]::Replace($temporary, $destination, $null)
        } else {
            [System.IO.File]::Move($temporary, $destination)
        }
    } finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
    }
}
# Invalidate a previous PASS before beginning a new native build.
Save-Receipt
try {
    $configure = @('-S',$project,'-B',$buildRoot,'-G','Visual Studio 17 2022','-A','x64',"-DPARROT_SOURCE_DIR=$ParrotSource","-DPARROT_LIBRARY=$ParrotLibrary","-DPARROT_RUNTIME=$ParrotRuntime","-DCMAKE_PREFIX_PATH=$LzmaSdk",'-DCMOTIVE_ENABLE_TESTS=ON')
    if ($StaticLzma) { $configure += '-DCMOTIVE_LZMA_STATIC=ON' } else { $configure += "-DCMOTIVE_LZMA_RUNTIME=$LzmaRuntime" }
    Invoke-Recorded 'cmake.exe' $configure
    Invoke-Recorded 'cmake.exe' @('--build',$buildRoot,'--config','Release','--parallel','4')
    Invoke-Recorded 'ctest.exe' @('--test-dir',$buildRoot,'-C','Release','--output-on-failure','--no-tests=error')
    Invoke-Recorded (Join-Path $buildRoot 'bin/CMotiveBCC.exe') @('--version')
    Invoke-Recorded (Join-Path $buildRoot 'bin/CMotive.exe') @('--version')
    Invoke-Recorded 'cmake.exe' @('--install',$buildRoot,'--config','Release','--prefix',(Join-Path $buildRoot 'stage'))
    $receipt.status = 'PASS'
} catch {
    $receipt.status = 'FAIL'
    $receipt.error = $_.Exception.Message
    throw
} finally {
    $receipt.finished_utc = [DateTime]::UtcNow.ToString('o')
    Save-Receipt
}
