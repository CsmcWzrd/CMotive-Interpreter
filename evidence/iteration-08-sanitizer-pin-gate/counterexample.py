#!/usr/bin/env python3
"""Synthetic receipt-only pin mutations; never reads or edits canonical receipts."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[2]

def manifest(root):
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--expect-rejected',action='store_true');args=parser.parse_args()
    spec=importlib.util.spec_from_file_location('pin_gate_fixture',ROOT/'tests/test_release_evidence.py')
    fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
    test=fixture.ReleaseEvidence('test_complete_consistent_receipts_are_accepted');test.setUp()
    try:
        before=manifest(test.root);rows=[]
        for kind in ['sanitized','race']:
            original=getattr(test,kind);assert test.errors(kind,original)==[]
            for mutation in ['missing','empty','nonexistent-file-with-plausible-digest']:
                changed=copy.deepcopy(original)
                if mutation=='missing':changed.pop('sanitizer_runtime_sha256',None)
                elif mutation=='empty':changed['sanitizer_runtime_sha256']={}
                else:changed['sanitizer_runtime_sha256']={str(test.root/'absent/libcrypto.so.3'):'0'*64}
                errors=test.errors(kind,changed)
                rows.append({'kind':kind,'mutation':mutation,'errors':errors,'accepted':not errors})
                assert bool(errors)==args.expect_rejected
                left=copy.deepcopy(original);right=copy.deepcopy(changed)
                left.pop('sanitizer_runtime_sha256',None);right.pop('sanitizer_runtime_sha256',None)
                assert left==right
        assert manifest(test.root)==before
        print(json.dumps({'scope':'Synthetic negative receipt proof; no product or canonical-evidence execution','expected_rejection':args.expect_rejected,'cases':rows,'all_fixture_files_including_raw_logs_and_artifacts_unchanged':True,'only_mutated_receipt_key':'sanitizer_runtime_sha256','fixture_file_count':len(before),'release_gate_sha256':hashlib.sha256((ROOT/'tools/release_gate.py').read_bytes()).hexdigest(),'fixture_script_sha256':hashlib.sha256((ROOT/'tests/test_release_evidence.py').read_bytes()).hexdigest()},indent=2))
    finally:test.doCleanups()

if __name__=='__main__':main()
