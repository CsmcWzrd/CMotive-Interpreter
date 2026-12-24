# P2-77 portable development source

P2-77 is the P2-75 ARM64 build-discovery release plus a correction to the
standalone SSH/SNMP test dependency list. The P2-76 strict native run stopped
on linker failures in that fixture; P2-77 corrected it and passed all nine
native and interpreted loopback tests, including 825 native checks. No
implementation/source fingerprint change; test fingerprint changes.
A fresh strict qualification of this exact test/source combination is required.

The P2-75 Windows launcher, Visual Studio solution, CMake and portable Unix
launcher are unchanged. Windows remains core-only and native Snapdragon
ARM64 validation is uncompleted. On Windows use:
    build-windows.bat --platform ARM64 --configuration Release --toolset auto --action diagnose
    build-windows.bat --platform ARM64 --configuration Release --toolset auto --action rebuild

P2-77-STATUS.json records the scope. Previous status documents are historical.
This is development source, not qualified or production-ready.
