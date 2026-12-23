# VS 2022/2026 Windows core build launcher. Boost Software License 1.0.
# SDK paths are explicit and architecture/configuration-specific; no Linux SDK reuse.
[CmdletBinding(DefaultParameterSetName='Manifest')]
param(
    [ValidateSet('Win32','x64','ARM','ARM64')][string]$Platform = 'x64',
    [ValidateSet('Debug','Release','RelWithDebInfo','MinSizeRel')][string]$Configuration = 'Release',
    [ValidateSet('auto','native','runnable','compile-only')][string]$Mode = 'auto',
    [ValidateSet('configure','build','rebuild','clean')][string]$Action = 'build',
    [ValidateSet('auto','v143','v145','ClangCL')][string]$Toolset = 'auto',
    [ValidateRange(1,64)][int]$Jobs = 4,
    [Parameter(ParameterSetName='Manifest')][string]$SdkManifest = '',
    [Parameter(Mandatory=$true,ParameterSetName='Legacy')][string]$ParrotSource,
    [Parameter(Mandatory=$true,ParameterSetName='Legacy')][string]$ParrotLibrary,
    [Parameter(Mandatory=$true,ParameterSetName='Legacy')][string]$ParrotRuntime,
    [Parameter(Mandatory=$true,ParameterSetName='Legacy')][string]$LzmaSdk,
    [Parameter(ParameterSetName='Legacy')][string]$LzmaLibrary = '',
    [Parameter(ParameterSetName='Legacy')][string]$LzmaRuntime = '',
    [Parameter(ParameterSetName='Legacy')][switch]$StaticLzma,
    [Parameter(ParameterSetName='Legacy')][string]$BuildDirectory = ''
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run on Windows with the Visual Studio 2022 Desktop development with C++ workload.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = if ($env:CMOTIVE_PYTHON) { $env:CMOTIVE_PYTHON } else { 'python.exe' }
if (-not (Get-Command $python -ErrorAction SilentlyContinue)) { throw 'Python 3.10+ must be available (or set CMOTIVE_PYTHON).' }
if ($PSCmdlet.ParameterSetName -eq 'Legacy' -and $Action -ne 'clean') {
    if ($BuildDirectory) {
        throw 'Custom legacy BuildDirectory is retired: architecture, configuration and mode now isolate build trees automatically.'
    }
    $sdkRoot = (Resolve-Path -LiteralPath $LzmaSdk).Path
    if (-not $LzmaLibrary) {
        $names = @('liblzma.lib','lzma.lib','liblzmad.lib','lzmad.lib')
        $libs = @(Get-ChildItem -LiteralPath (Join-Path $sdkRoot 'lib') -File |
          Where-Object { $names -contains $_.Name })
        if ($libs.Count -ne 1) { throw 'Specify -LzmaLibrary explicitly; exactly one candidate .lib is required.' }
        $LzmaLibrary = $libs[0].FullName
    }
    if (-not $StaticLzma -and -not $LzmaRuntime) { throw 'Provide -LzmaRuntime or -StaticLzma.' }
    $sdk = [ordered]@{
        format=1; platform=$Platform; configuration=$Configuration
        parrot_source=(Resolve-Path -LiteralPath $ParrotSource).Path
        parrot_library=(Resolve-Path -LiteralPath $ParrotLibrary).Path
        parrot_runtime=(Resolve-Path -LiteralPath $ParrotRuntime).Path
        lzma_include=(Resolve-Path -LiteralPath (Join-Path $sdkRoot 'include')).Path
        lzma_library=(Resolve-Path -LiteralPath $LzmaLibrary).Path
        lzma_static=[bool]$StaticLzma
        lzma_runtime=if ($StaticLzma) { $null } else { (Resolve-Path -LiteralPath $LzmaRuntime).Path }
    }
    $folder = Join-Path $root "windows/sdk/$Platform"
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $SdkManifest = Join-Path $folder "$Configuration.compat.json"
    $content = ($sdk | ConvertTo-Json -Depth 4) + [Environment]::NewLine
    [IO.File]::WriteAllText($SdkManifest,$content,[Text.UTF8Encoding]::new($false))
}
$arguments = @((Join-Path $root 'tools/windows_vs2022.py'),'--platform',$Platform,
              '--configuration',$Configuration,'--mode',$Mode,'--action',$Action,
              '--toolset',$Toolset,'--jobs',"$Jobs")
if ($SdkManifest) { $arguments += @('--manifest',$SdkManifest) }
& $python @arguments
if ($LASTEXITCODE -ne 0) { throw "Windows build driver failed (exit $LASTEXITCODE)." }
