#!/usr/bin/env python3
"""Compile and run PIR with full-width integer literals (incl. LLP64 regression)."""
import argparse
import subprocess
import tempfile
from pathlib import Path

def run(parrot):
    literals = [
        ("-2147483649", -2147483649), ("2147483648", 2147483648),
        ("4294967296", 4294967296),
        ("-9223372036854775808", -(1 << 63)),
        ("9223372036854775807", (1 << 63) - 1),
        ("0x8000000000000000", -(1 << 63)),
        ("0xffffffffffffffff", -1), ("0x100000000", 1 << 32),
        ("0o" + format((1 << 64) - 1, "o"), -1),
        ("0b" + "1" + "0" * 63, -(1 << 63)),
    ]
    lines = [".sub main :main"]
    expected = []
    for literal, value in literals:
        lines += [f"    $I0 = {literal}", "    say $I0",
                  f"    bxor $I1, $I0, -9223372036854775808", "    say $I1",
                  f"    bxor $I1, $I1, {literal}", "    say $I1"]
        def signed(x):
            x &= (1 << 64) - 1
            return x - (1 << 64) if x >= 1 << 63 else x
        expected += [str(value), str(signed(value ^ (1 << 63))), str(-(1 << 63))]
    lines += ["    .return ()", ".end", ""]
    with tempfile.TemporaryDirectory(prefix="cmotive-int-literals-") as d:
        source, pbc = Path(d)/"literals.pir", Path(d)/"literals.pbc"
        source.write_text("\n".join(lines), encoding="ascii")
        subprocess.run([str(parrot), "-o", str(pbc), str(source)], check=True, timeout=120)
        result = subprocess.run([str(parrot), "--runcore=bounds", str(pbc)], check=True,
                                capture_output=True, text=True, timeout=120)
        assert result.stdout.splitlines() == expected, (result.stdout, expected)
        assert not result.stderr, result.stderr
    print(f"PASS: {len(expected)} full-width integer literal and XOR checks")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--parrot", type=Path, required=True)
    run(parser.parse_args().parrot.resolve(strict=True))
