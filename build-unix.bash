#!/usr/bin/env bash
# Native CMake launcher for Linux, macOS and other Unix-like hosts.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec "${CMOTIVE_PYTHON:-python3}" "$root/tools/build_cmake.py" unix "$@"
