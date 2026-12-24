# CMotive-Interpreter P2-75 portable development source

Fresh extraction recommended. P2-75 supersedes prior source candidates. The
Windows ARM64 detection failures reported for P2-59 and P2-72 are addressed by
P74 discovery changes and P75 target compile/link diagnostics. The actual
Surface Snapdragon build is not verified here.

PowerShell:
    .\build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
    .\build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild

Review the printed toolchain-discovery.json even on failure. Diagnose is a
compiler/Windows SDK check only and does not need the CMotive SDK manifest.
Rebuild attempts native source SDK preparation as before if appropriate.
Use a matching VS developer environment; explicit v143/v145 remain strict.

The Windows solution supports Win32/x86, x64, ARM32, ARM64; all require actual
matching target tools and SDK. Windows core only, not provider parity. Unix
bash launcher, CMake and opt-in experimental portable binary80 remain included.
See windows/README.md, BUILDING.md and P2-75-STATUS.json for scope and limits.

P2-75 passed native Linux x64 full-provider CMake and experimental core
launcher/install smoke. Windows tests are simulated metadata/preflight
regressions only. All native Windows and other native platforms, strict release
qualification and extended-precision/provider parity remain unqualified.
