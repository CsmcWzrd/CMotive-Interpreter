#!/usr/bin/env python3
"""Independent word-arithmetic oracle for Parrot integer register op variants.

Exercises runtime operands, not frontend constant folding. BSL-1.0.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile


def signed_word(value):
    value &= (1 << 64) - 1
    return value - (1 << 64) if value >= 1 << 63 else value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--parrot", type=Path, required=True)
    args = parser.parse_args()
    parrot = args.parrot.resolve(strict=True)
    values = [-(1 << 63), -(1 << 63) + 1, -(1 << 32), -1, 0, 1, 2, 1 << 32, (1 << 63) - 1]
    lines = [".sub main :main"]
    checks = 0

    def check(expected):
        nonlocal checks
        checks += 1
        lines.extend([f"    $I7 = {checks}", f"    $I6 = {expected}", "    if $I2 != $I6 goto fail"])

    for left in values:
        for right in values:
            for operation, expected in (("add", left + right), ("sub", left - right), ("mul", left * right)):
                expected = signed_word(expected)
                lines.extend([f"    $I0 = {left}", f"    $I1 = {right}"])
                for first, second in (("$I0", "$I1"), (str(left), "$I1"), ("$I0", str(right))):
                    lines.append(f"    {operation} $I2, {first}, {second}")
                    check(expected)
                for operand in ("$I1", str(right)):
                    lines.extend(["    $I2 = $I0", f"    {operation} $I2, {operand}"])
                    check(expected)
        for operation, expected in (("neg", signed_word(-left)), ("abs", signed_word(abs(left)))):
            lines.extend([f"    $I0 = {left}", f"    {operation} $I2, $I0"])
            check(expected)
            lines.extend([f"    $I2 = {left}", f"    {operation} $I2"])
            check(expected)
        for operation, expected in (("inc", signed_word(left + 1)), ("dec", signed_word(left - 1))):
            lines.extend([f"    $I2 = {left}", f"    {operation} $I2"])
            check(expected)
    lines.extend([f"    say 'PASS: {checks} integer word-arithmetic opcode checks'", "    .return ()", "fail:",
                  "    print 'FAIL integer opcode case '", "    say $I7", "    print 'actual '", "    say $I2",
                  "    print 'expected '", "    say $I6", "    exit 1", ".end", ""])
    with tempfile.TemporaryDirectory(prefix="cmotive-parrot-integers-") as temporary:
        root = Path(temporary)
        source, bytecode = root / "integers.pir", root / "integers.pbc"
        source.write_text("\n".join(lines), encoding="utf-8")
        for command in ([parrot, "-o", bytecode, source], [parrot, "--runcore=bounds", bytecode]):
            result = subprocess.run([str(part) for part in command], text=True, capture_output=True, timeout=120)
            if result.returncode:
                raise RuntimeError("integer opcode regression failed:\n" + result.stdout + result.stderr)
        expected = f"PASS: {checks} integer word-arithmetic opcode checks\n"
        if result.stdout != expected or result.stderr:
            raise RuntimeError("unexpected integer opcode result: " + repr((result.stdout, result.stderr)))
        print(result.stdout, end="")


if __name__ == "__main__":
    main()
