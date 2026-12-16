#!/usr/bin/env python3
"""Read-only catalog and current Python-method consistency; no product runs."""
import ast
from collections import Counter
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "evidence/iteration-08-scenario-catalog-validation.json"
FIELDS = ["section", "id", "setup_action", "required_result", "automation", "status"]
SECTIONS = (
    (20, "test_network_transfer"), (21, "test_ssh_snmp"), (22, "test_tls_quic"),
    (23, "test_web_backend"), (24, "test_backend_services"), (25, "test_database"),
    (26, "test_noncopyable"),
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    receipt_bytes = RECEIPT.read_bytes()
    receipt = json.loads(receipt_bytes)
    doc_bytes = {name: (ROOT / name).read_bytes() for name in receipt["sha256"]}
    actual_hashes = {name: sha(data) for name, data in doc_bytes.items()}
    assert actual_hashes == receipt["sha256"], "Retained catalog receipt hashes are stale"
    reader = csv.DictReader(io.StringIO(doc_bytes["docs/TEST-SCENARIOS.csv"].decode("utf-8")))
    assert reader.fieldnames == FIELDS
    rows = list(reader)
    assert len(rows) == len({row["id"] for row in rows}) == 510
    assert len({row["section"] for row in rows}) == 27
    markdown_rows = []
    section = None
    for line in doc_bytes["docs/TEST-SCENARIOS.md"].decode("utf-8").splitlines():
        heading = re.match(r"^## (\d+\. .+)$", line)
        if heading:
            section = heading[1]
        elif line.startswith("## "):
            section = None
        if re.match(r"^\|\s+[A-Z][A-Z0-9]*-\d{3}\s+\|", line):
            cells = [cell.strip() for cell in line.split("|")[1:-1]]
            assert section is not None and len(cells) == 5
            markdown_rows.append(dict(zip(FIELDS, [section, *cells])))
    assert rows == markdown_rows, "Markdown and CSV rows differ"
    assert receipt["status"] == "PASS" and receipt["scenarios"] == 510 and receipt["sections"] == 27
    assert dict(Counter(row["status"] for row in rows)) == receipt["status_counts"]
    method_inputs, counts, referenced = {}, {}, []
    for number, script in SECTIONS:
        name = "tests/" + script + ".py"
        data = (ROOT / name).read_bytes()
        method_inputs[name] = sha(data)
        tree = ast.parse(data.decode("utf-8"))
        methods = [name + "::" + cls.name + "." + method.name
                   for cls in tree.body if isinstance(cls, ast.ClassDef)
                   for method in cls.body
                   if isinstance(method, ast.FunctionDef) and method.name.startswith("test_")]
        selected = [row["automation"] for row in rows if int(row["section"].split(".", 1)[0]) == number]
        assert methods == selected, (script, "catalog differs from current declared method references")
        counts[name] = len(methods)
        referenced.extend(selected)
    assert len(referenced) == len(set(referenced)) == receipt["network_backend_ownership_method_references"] == 113
    fixtures = ROOT / "tests/network_fixtures.py"
    spec = importlib.util.spec_from_file_location("catalog_current_identity", ROOT / "tools/release_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    report = {
        "status": "PASS",
        "scope": "Read-only catalog/AST reference validation after the HTTP/2 fixture edit; not product execution",
        "product_runs": 0,
        "scenarios": 510,
        "sections": 27,
        "network_backend_ownership_method_references": 113,
        "catalog_receipt_refresh_required": False,
        "catalog_receipt_rewritten": False,
        "existing_receipt_sha256": sha(receipt_bytes),
        "catalog_sha256": actual_hashes,
        "method_counts": counts,
        "referenced_test_sha256": method_inputs,
        "http2_fixture_sha256": sha(fixtures.read_bytes()),
        "source_fingerprint": gate.source_fingerprint(),
        "test_fingerprint": gate.test_fingerprint(),
        "check_harness_sha256": sha(Path(__file__).read_bytes()),
        "validation_basis": "Retained catalog hashes, exact Markdown/CSV equivalence and the existing generator's AST method-mapping contract",
    }
    assert receipt_bytes == RECEIPT.read_bytes()
    assert all(data == (ROOT / name).read_bytes() for name, data in doc_bytes.items())
    assert all(expected == sha((ROOT / name).read_bytes()) for name, expected in method_inputs.items())
    report["inputs_unchanged"] = True
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
