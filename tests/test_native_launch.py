#!/usr/bin/env python3
"""Exercise native argv/path APIs through real OS process creation.

This test must run on the target host. Cross compilation is not a pass.
Boost Software License 1.0.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--platform-binary', type=Path, required=True)
    args = parser.parse_args()
    binary = args.platform_binary.resolve(strict=True)
    values = ['', 'white space', '"quotes"', 'slashes\\trailing\\',
              'mu-\u03bc-\U0001f600', '\u6f22\u5b57', '--not-an-option']
    cases = []
    with tempfile.TemporaryDirectory(prefix='cmotive launch \u03bc-') as temp:
        root = Path(temp)
        relocated = root / ('renamed host \U0001f600' + binary.suffix)
        shutil.copy2(binary, relocated)
        os.chmod(relocated, 0o700)
        other = root / 'different working directory'
        other.mkdir()
        for label, command, executable in [
                ('relocated unicode path', [str(relocated)], None),
                ('source path and different cwd', [str(binary)], None)]:
            result = subprocess.run(command + ['--report-process'] + values,
                                    executable=executable, cwd=other,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=30)
            assert result.returncode == 0, (label, result.stderr.decode(errors='replace'))
            lines = result.stdout.decode('utf-8').splitlines()
            expected_path = relocated if label.startswith('relocated') else binary
            assert Path(lines[0]).samefile(expected_path), (label, lines[0], expected_path)
            decoded = [bytes.fromhex(line).decode('utf-8') for line in lines[1:]]
            assert decoded == values, (label, decoded, values)
            cases.append(label)
        if os.name != 'nt':
            result = subprocess.run(['forged argv zero', '--report-process'] + values,
                                    executable=str(relocated), cwd=other,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=30)
            assert result.returncode == 0, result.stderr.decode(errors='replace')
            lines = result.stdout.decode('utf-8').splitlines()
            assert Path(lines[0]).samefile(relocated), lines[0]
            assert [bytes.fromhex(line).decode('utf-8') for line in lines[1:]] == values
            alias = root / 'symlink launcher'
            alias.symlink_to(relocated)
            result = subprocess.run([str(alias), '--report-process'], cwd=other,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=30)
            assert result.returncode == 0, result.stderr.decode(errors='replace')
            assert Path(result.stdout.decode().splitlines()[0]).samefile(relocated)
            cases.extend(['forged argv zero', 'symlink launcher'])
    print(json.dumps({'status': 'PASS', 'cases': cases, 'arguments_per_case': len(values)}, sort_keys=True))


if __name__ == '__main__':
    main()
