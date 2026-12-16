#!/usr/bin/env python3
"""Retain documentation-only checks; no compiler, VM or test suite is run."""
import difflib
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
PACKET = Path(__file__).resolve().parent
ROOT = PACKET.parents[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    before = json.loads((PACKET / "before.json").read_text())
    spec = importlib.util.spec_from_file_location("docs_review_identity", ROOT / "tools/release_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    source_after = gate.source_fingerprint()
    tests_after = gate.test_fingerprint()
    assert source_after == before["source_fingerprint"]
    assert tests_after == before["test_fingerprint"]
    protected = {
        name: sha((ROOT / name).read_bytes())
        for name in before["protected_sha256"]
    }
    assert protected == before["protected_sha256"]
    docs = {}
    diff = []
    for name, original_hash in before["docs_sha256"].items():
        original = (PACKET / "before" / name).read_bytes()
        current = (ROOT / name).read_bytes()
        assert sha(original) == original_hash
        old_text, new_text = original.decode("utf-8"), current.decode("utf-8")
        if name != "docs/SSH-SNMP.md":
            assert "0.8.0-dev" in new_text[:1600]
            assert "ABI 7" in new_text[:1600]
            assert "ABI 6 and earlier" in new_text
            assert not re.search(r"(?:describes|follows|The) (?:the )?0\.7\.0-dev", new_text)
        old_blocks = re.findall(r"(?ms)^```[^\n]*\n.*?^```[ \t]*$", old_text)
        new_blocks = re.findall(r"(?ms)^```[^\n]*\n.*?^```[ \t]*$", new_text)
        assert old_blocks == new_blocks, (name, "example blocks changed")
        if name != "docs/FORMATTED-OUTPUT.md":
            assert "[NONCOPYABLE.md](NONCOPYABLE.md)" in new_text or "[NonCopyable ownership contract](NONCOPYABLE.md)" in new_text
            assert (ROOT / "docs/NONCOPYABLE.md").is_file()
        after_file = PACKET / "after" / name
        after_file.parent.mkdir(parents=True, exist_ok=True)
        after_file.write_bytes(current)
        docs[name] = {
            "before_sha256": original_hash,
            "after_sha256": sha(current),
            "unchanged_example_blocks": len(old_blocks),
        }
        diff.extend(difflib.unified_diff(old_text.splitlines(keepends=True), new_text.splitlines(keepends=True), fromfile="a/" + name, tofile="b/" + name))
    formatted = (ROOT / "docs/FORMATTED-OUTPUT.md").read_text()
    assert "introduced in 0.7 / ABI 6" in formatted
    assert "historical 0.7 batch" in formatted
    assert "real 0.7 candidate buffering failure" in formatted
    ssh = (ROOT / "docs/SSH-SNMP.md").read_text()
    assert "by value is unsupported" not in ssh
    assert "the ABI 7 compiler rejects" in ssh
    assert "Explicit misuse of a closed, stale or wrong-kind raw capability" in ssh
    sys_guide = (ROOT / "docs/SYS-STDLIB.md").read_text()
    module_classes = {
        "Network": ["Network", "HTTPClient", "SMTPClient", "POP3Client", "IMAPClient", "TelnetClient"],
        "SSH": ["Session", "Channel"],
        "SNMP": ["Client", "Response"],
        "TLS": ["TLSConnection", "TLSListener"],
        "QUIC": ["QUICConnection", "QUICListener", "QUICStream"],
        "Web": ["Web", "FormFields", "HttpHeaders"],
        "Backend": ["Crypto", "Compression"],
        "Database": ["SQLiteConnection", "SQLiteStatement"],
    }
    for module, classes in module_classes.items():
        row = next(line for line in sys_guide.splitlines() if line.startswith("| `Sys::" + module + "` |"))
        header = (ROOT / "stdlib/include/Sys" / (module + ".HMOT")).read_text()
        for cls in classes:
            assert "`" + cls + "`" in row
            assert re.search(r"^Class " + re.escape(cls) + r"\b", header, re.MULTILINE)
        for target in re.findall(r"\]\(([^)]+)\)", row):
            assert (ROOT / "docs" / target.split("#", 1)[0]).is_file()
    assert "not complete IMAP4rev2 conformance" in sys_guide
    assert "bounded embedded-SQLite subset" in sys_guide
    assert "includes the Web, transfer, SSH, SNMP, TLS, QUIC, Backend and Database extension" in sys_guide
    patch = "".join(diff).encode("utf-8")
    assert patch
    (PACKET / "docs-only.patch").write_bytes(patch)
    catalog_log = ROOT / "evidence/iteration-08-scenario-catalog-current-check.log"
    catalog = json.loads(catalog_log.read_text())
    assert catalog["status"] == "PASS" and catalog["inputs_unchanged"] is True
    assert catalog["scenarios"] == 510 and catalog["sections"] == 27
    assert catalog["network_backend_ownership_method_references"] == 113
    assert catalog["source_fingerprint"] == source_after
    assert catalog["test_fingerprint"] == tests_after
    assert catalog["catalog_receipt_rewritten"] is False
    assert catalog["existing_receipt_sha256"] == protected["evidence/iteration-08-scenario-catalog-validation.json"]
    report = {
        "status": "PASS",
        "scope": "Focused documentation metadata, unchanged examples, catalog consistency and protected-file identity checks only; not product execution or release qualification",
        "product_runs": 0,
        "command": ["python3", "-B", "evidence/iteration-08-docs-consistency/validate_docs.py"],
        "working_directory": "project root",
        "docs": docs,
        "sys_inventory_namespaces": list(module_classes),
        "sys_inventory_class_names_verified_against_headers": True,
        "source_fingerprint_before": before["source_fingerprint"],
        "source_fingerprint_after": source_after,
        "test_fingerprint_before": before["test_fingerprint"],
        "test_fingerprint_after": tests_after,
        "source_and_tests_unchanged": True,
        "protected_files_unchanged": True,
        "protected_sha256": protected,
        "catalog_current_check_log_sha256": sha(catalog_log.read_bytes()),
        "catalog_current_check_harness_sha256": sha((ROOT / "evidence/iteration-08-scenario-catalog-current-check.py").read_bytes()),
        "catalog_rows": 510,
        "catalog_sections": 27,
        "catalog_current_method_references": 113,
        "catalog_original_receipt_unchanged": True,
        "historical_scope_preserved": "ABI 6 formatting origin, the real 0.7 buffering failure and historical source-order regression are explicit; no historical execution counts were relabeled as 0.8 results",
        "docs_patch_sha256": sha(patch),
        "validation_harness_sha256": sha(Path(__file__).read_bytes()),
    }
    text = json.dumps(report, indent=2) + "\n"
    (PACKET / "result.json").write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
